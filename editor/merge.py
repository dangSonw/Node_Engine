"""Three-way merge a NodeEngine scene, graph or set of project documents. Check only by default."""
import argparse
from graphlib import CycleError, TopologicalSorter
from heapq import heappop, heappush
import json
from pathlib import Path
import sys

from .core.compiler import compile_graph
from .core.dialogue import validate_dialogue
from .core.document import save_json
from .core.project_format import load_manifest, validate_manifest
from .core.projects import (compile_project, project_child, project_snapshot, save_project_documents,
                            scene_entries, selected_entry)
from .core.registry import Registry
from .core.scene import validate_scene
from .core.switches import node_spec


MISSING = object()
# These collections have stable IDs. Choices and timed cues depend on position.
ID_LISTS = {
    '/features/gameplay/dialogue/lines', '/event_definitions',
    '/audio_assets', '/ui_assets', '/material_assets',
    '/sprite_assets', '/sprite_state_assets', '/tilemap_assets',
}


class Conflict(ValueError):
    """Both sides changed a value or an ordering incompatibly."""


def _path(parent, key):
    return parent + '/' + str(key).replace('~', '~0').replace('/', '~1')


def _equal(a, b):
    # Python considers True and 1 identical. Graph pins distinguish these values.
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_equal(value, b[key]) for key, value in a.items())
    if isinstance(a, list):
        return len(a) == len(b) and all(_equal(x, y) for x, y in zip(a, b))
    return a == b


def _merge(base, ours, theirs, path):
    if all(isinstance(side, dict) for side in (base, ours, theirs)):
        result = {}
        for key in dict.fromkeys((*ours, *theirs, *base)):
            value = _merge(base.get(key, MISSING), ours.get(key, MISSING),
                           theirs.get(key, MISSING), _path(path, key))
            if value is not MISSING:
                result[key] = value
        return result
    if path in ID_LISTS and isinstance(ours, list) and isinstance(theirs, list):
        if base is MISSING:
            base = []
        indexed = [_index(items, path) for items in (base, ours, theirs)]
        return _merge_indexed(indexed, path)
    if _equal(ours, theirs) or _equal(base, theirs):
        return ours
    if _equal(base, ours):
        return theirs
    if ours is MISSING or theirs is MISSING:
        raise Conflict(f'{path} — deletion conflicts with an edit')
    raise Conflict(f'{path} — both sides supplied different values')


def _ordered(base, ours, theirs, merged, path):
    """Keep unchanged neighbors unless the other side reordered existing IDs."""
    original = [key for key in base if key in merged]
    sequences = [[key for key in side if key in merged] for side in (ours, theirs)]
    if sequences[0] == sequences[1]:
        return [merged[key] for key in sequences[0]]
    moved = [[key for key in order if key in base] != original for order in sequences]
    sorter = TopologicalSorter()
    for key in merged:
        sorter.add(key)
    for order, reordered in zip(sequences, moved):
        for before, after in zip(order, order[1:]):
            if reordered or not any(moved) or before not in base or after not in base:
                sorter.add(after, before)
    try:
        sorter.prepare()
    except CycleError as error:
        raise Conflict(f'{path} — incompatible order involving {error.args[1]}') from error
    # Prefer local order when concurrent additions have no relative constraint.
    priority = {key: index for index, key in enumerate(merged)}
    ready, result = [], []
    while sorter:
        for key in sorter.get_ready():
            heappush(ready, (priority[key], key))
        _, key = heappop(ready)
        result.append(merged[key])
        sorter.done(key)
    return result


def _wire_key(link, specs):
    # The compiler permits one target per execution output and one source
    # per data input. This makes a rewire conflict with deletion of that wire.
    for side in ('from', 'to'):
        endpoint = link.get(side)
        if not isinstance(endpoint, list) or len(endpoint) != 2 or not isinstance(endpoint[1], str):
            raise ValueError(f'/links — invalid {side} endpoint')
    for side, ports in (('from', 'outputs'), ('to', 'inputs')):
        node, port = link[side]
        spec = specs.get(str(node))
        if spec:
            for pin in getattr(spec, ports):
                if pin.name == port:
                    anchor = 'from' if pin.type == 'exec' else 'to'
                    return anchor + ':' + json.dumps(link[anchor], ensure_ascii=False)
    # Both nodes can have project-defined ports. The project compiler will
    # validate their signatures and uniqueness after combining the changes.
    return json.dumps([link['from'], link['to']], ensure_ascii=False)


def _index(items, path, specs=None):
    if not isinstance(items, list):
        raise ValueError(f'{path} — expected an array')
    result = {}
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(f'{path}/{index} — expected an object')
        if specs is not None:
            key = _wire_key(item, specs)
        else:
            if type(item.get('id')) not in (str, int) or item['id'] == '':
                raise ValueError(f'{path}/{index} — missing ID')
            key = str(item['id'])
        if key in result:
            raise Conflict(f'{_path(path, key)} — duplicate entry')
        result[key] = item
    return result


def _merge_indexed(indexed, path):
    merged = _merge(*indexed, path)
    return _ordered(*indexed, merged, path)


def _combine(base, ours, theirs, *, scene, registry):
    """Combine edits before validating references to other changed documents."""
    sides = (base, ours, theirs)
    if not all(isinstance(doc, dict) for doc in sides):
        raise ValueError('Each document must be a JSON object')
    fields = ('entities',) if scene else ('nodes', 'links')
    result = _merge(*({k: v for k, v in doc.items() if k not in fields} for doc in sides), '')
    for field in fields:
        path = '/' + field
        indexed = []
        for doc in sides:
            specs = None
            if field == 'links':
                specs = {str(node['id']): node_spec(registry, node) for node in doc['nodes']
                         if node.get('type') in registry.nodes}
            indexed.append(_index(doc.get(field), path, specs))
        result[field] = _merge_indexed(indexed, path)
    return result


def merge_documents(base, ours, theirs, *, project=None, scene_id=None):
    """Return a validated document, retaining original metadata and array order."""
    scene = isinstance(base, dict) and 'entities' in base
    registry = None if scene else Registry()
    result = _combine(base, ours, theirs, scene=scene, registry=registry)
    if project is not None:
        project = Path(project)
        manifest = load_manifest(project)
        entry = selected_entry(manifest, scene_id)
        other = 'graph' if scene else 'scene'
        companion = _read(project_child(project.parent, entry[other]))
        graph, world = (companion, result) if scene else (result, companion)
        compile_project(project_snapshot(project, manifest, entry['id'], graph, world))
    elif scene:
        validate_scene(result)
        gameplay = result.get('features', {}).get('gameplay', {})
        if 'dialogue' in gameplay:
            validate_dialogue(gameplay['dialogue'], result)
    else:
        compile_graph(result, registry=registry)
    return result


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('Duplicate JSON object member')
    return obj


def _read(path, expected=None):
    data = path.read_bytes()
    if expected is not None:
        if path in expected:
            raise ValueError(f'Duplicate project document path: {path}')
        expected[path] = data
    return json.loads(data.decode('utf-8-sig'), object_pairs_hook=_unique_object)


def _check_assets(root, manifest, documents):
    from .core import sprites
    from .core.asset_report import asset_report

    for record in asset_report(root, manifest, documents).values():
        if record.users and record.problems:
            raise ValueError(f"{record.path}: {', '.join(record.problems)}")
    checked = set()
    for doc in documents.values():
        for sprite in sprites.scene_assets(doc['scene']):
            layout = (sprite['texture'], sprite['columns'], sprite['rows'])
            if layout not in checked:
                try:
                    sprites.texture_file(root, sprite)
                except ValueError as error:
                    raise ValueError(f"{sprite['texture']}: {error}") from error
                checked.add(layout)


def merge_projects(base, ours, theirs, *, apply=False):
    """Merge scene and graph documents under one unchanged manifest into the local revision."""
    paths = [Path(path).resolve() for path in (base, ours, theirs)]
    expected = {}

    def read_sides(relative=None):
        sources = paths if relative is None else [project_child(path.parent, relative) for path in paths]
        return _read(sources[0]), _read(sources[1], expected), _read(sources[2])

    manifests = read_sides()
    manifest = manifests[1]
    for path, data in zip(paths, manifests):
        validate_manifest(data, require_nen=path.suffix.lower() == '.nen')
        if not _equal(data, manifest):
            raise ValueError('Resolve manifest differences before merging all scenes')

    registry = Registry()
    documents = {}
    changes = {}
    for entry in scene_entries(manifest):
        doc = documents[entry['id']] = {}
        for kind in ('scene', 'graph'):
            relative = entry[kind]
            sides = read_sides(relative)
            try:
                doc[kind] = _combine(*sides, scene=kind == 'scene', registry=registry)
            except Conflict as error:
                raise Conflict(f'{relative}{error}') from error
            if not _equal(doc[kind], sides[1]):
                changes[entry['id']] = doc

    local = paths[1]
    compile_project(project_snapshot(local, manifest, documents=documents))
    _check_assets(local.parent, manifest, documents)
    if apply and changes:
        save_project_documents(local, manifest, changes, expected=expected)
    return documents


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('base', 'ours', 'theirs'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--project', type=Path, help='Validate against the entire project')
    parser.add_argument('--scene-id', help='Scene in the project (default: entry scene)')
    parser.add_argument('--output', type=Path, help='Write only after a successful merge and validation')
    parser.add_argument('--all-scenes', action='store_true', help='Read three manifests and merge all scenes and graphs')
    parser.add_argument('--apply', action='store_true', help='With --all-scenes, save the validated result to ours')
    args = parser.parse_args(argv)
    if args.all_scenes and (args.project or args.output or args.scene_id is not None):
        parser.error('--all-scenes takes three manifests and excludes --project, --scene-id and --output')
    if args.apply and not args.all_scenes:
        parser.error('--apply requires --all-scenes')
    if args.scene_id and not args.project:
        parser.error('--scene-id requires --project')
    try:
        if args.all_scenes:
            merge_projects(args.base, args.ours, args.theirs, apply=args.apply)
            print(f'Merged into {args.ours}' if args.apply else 'Merge validated')
            return 0
        result = merge_documents(_read(args.base), _read(args.ours), _read(args.theirs),
                                 project=args.project, scene_id=args.scene_id)
        if args.output:
            save_json(args.output, result)
    except Conflict as error:
        print(f'Merge conflict at {error}', file=sys.stderr)
        return 1
    except (ValueError, TypeError, KeyError, OSError, IndexError, AttributeError) as error:
        print(f'Merge failed: {error}', file=sys.stderr)
        return 2
    print(f'Merged into {args.output}' if args.output else 'Merge validated')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
