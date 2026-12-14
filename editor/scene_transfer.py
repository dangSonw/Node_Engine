"""Copy a complete editable scene to another .nen project or a new portable kit."""
import argparse
import json
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory

from PySide6.QtCore import QLockFile

from .core import creator_package, sprites, vector_art
from .core.asset_report import scene_references, spawn_mesh_inputs
from .core.assets import _commit_replacement, _file_digest, model_dependencies
from .core.document import save_json
from .core.project_format import load_manifest, nen_manifest
from .core.projects import (
    compile_project, load_scene_documents, project_child, project_snapshot, scene_entries, selected_entry,
)


def _documents(root, entry, versions):
    for key in ('scene', 'graph'):
        path = project_child(root, entry[key])
        versions[path] = _file_digest(path)


def _graph_assets(graph, source_id, new_id, scene_ids, all_assets):
    wired = {tuple(link['to']) for link in graph['links']}
    for node in graph['nodes']:
        values = node.get('values', {})
        if node['type'] == 7004:
            if (node['id'], 'Scene') in wired or node.get('code'):
                raise ValueError(f"Review dynamic Change Scene target on {node['id']} before transfer")
            target = values.get('Scene', 'main')
            if target == source_id:
                if source_id != new_id:
                    node.setdefault('values', {})['Scene'] = new_id
            elif target not in scene_ids or target == new_id:
                raise ValueError(f'Missing external scene in destination: {target}')
        if node['type'] == 8010 and (node['id'], 'Mesh') not in wired and values.get('Mesh'):
            yield values['Mesh']
    for source, path, _, _ in spawn_mesh_inputs(graph):
        if path is None and not all_assets:
            raise ValueError(f'Dynamic mesh path at {source}. Use --all-assets for project assets.')
        if path:
            yield path


def _inventory(root, document, source_id, new_id, scene_ids, all_assets, versions):
    scene, graph = document['scene'], document['graph']
    names = {name for name, _ in scene_references(scene) if name}
    names.update(scene.get('features', {}).get('3d', {}).get('lod', {}).get('models', {}))
    for layout in scene.get('ui_assets', []):
        # Nine-patches reference the image in an inline RmlUi @spritesheet.
        names.update(re.findall(r'\bsrc\s*:\s*["\']?(assets/[^;"\'\n}]+?)["\']?\s*;', layout['rml']))
    for current in (graph, *(f['graph'] for f in graph.get('functions', []))):
        names.update(_graph_assets(current, source_id, new_id, scene_ids, all_assets))
    if all_assets:
        names.update(p.relative_to(root).as_posix() for p in (root/'assets').rglob('*') if p.is_file())
    for name in sorted(names):
        path = creator_package._target(root, name)
        if path.suffix.lower() in creator_package.MODELS:
            # Bind the dependency list to the exact model revision inspected.
            versions[path] = _file_digest(path)
            names.update(child.relative_to(root).as_posix() for child in model_dependencies(path))
    for name in sorted(names):
        if name.endswith('.png'):
            drawing = name.removesuffix('.png') + vector_art.SOURCE_SUFFIX
            if (root/drawing).is_file():
                names.add(drawing)
    files = {name: creator_package._target(root, name) for name in sorted(names)}
    if files:
        creator_package._check_inventory(files, sum(path.stat().st_size for path in files.values()))
        for path in files.values():
            if path not in versions:
                versions[path] = _file_digest(path)
        definitions = [sprite for owner in (scene, *scene.get('prefab_assets', []))
                       for sprite in sprites.scene_assets(owner)]
        creator_package._check_textures(files, root, definitions=definitions)
    return files


def _publish(destination, manifest, entry, document, additions, versions):
    root = destination.parent
    lock = QLockFile(str(root/'.model-import.lock'))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        raise RuntimeError('Another asset import is in progress')
    try:
        with TemporaryDirectory(dir=root, prefix='.scene-transfer-') as temp:
            stage = Path(temp)
            changes = {}
            for name, source in additions.items():
                copy = stage/name
                copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, copy)
                if _file_digest(copy) != versions[source]:
                    raise ValueError(f'Source changed while staging: {name}')
                changes[creator_package._target(root, name)] = copy
            for key in ('graph', 'scene'):
                copy = stage/entry[key]
                save_json(copy, document[key])
                changes[root/entry[key]] = copy
            save_json(stage/destination.name, manifest)
            changes[destination] = stage/destination.name
            # Only the existing manifest may be replaced. New files publish
            # exclusively and a later failure rolls back earlier publications.
            _commit_replacement(changes, root, originals=versions)
    finally:
        lock.unlock()


def transfer(source, destination, *, scene=None, new_id=None, new=False, apply=False, all_assets=False):
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if any(p.suffix.lower() != '.nen' for p in (source, destination)):
        raise ValueError('Choose source and destination .nen manifests')
    root = destination.parent
    if root.is_relative_to(source.parent) or source.parent.is_relative_to(root):
        raise ValueError('Choose separate project directories')
    versions = {source: _file_digest(source)}
    incoming = load_manifest(source)
    original = selected_entry(incoming, scene)
    _documents(source.parent, original, versions)
    graph, data = load_scene_documents(source, incoming, original['id'])
    document = dict(graph=graph, scene=data)
    key = original['id'] if new_id is None else new_id
    entry = dict(original, id=key, graph=f'graphs/{key}.json', scene=f'scenes/{key}.json')
    if new:
        if root.exists() or not root.parent.is_dir():
            raise ValueError('For --new choose a fresh project folder under an existing directory')
        manifest = {k: incoming[k] for k in ('editor', 'game_window') if k in incoming}
        manifest.update(name=destination.stem, version=2, entry_scene=key, scenes=[], assets=[])
    else:
        versions[destination] = _file_digest(destination)
        manifest = load_manifest(destination)
        entries = scene_entries(manifest)
        for existing in entries:
            _documents(root, existing, versions)
        manifest.update(version=2, entry_scene=manifest.get('entry_scene', 'main'), scenes=entries)
        manifest.pop('scene', None)
        manifest.pop('graph', None)
    manifest['scenes'].append(entry)
    entries = scene_entries(manifest)
    for field in ('graph', 'scene'):
        target = root/entry[field]
        if target.resolve() != target or target.is_symlink() or target.exists() or target.parent.is_file():
            raise ValueError(f'Occupied or linked scene path: {target}')
    ids = {e['id'] for e in entries}
    files = _inventory(source.parent, document, original['id'], key, ids, all_assets, versions)
    additions, reused, conflicts = {}, [], []
    for name, path in files.items():
        digest = versions[path]
        target = creator_package._target(root, name)
        if target.is_file() and _file_digest(target) == digest:
            versions[target] = digest
            reused.append(name)
        elif target.exists() or any(p.is_file() for p in target.parents):
            conflicts.append(name)
        else:
            additions[name] = path
    if conflicts:
        raise ValueError('Asset conflicts: ' + ', '.join(conflicts))
    inventory = manifest.setdefault('assets', [])
    if not isinstance(inventory, list) or any(not isinstance(name, str) for name in inventory):
        raise ValueError('Expected project assets to be an array of paths')
    inventory.extend(sorted(files.keys() - set(inventory)))
    manifest = nen_manifest(manifest)
    compile_project(project_snapshot(destination, manifest, documents={key: document}))
    if apply:
        if new:
            root.mkdir()
        try:
            _publish(destination, manifest, entry, document, additions, versions)
        except BaseException:
            if new and not any(root.iterdir()):
                root.rmdir()
            raise
    return dict(applied=apply, scene=key, nodes=len(graph['nodes']), functions=len(graph.get('functions', [])),
                added=list(additions), reused=reused)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--scene', help='Source scene ID, defaults to the entry scene')
    parser.add_argument('--as', dest='new_id', help='Scene ID to create in the destination')
    parser.add_argument('--new', action='store_true', help='Export to a new standalone project folder')
    parser.add_argument('--all-assets', action='store_true', help='Include the entire source assets tree')
    parser.add_argument('--apply', action='store_true', help='Write the transfer after validation')
    try:
        report = transfer(**vars(parser.parse_args(argv)))
    except (KeyError, OSError, RuntimeError, ValueError, TypeError) as error:
        print(error, file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
