"""Prepare NodeSCP edits on copies, compile them, then commit to the editor undo stack."""
from contextlib import ExitStack
from copy import deepcopy
import json

from editor.core.app_widgets import insert_widget, WIDGETS
from editor.core.feature_pipeline import WEATHER_CONTROLS
from editor.core.prefabs import record_instance_write
from editor.core.profile_mesh import profile_file, profile_settings
from editor.core.projects import compile_project
from editor.core.scene import finite_number, entity_text
from editor.core.switches import node_spec
from editor.ui.events import EventsCommand
from editor.ui.graph import class_name
from editor.ui.functions import FunctionsCommand
from .chapter import add_event, check_timeline_clips, set_cutscene, set_dialogue
from .scene_assets import SceneAssets


# Optional fields are suffixed with '?' in the protocol description.
TRANSFORM = 'name? position? rotation? scale? parent?'
PROFILE_BATCH_BYTES = 64 * 1024 * 1024
OPERATIONS = {
    'node.add': 'id type values? position?', 'node.set': 'id values',
    'node.remove': 'id', 'wire.connect': 'from to', 'wire.disconnect': 'from to',
    'entity.put': 'id properties', 'variable.set': 'name value',
    'primitive.add': f'id shape segments? material? solid? {TRANSFORM}',
    'profile.add': f'id mode profile path? detail? material? {TRANSFORM}',
    'profile.set': 'id mode? profile? path? detail?',
    'mesh.move': 'id source kind number offset',
    'animation.set': 'id source clip tracks create?',
    'event.add': 'id name parameters?', 'cutscene.set': 'cues', 'dialogue.set': 'dialogue',
    'weather.set': 'weather',
    'sprite.add': (f'id texture asset? {TRANSFORM} width? height? columns? rows? pivot? filter? '
                   'frame? flip_x? flip_y? sorting_layer? sorting_order?'),
    'ui.put': 'id name rml', 'widget.add': 'template widget asset?',
}


def update_graph(graph, registry, op, args):
    if op.startswith('wire.'):
        edge = {side: args[side] for side in ('from', 'to')}
        if not all(isinstance(pair, list) and len(pair) == 2 and all(isinstance(p, str) for p in pair)
                   for pair in edge.values()):
            raise ValueError('Wire endpoints must be [node ID, port name]')
        if op == 'wire.disconnect':
            graph['links'].remove(edge)
        elif edge not in graph['links']:
            graph['links'].append(edge)
        return
    nid = args['id']
    if not isinstance(nid, str):
        raise ValueError('Node ID must be a string')
    node = next((n for n in graph['nodes'] if n['id'] == nid), None)
    if op == 'node.add':
        if node is not None:
            raise ValueError(f'Duplicate node ID {nid}')
        kind = args['type']
        spec = registry[kind] if type(kind) is int else registry.by_name(kind)
        i = len(graph['nodes'])
        pos = args.get('position', [(i % 5) * 260, (i // 5) * 180])
        if not isinstance(pos, list) or len(pos) != 2 or not all(finite_number(x) for x in pos):
            raise ValueError('Expected two finite coordinates')
        node = dict(id=nid, type=spec.id, values={}, position=pos)
        graph['nodes'].append(node)
    elif node is None:
        raise ValueError(f'Unknown node {nid}')
    if op == 'node.remove':
        graph['nodes'].remove(node)
        graph['links'] = [e for e in graph['links'] if nid not in (e['from'][0], e['to'][0])]
        return
    values = args.get('values', {})
    inputs = {p.name for p in node_spec(registry, node).data_inputs}
    if not isinstance(values, dict) or values.keys() - inputs:
        raise ValueError(f'{nid} accepts data inputs {sorted(inputs)}')
    node.setdefault('values', {}).update(values)


class ProfileEdits:
    """Keep recipe lookup and geometry reuse local to one validated edit batch."""
    def __init__(self, assets):
        self.assets = assets
        self.inputs = {}
        self.results = {}
        self.generated_bytes = 0

    def bind(self, scene, entity, args):
        if args['op'] == 'profile.add':
            mode, profile, path, detail = args['mode'], args['profile'], [], 16
            scale = entity['scale']
            if (not isinstance(scale, list) or len(scale) != 3 or
                    not all(finite_number(v) and .01 <= v <= 10000 for v in scale)):
                raise ValueError('Profile scale needs three numbers from 0.01 to 10000')
            if 'material' in args:
                entity['material'] = dict(asset=args['material'], overrides={})
        else:
            original = entity.get('mesh', '')
            if original not in self.inputs:
                self.inputs[original] = profile_settings(self.assets.root, original)
            mode, profile, path, detail = self.inputs[original]
            mode = args.get('mode', mode)
            profile = args.get('profile', profile)
        path = args.get('path', [] if mode == 'Revolve' else path)
        if mode == 'Revolve' and path != []:
            raise ValueError('Revolve takes a radius/height profile without a path')
        detail = args.get('detail', detail)
        recipe = mode, profile, path, detail
        key = json.dumps(recipe, separators=(',', ':'), allow_nan=False)
        if key not in self.results:
            content, result = profile_file(*recipe)
            self.generated_bytes += len(content)
            if self.generated_bytes > PROFILE_BATCH_BYTES:
                raise ValueError('Split profile edits into batches of at most 64 MiB of unique meshes')
            relative = result['mesh']
            self.assets.meshes[relative] = relative, content
            self.inputs[relative] = recipe
            self.results[key] = result
        result = self.results[key]
        if entity.get('mesh') != result['mesh']:
            if args['op'] == 'profile.set':
                record_instance_write(scene, entity['id'], 'mesh')
            entity['mesh'] = result['mesh']
        return dict(id=entity['id'], **result)


def update_scene(scene, op, args, scene_assets, profiles):
    if op == 'mesh.move':
        return scene_assets.move_mesh(scene, args)
    if op == 'animation.set':
        return scene_assets.animations.bind(scene, args)
    if op == 'variable.set':
        scene['variables'][args['name']] = args['value']
    elif op == 'cutscene.set':
        set_cutscene(scene, args['cues'])
    elif op == 'dialogue.set':
        set_dialogue(scene, args['dialogue'])
    elif op == 'weather.set':
        weather = args['weather']
        if weather is None:
            scene.get('features', {}).get('3d', {}).pop('weather', None)
        else:
            allowed = {'kind', 'intensity_variable', 'lightning', 'zones', *WEATHER_CONTROLS}
            if not isinstance(weather, dict) or weather.keys() - allowed:
                raise ValueError('Expected weather settings from describe or null to disable weather')
            scene.setdefault('features', {}).setdefault('3d', {})['weather'] = weather
    elif op in ('entity.put', 'primitive.add', 'sprite.add', 'profile.add', 'profile.set'):
        eid = args['id']
        entity = next((e for e in scene['entities'] if e['id'] == eid), None)
        if op == 'profile.set':
            if entity is None:
                raise ValueError(f'Unknown entity {eid}')
            return profiles.bind(scene, entity, args)
        if op != 'entity.put' and entity is not None:
            raise ValueError(f'Duplicate entity ID {eid}')
        if entity is None:
            entity = dict(id=eid, name=eid, position=[0,0,0], rotation=[0,0,0], scale=[1,1,1])
            scene['entities'].append(entity)
        if op != 'entity.put':
            for key in ('name', 'position', 'rotation', 'scale', 'parent', 'sorting_layer', 'sorting_order'):
                if key in args:
                    entity[key] = args[key]
            if op == 'primitive.add':
                return scene_assets.primitive(entity, args)
            if op == 'profile.add':
                return profiles.bind(scene, entity, args)
            return scene_assets.sprite(scene, entity, args)
        props = args['properties']
        if not isinstance(props, dict) or props.keys() - {
            'name','position','rotation','scale','parent','mesh','visible','active','camera',
            'rigid_body','material','sprite','sprite_state','layer','tags','components'
        }:
            raise ValueError('Unknown entity properties')
        entity.update(props)
    elif op == 'ui.put':
        asset = dict(version=1, type='ui', id=args['id'], name=args['name'], rml=args['rml'])
        assets = scene.setdefault('ui_assets', [])
        assets[:] = [asset if a['id'] == asset['id'] else a for a in assets]
        if asset not in assets:
            assets.append(asset)
    elif op == 'widget.add':
        asset = next(a for a in scene.get('ui_assets', []) if a['id'] == args['template'])
        if not any(args['widget'] in group for group in WIDGETS.values()):
            raise ValueError('Unknown widget')
        asset['rml'], element = insert_widget(asset['rml'], args['widget'], args.get('asset', ''))
        return element


def wire_set(graph):
    return {(tuple(edge['from']), tuple(edge['to'])) for edge in graph['links']}


def commit_graph(adapter, before, after):
    graph = adapter.graph
    objects = {n.get_property('stable_id'): n for n in graph.all_nodes()}
    old = {n['id']: n for n in before['nodes']}
    new = {n['id']: n for n in after['nodes']}
    old_edges, new_edges = wire_set(before), wire_set(after)
    for (src, out), (dst, inp) in sorted(old_edges - new_edges):
        objects[src].outputs()[out].disconnect_from(objects[dst].inputs()[inp])
    for nid in old.keys() - new.keys():
        graph.delete_node(objects.pop(nid))
    for nid, data in new.items():
        if nid in old and old[nid]['type'] != data['type']:
            raise ValueError('Use a fresh ID for a different node type')
        if nid not in old:
            spec = adapter.registry[data['type']]
            obj = graph.create_node('obsidian.' + class_name(spec), pos=data['position'], selected=False)
            obj.set_property('stable_id', nid, push_undo=False)
            objects[nid] = obj
        for name, value in data['values'].items():
            if objects[nid].get_property('value_' + name) != value:
                objects[nid].set_property('value_' + name, value)
    for (src, out), (dst, inp) in sorted(new_edges - old_edges):
        source, target = objects[src].outputs()[out], objects[dst].inputs()[inp]
        source.connect_to(target)
        if target not in source.connected_ports():
            raise ValueError(f'Editor rejected wire {src}.{out} to {dst}.{inp}')


def batch_changes(old_graph, graph, old_scene, scene, files):
    """Summarize net changes, including wires dropped by node.remove."""
    changes = {}

    def compare(section, old, new):
        added = sorted(new.keys() - old.keys())
        removed = sorted(old.keys() - new.keys())
        updated = sorted(key for key in old.keys() & new.keys() if old[key] != new[key])
        if added or removed or updated:
            changes[section] = dict(added=added, updated=updated, removed=removed)

    def by_id(items):
        return {item['id']: item for item in items}

    compare('nodes', by_id(old_graph['nodes']), by_id(graph['nodes']))
    compare('events', by_id(old_graph.get('event_definitions', [])), by_id(graph.get('event_definitions', [])))
    old_edges, new_edges = wire_set(old_graph), wire_set(graph)
    if old_edges != new_edges:
        def endpoints(edges):
            return [{'from': list(source), 'to': list(target)} for source, target in sorted(edges)]
        changes['wires'] = dict(added=endpoints(new_edges - old_edges), removed=endpoints(old_edges - new_edges))
    compare('variables', old_scene['variables'], scene['variables'])
    for group, name in (('3d', 'weather'), ('3d', 'cutscene'), ('gameplay', 'dialogue')):
        old = old_scene.get('features', {}).get(group, {}).get(name)
        new = scene.get('features', {}).get(group, {}).get(name)
        if old != new:
            changes[name] = dict(before=old, after=new)
    for section in ('entities', 'ui_assets', 'sprite_assets'):
        compare(section, by_id(old_scene.get(section, [])), by_id(scene.get(section, [])))
    if files:
        changes['files'] = dict(added=sorted(files))
    return changes


def apply_batch(window, operations, function=None, label='NodeSCP edit', *, preview=False):
    if not isinstance(operations, list) or not 1 <= len(operations) <= 512 or not entity_text(label, 128):
        raise ValueError('Supply 1–512 operations and a short undo label')
    before = window.adapter.document()
    document, scene = deepcopy(before), deepcopy(window.scene)
    old_graph, graph = before, document
    registry = window.adapter.registry
    if function is not None:
        from editor.core.functions import scoped_registry
        index = next((i for i, f in enumerate(document.get('functions', [])) if f['id'] == function), None)
        if index is None:
            raise ValueError('Unknown function ID')
        old_graph = before['functions'][index]['graph']
        graph = document['functions'][index]['graph']
        registry = scoped_registry(registry, document['functions'], function, document.get('event_definitions', []))
    assets = SceneAssets(window.project_path.parent)
    elements = prepare_operations(operations, graph, registry, scene, assets, function)
    compile_project(window.snapshot_project(scene=scene, graph=document))
    check_timeline_clips(scene, window.scene, operations, document.get('event_definitions', []), assets)
    files = assets.pending_files(scene)
    if preview:
        changes = batch_changes(old_graph, graph, window.scene, scene, files)
        return dict(valid=True, changes=changes, elements=elements)
    if document == before and scene == window.scene:
        return elements
    with ExitStack() as rollback:
        assets.install(files, rollback)
        commit_batch(window, function, label, before, document, scene)
        rollback.pop_all()
    if assets.meshes or assets.animations.copies:
        try:
            window.refresh_assets()
        except OSError as error:
            window.console.appendPlainText(f'Could not refresh the asset list: {error}')
    return elements


def prepare_operations(operations, graph, registry, scene, assets, function):
    elements = {}
    profiles = ProfileEdits(assets)
    had_features = 'features' in scene
    original_groups = set(scene.get('features', {}))
    removed = set()
    for i, args in enumerate(operations):
        try:
            op = args['op']
            fields = OPERATIONS[op].split()
            if {k for k in fields if not k.endswith('?')} - args.keys() or args.keys() - {'op', *(k.rstrip('?') for k in fields)}:
                raise ValueError(f'Expected {OPERATIONS[op]}')
            if op == 'event.add':
                if function is not None:
                    raise ValueError('Define project events in the main graph')
                registry = add_event(graph, registry, args)
            elif op.startswith(('node.', 'wire.')):
                if op == 'node.remove':
                    removed.add(args['id'])
                if op == 'node.add' and args['id'] in removed:
                    raise ValueError('Use a fresh ID for a replacement node')
                update_graph(graph, registry, op, args)
            else:
                result = update_scene(scene, op, args, assets, profiles)
                if result is not None:
                    elements[str(i)] = result
        except (ValueError, TypeError, KeyError, StopIteration, AttributeError, OSError) as error:
            raise ValueError(f'Operation {i + 1}: {error or "unknown item"}') from error
    # A set followed by disable must preserve absent sections and the original revision.
    for group in ('3d', 'gameplay'):
        if group not in original_groups and scene.get('features', {}).get(group) == {}:
            del scene['features'][group]
    if not had_features and scene.get('features') == {}:
        del scene['features']
    return elements


def commit_batch(window, function, label, before, document, scene):
    adapter = window.adapter
    stack = adapter.graph.undo_stack()
    adapter.loading = True
    stack.beginMacro(label)
    try:
        if function is None:
            if document.get('event_definitions') != before.get('event_definitions'):
                stack.push(EventsCommand(window, document['event_definitions'], label))
            commit_graph(adapter, before, document)
        elif document != before:
            stack.push(FunctionsCommand(window, document['functions'], label))
        window.push_scene(label, scene, window.selected_entity_ids())
    except Exception:
        stack.endMacro()
        stack.undo()
        stack.command(stack.index()).setObsolete(True)
        stack.redo()
        raise
    else:
        stack.endMacro()
    finally:
        adapter.loading = False
        window.document_changed()
        window.refresh_actions()
