"""Move a model and its static consumers together in a saved project."""
from contextlib import suppress
from html import escape, unescape
import json
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory, mkdtemp
from xml.etree import ElementTree as ET

from PySide6.QtCore import QLockFile

from .asset_report import asset_report, wired_spawn_meshes
from .assets import _commit_replacement, _model_digest, _publish_new, _same_content, model_dependencies
from .creator_package import _target as asset_target
from .prefab_import import _mesh_slots
from .prefabs import load_prefab
from .projects import _save_json_documents, project_child, scene_entries
from .project_types import with_project_types
from .scene import validate_scene
from .vector_art import SOURCE_SUFFIX


def _matches(value, name):
    return isinstance(value, str) and Path(value) == Path(name)


def _move_layout(markup, old, new):
    if 'ne-model' not in markup:
        return markup

    def parse(text):
        parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True, insert_pis=True))
        try:
            return ET.fromstring(text, parser)
        except ET.ParseError as error:
            raise ValueError(f'Fix the model layout before moving: {error}') from error

    expected = parse(markup)
    changed = False
    for item in expected.iter():
        if _matches(item.get('ne-model'), old):
            item.set('ne-model', new)
            changed = True
    if not changed:
        return markup

    # Preserve formatting, inline styles, comments and CDATA in authored RML.
    def replace(match):
        prefix, quote, value = match.groups()
        if not _matches(unescape(value), old):
            return match[0]
        return prefix + quote + escape(new) + quote

    attribute = r"""<!--.*?-->|<!\[CDATA\[.*?\]\]>|(\sne-model\s*=\s*)(["'])(.*?)\2"""
    output = re.sub(attribute, lambda m: replace(m) if m[1] else m[0], markup, flags=re.DOTALL)
    if ET.tostring(parse(output)) != ET.tostring(expected):
        raise ValueError('Could not update ne-model without changing other layout content')
    return output


def _move_scene(scene, root, old, new):
    from .landscape import mesh_signature

    signatures = None
    for item in scene['entities']:
        if not _matches(item.get('mesh'), old):
            continue
        if item.get('collider_source'):
            if signatures is None:
                signatures = mesh_signature(root, old), mesh_signature(root, new)
            if item['collider_source'] == signatures[0]:
                item['collider_source'] = signatures[1]
        item['mesh'] = new
    for slot in _mesh_slots(scene.get('prefab_assets', [])):
        if _matches(slot.get('mesh'), old):
            slot['mesh'] = new
    for template in scene.get('ui_assets', []):
        template['rml'] = _move_layout(template['rml'], old, new)
    lod = scene.get('features', {}).get('3d', {}).get('lod', {})
    for field in ('models', 'screen_pixels'):
        data = lod.get(field, {})
        for key, value in list(data.items()):
            if _matches(key, old):
                if new in data:
                    raise ValueError(f'LOD already refers to {new}')
                del data[key]
                key = new
            data[key] = new if _matches(value, old) else value


def _move_graph(graph, old, new):
    for source, path, _, shared in wired_spawn_meshes(graph):
        if not _matches(path, old):
            continue
        if shared:
            raise ValueError(f"Separate shared string {source['id']} from non-mesh inputs before moving {old}")
        values = source['values']
        if source['type'] == 3003:
            values['Value'] = new
        else:
            # Keep an authored prefix or suffix when just one side changed.
            a, b = values.get('A', ''), values.get('B', '')
            if new.startswith(a):
                values['B'] = new[len(a):]
            elif new.endswith(b):
                values['A'] = new[:len(new) - len(b)]
            else:
                directory, _, filename = new.rpartition('/')
                values.update(A=directory + '/', B=filename)
    for node in graph.get('nodes', []):
        if node.get('type') == 8010 and _matches(node.get('values', {}).get('Mesh'), old):
            node['values']['Mesh'] = new
    for function in graph.get('functions', []):
        _move_graph(function.get('graph', {}), old, new)


def _check_snapshot(expected):
    for path, data in expected.items():
        if path.read_bytes() != data:
            raise ValueError(f'Project file changed on disk. Reopen before moving: {path}')


def move_model(project, old, new, *, expected, digest, resume=False):
    """Install both layouts before publishing references. Return any old paths left in use."""
    project = Path(project).resolve()
    root = project.parent
    source, target = asset_target(root, old), asset_target(root, new)
    if (source == target or source.suffix.lower() not in ('.gltf', '.glb')
            or source.suffix.lower() != target.suffix.lower()):
        raise ValueError('Choose a different assets/ path with the same model format')
    lock = QLockFile(str(root / '.model-import.lock'))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        raise RuntimeError('Another model import is in progress')
    try:
        return _publish_move(project, old, new, source, target, dict(expected), digest, resume)
    finally:
        lock.unlock()


def _move_files(root, source, target, records, digest, resume, prefab_textures):
    existing = target.exists()
    if existing and (not resume or not _same_content(source, target)):
        raise ValueError(f'Destination already exists: {target}')
    if not existing and any(root / name == target for name in records):
        raise ValueError('Destination is already referenced. Choose a new model path.')
    # The inventory keeps URI spellings. Merge aliases on both sides of each
    # edge, while excluding scene LOD mappings, which we rewrite below.
    aliases = [record for name, record in records.items() if root / name == source]
    if not aliases or any(record.problems for record in aliases):
        raise ValueError('Fix import problems before moving the model')
    model_users = {root / user for record in aliases for user in record.users}
    if any(root / name in model_users and any(root / dep == source for dep in entry.dependencies)
           for name, entry in records.items()):
        raise ValueError('Another model uses this file as a buffer or image')
    files = model_dependencies(source)
    if not digest or _model_digest(source, files[1:], {}) != digest:
        raise ValueError('The model changed. Refresh the asset list before moving.')
    copies = {}
    retire = {source: target}
    # Group aliases such as ./assets/texture.png before deciding a file is private.
    shared = {root / name for name, record in records.items()
              if any(user != 'Project manifest' and root / user != source for user in record.users)}
    shared.update(prefab_textures)
    for file in files[1:]:
        name = file.relative_to(root).as_posix()
        asset_target(root, name)
        destination = target.parent / file.relative_to(source.parent)
        asset_target(root, destination.relative_to(root).as_posix())
        if destination in (source, target) or file == target or destination in files and destination != file:
            raise ValueError('Move conflicts with a model dependency')
        if destination == file:
            continue
        if destination.exists():
            if not _same_content(file, destination):
                raise ValueError(f'Different dependency already exists: {destination}')
        else:
            copies[destination] = file
        if (file not in shared and file.suffix.lower() in ('.bin', '.png', '.jpg', '.jpeg')
                and not file.with_suffix(SOURCE_SUFFIX).exists()):
            retire[file] = destination
    if not existing:
        copies[target] = source
    return copies, retire


def _move_manifest_assets(root, assets, retire):
    destinations = set(retire.values())
    listed = set()
    for name in assets:
        if isinstance(name, str):
            path = root / name
            destination = retire.get(path, path)
            if destination in destinations:
                if destination in listed:
                    continue
                listed.add(destination)
                name = destination.relative_to(root).as_posix()
        yield name


def _move_prefabs(root, old, new, records, expected):
    changes = {}
    textures = set()
    for name in records:
        if not name.lower().endswith('.prefab.json'):
            continue
        path = asset_target(root, name)
        if path in expected:
            raise ValueError('A prefab overlaps another project document')
        expected[path] = path.read_bytes()
        prefab = load_prefab(path)
        textures.update(root / sprite['texture'] for sprite in prefab.get('sprite_assets', []))
        for slot in _mesh_slots([prefab]):
            if _matches(slot.get('mesh'), old):
                slot['mesh'] = new
                changes[path] = prefab
    return changes, textures


def _retire_files(root, files):
    """Claim the model first, then its private dependencies, before deleting any copies."""
    try:
        recovery = Path(mkdtemp(dir=root, prefix='.model-cleanup-'))
    except OSError:
        return [path.relative_to(root).as_posix() for path in files]
    detached = {}
    retained = []
    try:
        for index, (path, other) in enumerate(files.items()):
            pending = recovery / f'{index}-{path.name}'
            os.rename(path, pending)
            detached[path] = pending
            if pending.is_symlink() or not pending.is_file() or not _same_content(pending, other):
                raise OSError('Model file changed during cleanup')
        if any(os.path.lexists(path) for path in files):
            raise OSError('Model file recreated during cleanup')
    except OSError:
        # A new model can appear while checking a texture. Restore dependencies
        # before the model, exclusively, keeping any displaced edits for recovery.
        for path, pending in reversed(detached.items()):
            with suppress(OSError):
                _publish_new(pending, path)
                pending.unlink(missing_ok=True)
        retained.extend(path for path in files if os.path.lexists(path))
    else:
        for pending in detached.values():
            with suppress(OSError):
                pending.unlink()
    retained.extend(path for path in detached.values() if os.path.lexists(path))
    with suppress(OSError):
        recovery.rmdir()
    return [path.relative_to(root).as_posix() for path in retained]


def _publish_move(project, old, new, source, target, expected, digest, resume):
    root = project.parent
    _check_snapshot(expected)
    manifest = json.loads(expected[project])
    entries = scene_entries(manifest)
    documents = {}
    for entry in entries:
        documents[entry['id']] = {
            field: json.loads(expected[project_child(root, entry[field])]) for field in ('scene', 'graph')}
    records = asset_report(root, manifest, documents)
    changes, textures = _move_prefabs(root, old, new, records, expected)
    copies, retire = _move_files(root, source, target, records, digest, resume, textures)
    if expected.keys() & (copies.keys() | retire.keys() | set(retire.values())):
        raise ValueError('Model files overlap project documents')
    if 'assets' in manifest:
        manifest['assets'] = list(_move_manifest_assets(root, manifest['assets'], retire))

    with TemporaryDirectory(dir=root, prefix='.model-move-') as temp:
        staged = {}
        for destination, file in copies.items():
            temporary = Path(temp) / destination.relative_to(target.parent)
            temporary.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, temporary)
            staged[destination] = temporary
        _commit_replacement(staged, root, create_only=True)
        try:
            if _model_digest(target, model_dependencies(target)[1:], {}) != digest:
                raise ValueError('Model or dependency changed while copying')
            for entry in entries:
                document = documents[entry['id']]
                _move_scene(document['scene'], root, old, new)
                _move_graph(document['graph'], old, new)
                _, scene = with_project_types(manifest, document['graph'], document['scene'])
                validate_scene(scene)
                for field, data in document.items():
                    path = project_child(root, entry[field])
                    if data != json.loads(expected[path]):
                        changes[path] = data
            if manifest != json.loads(expected[project]):
                changes[project] = manifest
            _check_snapshot(expected)
            _save_json_documents(changes, expected)
        except BaseException as error:
            # A failed rollback or an external edit may have left references at
            # both paths. Retain both complete copies for an explicit retry.
            if target in copies and all(p.is_file() and p.read_bytes() == data for p, data in expected.items()):
                retained = _retire_files(root, dict(reversed(copies.items())))
                if retained:
                    raise OSError(f'{error}. Move cleanup retained: {", ".join(retained)}') from error
            raise

    return _retire_files(root, retire)
