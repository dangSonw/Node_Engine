"""Versioned, portable media packages for the Creator Library."""
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import shutil
from tempfile import NamedTemporaryFile, TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from PySide6.QtCore import QLockFile

from . import audio, sprites, sprite_states, vector_art
from .assets import model_dependencies, model_document, model_resource_paths
from .scene import asset_path, validate_scene

MODELS = ('.gltf', '.glb')
MEDIA = {
    '.nodescp': 'NodeSCP Recipe',
    **dict.fromkeys(MODELS, 'Model'),
    **dict.fromkeys(audio.EXTENSIONS + ('.m4a', '.aac', '.opus'), 'Audio'),
    **dict.fromkeys(('.mp4', '.webm', '.mov', '.avi', '.mkv', '.m4v', '.ogv'), 'Video'),
    **dict.fromkeys(('.png', '.jpg', '.jpeg', '.webp', '.svg', '.gif'), 'Image'),
}
LIBRARIES = {'sprite': 'sprite_assets', 'sound': 'audio_assets',
             'sprite_state_machine': 'sprite_state_assets'}
MAX_FILES = 4096
MAX_BYTES = 1024 ** 3
MAX_MANIFEST = 8 * 1024 ** 2


def media_kind(path):
    if path.name.endswith(vector_art.SOURCE_SUFFIX):
        return 'Vector Art'
    return MEDIA.get(path.suffix.lower())


def _check_textures(files, root, stage=None, staged=(), definitions=()):
    # A vector source and several sprite grids can share a single atlas.
    sizes = {}

    def texture_size(name):
        if name not in sizes:
            try:
                sizes[name] = sprites.inspect_texture((stage if name in staged else root) / name)
            except ValueError as error:
                # Release the QImageReader in the traceback before Windows removes the stage.
                raise error.with_traceback(None)
        return sizes[name]

    for name in files:
        if not name.endswith(vector_art.SOURCE_SUFFIX):
            continue
        png = name.removesuffix(vector_art.SOURCE_SUFFIX) + '.png'
        if png not in files:
            raise ValueError(f'Missing vector sprite PNG: {png}')
        drawing = vector_art.load(stage if name in staged else root, name)
        if texture_size(png) != (drawing.size, drawing.size):
            raise ValueError(f'Vector sprite size mismatch: {png}')
    for asset in definitions:
        if asset['type'] == 'sprite':
            width, height = texture_size(asset['texture'])
            if width % asset['columns'] or height % asset['rows']:
                raise ValueError('Sprite grid must divide texture dimensions exactly')


def _target(root, name):
    relative = PurePosixPath(asset_path(name))
    if (not name.startswith('assets/') or relative.as_posix() != name
            or re.search(r'[:*?"<>|\x00-\x1f]', name)
            or any(part.endswith((' ', '.')) or _reserved(part)
                   for part in relative.parts)):
        raise ValueError(f'Invalid package path: {name}')
    path = root / relative
    if path.resolve() != path or path.is_symlink():
        raise ValueError(f'Package path must stay inside assets without links: {name}')
    return path


def _reserved(part):
    if hasattr(os.path, 'isreserved'):
        return os.path.isreserved(part)
    return PureWindowsPath(part).is_reserved()


def _hash(stream, target=None):
    digest = hashlib.sha256()
    while chunk := stream.read(256 * 1024):
        digest.update(chunk)
        if target is not None:
            target.write(chunk)
    return digest.hexdigest()


def _definitions(assets, names):
    if not isinstance(assets, list):
        raise ValueError('Expected a list of asset definitions')
    groups = {kind: {} for kind in LIBRARIES}
    for asset in assets:
        if not isinstance(asset, dict) or not isinstance(asset.get('id'), str):
            raise ValueError('Invalid package asset definition')
        kind = asset.get('type')
        if not isinstance(kind, str) or kind not in groups:
            raise ValueError('Unsupported package asset type')
        if groups[kind].setdefault(asset['id'], asset) != asset:
            raise ValueError(f"Conflicting definitions for {kind} {asset['id']}")
    atlas = sprites.validate_assets(list(groups['sprite'].values()))
    audio.validate_assets(list(groups['sound'].values()))
    sprite_states.validate_assets(list(groups['sprite_state_machine'].values()), atlas)
    for asset in (*atlas.values(), *groups['sound'].values()):
        if asset.get('texture', asset.get('file')) not in names:
            raise ValueError(f"Missing media for {asset['name']}")
    return [asset for group in groups.values() for asset in group.values()]


def _check_inventory(names, size):
    if not names or len(names) > MAX_FILES or size > MAX_BYTES:
        raise ValueError('Select 1–4096 files totalling at most 1 GiB')
    folded = {name.casefold() for name in names}
    if len(folded) != len(names):
        raise ValueError('Package paths differ only in case')
    for name in folded:
        if any(str(parent) in folded for parent in PurePosixPath(name).parents):
            raise ValueError(f'File and folder path conflict: {name}')


def write_package(destination, root, paths, assets=()):
    """Store each distinct payload once. Replace the archive only after a complete write."""
    root, destination = Path(root).resolve(), Path(destination)
    if destination.suffix.lower() != '.nepack' or destination.resolve().is_relative_to(root / 'assets'):
        raise ValueError('Save a .nepack file outside the project assets directory')
    files = set()
    for name in paths:
        source = _target(root, name)
        if not media_kind(source):
            raise ValueError(f'Unsupported media type: {name}')
        files.add(name)
        if name.endswith(vector_art.SOURCE_SUFFIX):
            files.add(name.removesuffix(vector_art.SOURCE_SUFFIX) + '.png')
        elif name.endswith('.png'):
            drawing = name.removesuffix('.png') + vector_art.SOURCE_SUFFIX
            if (root / drawing).is_file():
                files.add(drawing)
        elif source.suffix.lower() in MODELS:
            files.update(path.relative_to(root).as_posix() for path in model_dependencies(source))
    sources = {name: _target(root, name) for name in sorted(files)}
    _check_inventory(files, sum(path.stat().st_size for path in sources.values()))
    _check_textures(files, root)
    registered = _definitions(list(assets), files)
    hashes = {}
    payloads = {}
    for name, source in sources.items():
        with source.open('rb') as stream:
            digest = _hash(stream)
        hashes[name] = digest
        payloads.setdefault(digest, source)
    metadata = json.dumps(dict(version=1, files=hashes, definitions=registered),
                          ensure_ascii=False, separators=(',', ':')).encode()
    if len(metadata) > MAX_MANIFEST:
        raise ValueError('Package manifest exceeds 8 MiB')
    with NamedTemporaryFile(dir=destination.parent, delete=False) as temp:
        stage = Path(temp.name)
    try:
        with ZipFile(stage, 'w') as archive:
            archive.writestr('package.json', metadata, ZIP_DEFLATED)
            for digest, source in payloads.items():
                member = ZipInfo(digest)
                if source.suffix.lower() in (*MODELS, '.bin', '.wav', '.svg', '.json'):
                    member.compress_type = ZIP_DEFLATED
                with source.open('rb') as stream, archive.open(member, 'w') as target:
                    if _hash(stream, target) != digest:
                        raise ValueError(f'Media changed during export: {source.name}')
        os.replace(stage, destination)
    finally:
        stage.unlink(missing_ok=True)
    return len(files)


@dataclass
class ImportPlan:
    identity: str
    scene: dict = field(repr=False)
    additions: list = field(default_factory=list)
    reused: list = field(default_factory=list)
    conflicts: list = field(default_factory=list)
    registrations: list = field(default_factory=list)
    size: int = 0


def _preview(archive, root, scene):
    members = archive.namelist()
    if ('package.json' not in members or len(set(members)) != len(members)
            or archive.getinfo('package.json').file_size > MAX_MANIFEST):
        raise ValueError('Invalid Creator Library archive')
    raw = archive.read('package.json')
    metadata = json.loads(raw)
    if not isinstance(metadata, dict) or type(metadata.get('version')) is not int or metadata['version'] != 1:
        raise ValueError('Unsupported package version')
    files = metadata.get('files')
    if not isinstance(files, dict) or not all(isinstance(h, str) and re.fullmatch('[a-f0-9]{64}', h)
                                              for h in files.values()):
        raise ValueError('Invalid package file hashes')
    if set(members) != {'package.json', *files.values()}:
        raise ValueError('Package manifest and payloads disagree')
    _check_inventory(files, sum(archive.getinfo(h).file_size for h in files.values()))
    # Scene commands copy on apply. Preview only appends to new registration lists.
    plan = ImportPlan(hashlib.sha256(raw).hexdigest(), dict(scene))
    for name, digest in files.items():
        target = _target(root, name)
        size = archive.getinfo(digest).file_size
        if not target.exists():
            if any(parent.is_file() for parent in target.parents):
                plan.conflicts.append(name)
                continue
            plan.additions.append(name)
            plan.size += size
            continue
        if target.is_file() and target.stat().st_size == size:
            with target.open('rb') as stream:
                if _hash(stream) == digest:
                    plan.reused.append(name)
                    continue
        plan.conflicts.append(name)
    atlas = sprites.validate_assets(sprites.scene_assets(scene))
    existing = {'sprite': atlas, 'sound': audio.validate_assets(scene.get('audio_assets', [])),
                'sprite_state_machine': sprite_states.scene_assets(scene, atlas)}
    definitions = _definitions(metadata.get('definitions'), files)
    for asset in definitions:
        kind, key = asset['type'], asset['id']
        if key in existing[kind]:
            if existing[kind][key] != asset:
                plan.conflicts.append(f'{kind} ID {key}')
        else:
            library = LIBRARIES[kind]
            if plan.scene.get(library) is scene.get(library):
                plan.scene[library] = list(scene.get(library, []))
            plan.scene[library].append(asset)
            plan.registrations.append(f"{asset['name']} ({key})")
    if not plan.conflicts and plan.registrations:
        validate_scene(plan.scene)
    return plan, files, definitions


def preview_package(source, root, scene):
    with ZipFile(source) as archive:
        return _preview(archive, Path(root).resolve(), scene)[0]


def _publish(root, stage, names):
    created = []
    try:
        for name in names:
            target = _target(root, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(stage / name, target)
                created.append(target)
            except FileExistsError:
                raise
            except OSError:
                with (stage / name).open('rb') as incoming, target.open('xb') as output:
                    created.append(target)
                    shutil.copyfileobj(incoming, output)
    except Exception:
        for path in reversed(created):
            path.unlink(missing_ok=True)
        raise


def import_package(source, root, scene, approved):
    """Recheck the preview, verify every payload and dependency, then add absent files."""
    root = Path(root).resolve()
    lock = QLockFile(str(root / '.model-import.lock'))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        raise RuntimeError('Another asset import is in progress')
    try:
        with ZipFile(source) as archive, TemporaryDirectory(prefix='.creator-', dir=root) as directory:
            stage = Path(directory)
            plan, files, definitions = _preview(archive, root, scene)
            if plan != approved or plan.conflicts:
                raise ValueError('Package or project changed or has conflicts. Review the import again.')
            staged = set(plan.additions)
            dependencies = set()
            extracted = {}
            for name, digest in files.items():
                path = (stage if name in staged else root) / name
                if name in staged:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    # Read duplicates from verified staging without linking editable files together.
                    previous = extracted.get(digest)
                    incoming = previous.open('rb') if previous else archive.open(digest)
                    with incoming as stream, path.open('xb') as target:
                        if _hash(stream, target) != digest:
                            raise ValueError(f'Content mismatch: {name}')
                    extracted.setdefault(digest, path)
                if path.suffix.lower() in MODELS:
                    for child in model_resource_paths(path, model_document(path)):
                        dependencies.add(child.relative_to(stage if name in staged else root).as_posix())
            if not dependencies.issubset(files):
                raise ValueError('Model dependencies are missing from the package')
            for name in files:
                if not media_kind(Path(name)) and name not in dependencies:
                    raise ValueError(f'Unsupported media type: {name}')
            _check_textures(files, root, stage, staged, definitions)
            _publish(root, stage, plan.additions)
            return plan.scene
    finally:
        lock.unlock()
