"""Import, update and recover project glTF dependency sets in place."""
import hashlib
import json
import os
import re
from pathlib import Path, PureWindowsPath
import shutil
import struct
import tempfile
from urllib.parse import unquote, urlsplit


def model_document(source):
    source = Path(source).resolve()
    if source.stat().st_size > 64*1024*1024:
        raise ValueError('Model document exceeds 64 MiB')
    if source.suffix.lower() == '.glb':
        with source.open('rb') as stream:
            header = stream.read(12)
            if len(header) != 12 or struct.unpack('<4sII',header) != (b'glTF',2,source.stat().st_size):
                raise ValueError('Invalid GLB header or file length')
            chunk = stream.read(8)
            if len(chunk) != 8:
                raise ValueError('GLB is missing its JSON chunk')
            length, kind = struct.unpack('<I4s',chunk)
            if kind != b'JSON' or length > source.stat().st_size - 20:
                raise ValueError('Invalid GLB JSON chunk')
            doc = json.loads(stream.read(length))
    elif source.suffix.lower() == '.gltf':
        doc = json.loads(source.read_text('utf-8'))
    else:
        raise ValueError('Choose a glTF or GLB model')
    if not isinstance(doc,dict) or not isinstance(doc.get('asset'),dict) or doc['asset'].get('version') != '2.0':
        raise ValueError('Expected a glTF 2.0 document')
    return doc


def model_resource_paths(source,doc):
    source=Path(source).resolve()
    for item in doc.get('buffers',[]) + doc.get('images',[]):
        if not isinstance(item,dict): raise ValueError('Invalid glTF resource descriptor')
        uri = item.get('uri','')
        if not isinstance(uri,str): raise ValueError('Invalid glTF resource URI')
        if not uri or uri.startswith('data:'):
            continue
        parsed = urlsplit(uri)
        if re.search(r'%(?![0-9a-fA-F]{2})',uri):
            raise ValueError(f'Invalid model dependency URI escape: {uri}')
        relative = unquote(parsed.path,errors='strict')
        if (parsed.scheme or parsed.netloc or any(c in uri for c in ':?#\\') or
                any(c in relative for c in '\0\\:') or PureWindowsPath(relative).drive):
            raise ValueError(f'Only local relative asset dependencies are supported: {uri}')
        # Keep an internal symlink's URI name when copying, while checking its target.
        path = Path(os.path.abspath(source.parent / relative))
        if not path.is_relative_to(source.parent) or not path.resolve().is_relative_to(source.parent):
            raise ValueError(f'Asset dependency escapes its source directory: {uri}')
        yield path


def model_dependencies(source):
    source=Path(source).resolve()
    dependencies=[source]
    for path in model_resource_paths(source,model_document(source)):
        if not path.is_file():
            raise ValueError(f'Missing model dependency: {path.relative_to(source.parent)}')
        if path not in dependencies:
            dependencies.append(path)
    return dependencies


def import_model(source, project_root):
    source, root = Path(source).resolve(), Path(project_root).resolve()
    dependencies = model_dependencies(source)
    assets = root/'assets'
    if not assets.resolve().is_relative_to(root):
        raise ValueError('The assets folder must be inside the project')
    assets.mkdir(exist_ok=True)
    if source.is_relative_to(assets):
        return source.relative_to(root).as_posix()
    destination = assets/source.stem
    index = 2
    while destination.exists():
        destination = assets/f'{source.stem}-{index}'
        index += 1
    with tempfile.TemporaryDirectory(prefix='.model-import-', dir=root) as directory:
        stage = Path(directory) / 'model'
        for dependency in dependencies:
            target = stage/dependency.relative_to(source.parent)
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(dependency,target)
        stage.rename(destination)
    return (destination/source.name).relative_to(root).as_posix()


def _same_content(source, target):
    # Exporters can preserve timestamps even when geometry changes.
    if not target.is_file() or source.stat().st_size != target.stat().st_size:
        return False
    if source.samefile(target):
        return True
    with source.open('rb') as incoming, target.open('rb') as current:
        while chunk := incoming.read(256 * 1024):
            if chunk != current.read(len(chunk)):
                return False
        return not current.read(1)


def _file_digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').digest()


def _model_digest(model, dependencies, cache):
    # The model can be renamed. Its relative buffer and image paths must still match.
    digest = hashlib.sha256()
    for path in [model, *sorted(dependencies)]:
        if path not in cache:
            cache[path] = _file_digest(path)
        if path != model:
            digest.update(path.relative_to(model.parent).as_posix().encode() + b'\0')
        digest.update(cache[path])
    return digest.hexdigest()


def _inspected_digest(root, name, records, cache):
    # LOD models are scene references, separate from the glTF's own files.
    dependencies = [root / path for path in records[name].dependencies if name in records[path].users]
    return _model_digest(root / name, dependencies, cache)


def model_digests(root, records):
    """Remember complete models only. Share texture reads across the inventory."""
    digests, cache = {}, {}
    for name, record in records.items():
        if record.problems or not name.startswith('assets/') or Path(name).suffix.lower() not in ('.glb', '.gltf'):
            continue
        try:
            digests[name] = _inspected_digest(root, name, records, cache)
        except (OSError, ValueError):
            # An export or move can race the background inspection.
            continue
    return digests


def _validate_replacement(model):
    import numpy as np
    import trimesh
    from PySide6.QtGui import QImageReader
    from .asset_report import model_triangles

    doc = model_document(model)
    if not doc.get('scenes') or not model_triangles(doc):
        raise ValueError('The model needs a scene with triangle geometry')
    for mesh in doc['meshes']:
        for primitive in mesh['primitives']:
            if primitive.get('targets'):
                raise ValueError('Morph targets are unsupported by the animation renderer')
    for image in model_resource_paths(model, {'images': doc.get('images', [])}):
        if QImageReader(str(image)).read().isNull():
            raise ValueError(f'Cannot read model image: {image.name}')
    # trimesh looks up the raw URI, while glTF paths use percent-encoded names.
    buffers = {}
    for buffer in doc.get('buffers', []):
        for path in model_resource_paths(model, {'buffers': [buffer]}):
            if path.stat().st_size < buffer['byteLength']:
                raise ValueError(f'Incomplete model buffer: {path.name}')
            buffers[buffer['uri']] = path.read_bytes()
    scene = trimesh.load_scene(model, process=False, skip_materials=True, resolver=buffers)
    if not scene.geometry:
        raise ValueError('The model has no drawable geometry')
    for mesh in scene.geometry.values():
        if (not isinstance(mesh, trimesh.Trimesh) or not len(mesh.faces)
                or not np.isfinite(mesh.vertices).all() or mesh.faces.min() < 0
                or mesh.faces.max() >= len(mesh.vertices)):
            raise ValueError('The model contains invalid triangle geometry')


def _link_or_copy(source, target):
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)


def _publish_new(staged, target):
    # Windows rename fails if another writer has already claimed the name.
    if os.name == 'nt':
        os.rename(staged, target)
    else:
        os.link(staged, target)


def _undo_replacement(target, backup, published, detached):
    # Claim the actual directory entry before inspecting it. Checking first
    # would let a different file arrive between the digest and unlink/replace.
    os.rename(target, detached)
    try:
        if detached.is_symlink() or _file_digest(detached) != published:
            raise OSError('Published file changed during import')
    except OSError:
        _publish_new(detached, target)
        detached.unlink(missing_ok=True)
        raise
    detached.unlink()
    if backup is not None:
        _publish_new(backup, target)
    elif os.path.lexists(target):
        raise FileExistsError(target)


def _commit_replacement(changes, root, *, create_only=False, originals=None):
    from .projects import _replace_document

    # Publish the model last. Recheck files reused from the current project,
    # since validation may have read a private copy on a volume without links.
    originals = originals or {}
    for path, digest in originals.items():
        if path not in changes and _file_digest(path) != digest:
            raise ValueError(f'Model file changed on disk during import: {path}')
    committed = []
    created_dirs = []
    directory = Path(tempfile.mkdtemp(prefix='.model-backups-', dir=root))
    recovery = []
    keep_backups = True
    try:
        versions = dict(originals)
        for index, (target, staged) in enumerate(changes.items()):
            replacing = not create_only and target in originals
            published = _file_digest(staged)
            missing = []
            for parent in target.parents:
                if parent.exists():
                    break
                missing.append(parent)
            for folder in reversed(missing):
                folder.mkdir()
                created_dirs.append(folder)
            backup = None
            if not replacing:
                _publish_new(staged, target)
            else:
                backup = directory / f'original-{index}'
                if os.name != 'nt':
                    _link_or_copy(target, backup)
                try:
                    # On Windows, capture the actual displaced file, even if
                    # an exporter renames another version over the destination.
                    _replace_document(staged, target, backup if os.name == 'nt' else None)
                except OSError:
                    # ReplaceFileW may have moved the original before failing.
                    if os.name == 'nt' and backup.exists():
                        try:
                            _publish_new(backup, target)
                        except OSError:
                            recovery.append(f'{target} (backup: {backup})')
                    raise
            committed.append((target, backup, published))
            versions[target] = published
            if backup is not None and _file_digest(backup) != originals[target]:
                raise ValueError(f'Model file changed on disk during import: {target}')
        # An external exporter can update a dependency while the final model
        # is being published. Detect it while the original set is recoverable.
        for path, digest in versions.items():
            if path.is_symlink() or _file_digest(path) != digest:
                raise ValueError(f'Model file changed on disk during import: {path}')
    except BaseException as error:
        keep_recovery_files = bool(recovery)
        for index, (target, backup, published) in enumerate(reversed(committed)):
            detached = directory / f'pending-{index}'
            try:
                _undo_replacement(target, backup, published, detached)
            except OSError:
                copies = [str(path) for path in (backup, detached) if path and os.path.lexists(path)]
                if copies:
                    keep_recovery_files = True
                    recovery.append(f'{target} (backup: {", ".join(copies)})')
                else:
                    recovery.append(f'{target} (new file)')
        for folder in reversed(created_dirs):
            try:
                folder.rmdir()
            except OSError:
                pass  # Another writer may have populated it.
        keep_backups = keep_recovery_files
        if recovery:
            raise OSError('Restore model files manually: ' + ', '.join(recovery)) from error
        raise
    else:
        keep_backups = False
    finally:
        if not keep_backups:
            shutil.rmtree(directory, ignore_errors=True)


def reimport_model(source, project_root, relative, records, *, relink=False, expected_digest=None):
    """Keep the model path and all its consumers. Return the number of files updated."""
    from PySide6.QtCore import QLockFile
    from .scene import asset_path

    root = Path(project_root).resolve()
    target = root / asset_path(relative)
    source = Path(source).resolve()
    if (not target.is_relative_to(root / 'assets') or target.resolve() != target
            or target.suffix.lower() != source.suffix.lower() or relative not in records):
        raise ValueError('Select a project model in assets/ with the same format as the source')
    lock = QLockFile(str(root / '.model-import.lock'))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        raise RuntimeError('Another model import is in progress')
    try:
        if relink:
            if 'File missing' not in records[relative].problems or target.exists():
                raise ValueError('Relink requires a missing model. Refresh the asset list.')
            if not expected_digest and source.name.casefold() != target.name.casefold():
                raise ValueError(f'No previous fingerprint. Select the original file named {target.name}.')
        files = {}
        for path in model_resource_paths(source, model_document(source)):
            destination = target.parent / path.relative_to(source.parent)
            if path == source or destination == target or destination.resolve() != destination:
                raise ValueError(f'Invalid model dependency destination: {destination}')
            # Only the model may have moved. Reuse an original dependency in place.
            if relink and not path.exists() and destination.is_file():
                path = destination
            if not path.is_file():
                raise ValueError(f'Missing model dependency: {path.relative_to(source.parent)}')
            files[destination] = path
        files[target] = source
        missing = {path for path in files if not path.exists()}
        changed = {path for path, incoming in files.items()
                   if path in missing or not _same_content(incoming, path)}
        if not changed:
            return 0
        originals = {}
        if expected_digest and not relink and not records[relative].problems:
            if _inspected_digest(root, relative, records, originals) != expected_digest:
                raise ValueError(f'Model changed on disk. Refresh the asset list: {relative}')
        for path in files:
            if path not in missing and path not in originals:
                originals[path] = _file_digest(path)
        for path in changed - {target}:
            name = path.relative_to(root).as_posix()
            record = records.get(name)
            users = record.users - {'Project manifest'} if record else set()
            if relink:
                if path not in missing or (users and not expected_digest):
                    raise ValueError(f'Cannot restore over a shared or unrelated file: {name}')
            elif path not in missing and users != {relative}:
                raise ValueError(f'Choose a unique name for the shared or unrelated file: {name}')
        with tempfile.TemporaryDirectory(prefix='.reimport-', dir=root) as temporary:
            directory = Path(temporary)
            changes = {}
            for destination, incoming in files.items():
                staged = directory / destination.relative_to(target.parent)
                staged.parent.mkdir(parents=True, exist_ok=True)
                if destination in changed:
                    shutil.copyfile(incoming, staged)
                    changes[destination] = staged
                else:
                    _link_or_copy(destination, staged)
            model = directory / target.name
            if relink and expected_digest:
                dependencies = [directory / path.relative_to(target.parent) for path in files if path != target]
                if _model_digest(model, dependencies, {}) != expected_digest:
                    raise ValueError('The model or its dependencies differ from the last inspected version.')
            _validate_replacement(model)
            _commit_replacement(changes, root, create_only=relink, originals=originals)
            return len(changes)
    finally:
        lock.unlock()
