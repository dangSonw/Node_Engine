"""Prepare NodeSCP edits on copies, compile them, then commit to the editor undo stack."""
from contextlib import ExitStack
from copy import deepcopy
import json

from editor.core.app_widgets import insert_widget, WIDGETS
from editor.core import game_hud
from editor.core.functions import function_scope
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
from .graph_text import GraphText, check_expansion
from .function_text import define_function
from .scene_assets import SceneAssets
from . import asset_library, body_commands, scene_commands
from . import motion_sound, shape_edits
from .scene_text import parse_edit
from editor.core.graph_prune import prune_graph
from editor.core.node_catalog import modes
from editor.core.compact_nodes import _default_label


# Optional fields are suffixed with '?' in the protocol description.
TRANSFORM = 'name? position? rotation? scale? parent?'
PROFILE_BATCH_BYTES = 64 * 1024 * 1024
OPERATIONS = {
    **motion_sound.OPERATIONS,
    **shape_edits.OPERATIONS,
    **game_hud.OPERATIONS, **scene_commands.OPERATIONS,
    **asset_library.OPERATIONS, **body_commands.OPERATIONS,
    'graph': 'code',
    'function.add': 'code',
    'graph.prune': 'named? merge? inline?',
    'node.mode': 'id type values?',
    'node.add': 'id type values? position?', 'node.set': 'id values',
    'node.remove': 'id', 'wire.connect': 'from to', 'wire.disconnect': 'from to',
    'entity.put': 'id properties', 'variable.set': 'name value',
    'primitive.add': f'id shape segments? material? solid? body? {TRANSFORM}',
    'profile.add': f'id mode profile path? detail? material? {TRANSFORM}',
    'profile.set': 'id mode? profile? path? detail?',
    'mesh.move': 'id source kind number offset',
    'animation.set': 'id source clip tracks create?',
    'event.add': 'id name parameters?', 'cutscene.set': 'cues', 'dialogue.set': 'dialogue',
    'weather.set': 'weather', 'atmosphere.set': 'atmosphere',
    'sprite.add': (f'id texture asset? {TRANSFORM} width? height? columns? rows? pivot? filter? '
                   'frame? flip_x? flip_y? sorting_layer? sorting_order?'),
    'ui.put': 'id name rml', 'widget.add': 'template widget asset?',
}


def update_graph(graph, registry, op, args, *, nodes=None, edges=None):
    if op.startswith('wire.'):
        edge = {side: args[side] for side in ('from', 'to')}
        if not all(isinstance(pair, list) and len(pair) == 2 and all(isinstance(p, str) for p in pair)
                   for pair in edge.values()):
            raise ValueError('Wire endpoints must be [node ID, port name]')
        key = (tuple(edge['from']), tuple(edge['to']))
        if op == 'wire.disconnect':
            graph['links'].remove(edge)
            if edges is not None:
                edges.discard(key)
        elif edges is not None:
            if key not in edges:
                graph['links'].append(edge)
                edges.add(key)
        elif edge not in graph['links']:
            graph['links'].append(edge)
        return
    nid = args['id']
    if not isinstance(nid, str):
        raise ValueError('Node ID must be a string')
    node = nodes.get(nid) if nodes is not None else next((n for n in graph['nodes'] if n['id'] == nid), None)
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
        if nodes is not None:
            nodes[nid] = node
    elif node is None:
        raise ValueError(f'Unknown node {nid}')
    if op == 'node.mode':
        previous = registry[node['type']]
        kind = args['type']
        choices = modes(registry, previous, registry.nodes.values())
        spec = next((s for s in choices if kind in (s.id, s.name)), None)
        if not spec or node.get('code'):
            raise ValueError(f'{nid}: choose a mode from the same family on a node without embedded code')
        old_inputs = {(p.name, p.type) for p in previous.data_inputs}
        node['values'] = {p.name: node['values'][p.name] for p in spec.data_inputs
                          if (p.name, p.type) in old_inputs and p.name in node['values']}
        if _default_label(node, registry) and previous.id != spec.id:
            node.pop('label', None)
        node['type'] = spec.id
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
    if op in ('primitive.add', 'profile.add', 'mesh.instances', 'geometry.set', 'parallax.set'):
        material = args.get('material')
        if isinstance(material, str) and material.startswith('#'):
            args = dict(args, material=scene_commands.color_material(scene, material))
    if op in shape_edits.OPERATIONS:
        return shape_edits.apply_operation(scene, args, scene_assets)
    if op in game_hud.OPERATIONS:
        # Refer to a library import from this same batch with @assetId.
        for field in ('icon', 'activeIcon', 'emptyIcon'):
            path = args.get(field)
            if isinstance(path, str) and path.startswith('@'):
                record = scene.get('library_assets', {}).get(path[1:])
                if not record or record['kind'] != '2D':
                    raise ValueError(f'Unknown image asset: {path}')
                args = dict(args, **{field:record['path']})
        return game_hud.apply_operation(scene, args)
    if op in asset_library.OPERATIONS:
        return asset_library.apply_operation(scene, args, scene_assets)
    if op in scene_commands.OPERATIONS:
        return scene_commands.apply_operation(scene, args, scene_assets)
    if op in body_commands.OPERATIONS:
        return body_commands.apply_operation(scene, args)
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
    elif op in ('weather.set', 'atmosphere.set'):
        feature = op.split('.')[0]
        settings = args[feature]
        if settings is None:
            scene.get('features', {}).get('3d', {}).pop(feature, None)
        else:
            allowed = ({'preset', 'fog', 'cycle_seconds'} if feature == 'atmosphere'
                       else {'kind', 'intensity_variable', 'lightning', 'zones', *WEATHER_CONTROLS})
            if not isinstance(settings, dict) or settings.keys() - allowed:
                raise ValueError(f'Expected {feature} settings from describe or null to disable {feature}')
            scene.setdefault('features', {}).setdefault('3d', {})[feature] = settings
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
    objects = {n.model.custom_properties['stable_id']: n for n in graph.all_nodes()}
    old = {n['id']: n for n in before['nodes']}
    new = {n['id']: n for n in after['nodes']}
    old_edges, new_edges = wire_set(before), wire_set(after)
    replaced = {key for key in old.keys() & new.keys() if old[key]['type'] != new[key]['type']}
    preserved = {edge for edge in old_edges & new_edges
                 if edge[0][0] not in replaced and edge[1][0] not in replaced}
    for (src, out), (dst, inp) in sorted(old_edges - preserved):
        objects[src].outputs()[out].disconnect_from(objects[dst].inputs()[inp])
    for nid in (old.keys() - new.keys()) | replaced:
        graph.delete_node(objects.pop(nid))
    for nid, data in new.items():
        if old.get(nid) == data:
            continue
        if nid not in objects:
            spec = adapter.registry[data['type']]
            obj = graph.create_node('obsidian.' + class_name(spec), name=data.get('label'),
                                    pos=data['position'], selected=False)
            obj.set_property('stable_id', nid, push_undo=False)
            objects[nid] = obj
        for name, value in data['values'].items():
            obj = objects[nid]
            if nid not in old or nid in replaced:
                # A new node's own undo command already owns its initial pin values.
                obj.model.custom_properties['value_' + name] = deepcopy(value)
            elif obj.get_property('value_' + name) != value:
                obj.set_property('value_' + name, value)
    for (src, out), (dst, inp) in sorted(new_edges - preserved):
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
    compare('functions', by_id(old_graph.get('functions', [])), by_id(graph.get('functions', [])))
    compare('events', by_id(old_graph.get('event_definitions', [])), by_id(graph.get('event_definitions', [])))
    old_edges, new_edges = wire_set(old_graph), wire_set(graph)
    if old_edges != new_edges:
        def endpoints(edges):
            return [{'from': list(source), 'to': list(target)} for source, target in sorted(edges)]
        changes['wires'] = dict(added=endpoints(new_edges - old_edges), removed=endpoints(old_edges - new_edges))
    compare('variables', old_scene['variables'], scene['variables'])
    for group, name in (('3d', 'weather'), ('3d', 'atmosphere'), ('3d', 'cutscene'), ('gameplay', 'dialogue'),
                        ('gameplay', 'contact_sounds')):
        old = old_scene.get('features', {}).get(group, {}).get(name)
        new = scene.get('features', {}).get(group, {}).get(name)
        if old != new:
            changes[name] = dict(before=old, after=new)
    for section in ('entities', 'ui_assets', 'sprite_assets', 'audio_assets', 'material_assets'):
        compare(section, by_id(old_scene.get(section, [])), by_id(scene.get(section, [])))
    compare('library_assets', old_scene.get('library_assets', {}), scene.get('library_assets', {}))
    def other_features(source):
        return {k: v for k, v in source.get('features', {}).get('3d', {}).items()
                if k not in ('weather', 'atmosphere', 'cutscene')}
    compare('features_3d', other_features(old_scene), other_features(scene))
    if files:
        changes['files'] = dict(added=sorted(files))
    return changes


def apply_batch(window, operations, function=None, label='NodeSCP edit', *, preview=False, before=None,
                replay=False):
    if isinstance(operations, str):
        operations = parse_edit(operations, OPERATIONS)
    if not isinstance(operations, list) or not 1 <= len(operations) <= 512 or not entity_text(label, 128):
        raise ValueError('Supply 1–512 operations and a short undo label')
    if before is None:
        before = window.adapter.document()
    # Main-graph edits append/remove links, replace whole pin values and
    # append event definitions. Nested literal values are never edited in place.
    if function is None:
        document = dict(before, links=list(before['links']), nodes=[
            dict(node, values=node['values'].copy()) for node in before['nodes']])
        if 'event_definitions' in before:
            document['event_definitions'] = list(before['event_definitions'])
    else:
        document = deepcopy(before)
    scene = deepcopy(window.scene)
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
    protected = {nid for sid, nid in window.graph_debugger.entries() if sid == window.scene_id}
    elements = prepare_operations(operations, graph, registry, scene, assets, function, protected)
    program = compile_project(window.snapshot_project(scene=scene, graph=document, preview=replay))
    check_timeline_clips(scene, window.scene, operations, document.get('event_definitions', []), assets)
    motion_sound.check_assets(scene, operations, assets)
    files = assets.pending_files(scene)
    if replay:
        return program, files
    if preview:
        changes = batch_changes(old_graph, graph, window.scene, scene, files)
        return dict(valid=True, changes=changes, elements=elements)
    changed = document != before or scene != window.scene
    if not changed and not files:
        return elements
    with ExitStack() as rollback:
        assets.install(files, rollback)
        if changed:
            commit_batch(window, function, label, before, document, scene)
        rollback.pop_all()
    if assets.meshes or assets.animations.copies or assets.library_files:
        try:
            window.refresh_assets()
        except OSError as error:
            window.console.appendPlainText(f'Could not refresh the asset list: {error}')
    return elements


def expand_graph(graph, registry, code, removed, limit, variables=None):
    text = GraphText(graph, registry, removed, limit, variables)
    steps = text.expand(code)
    nodes = {n['id']: n for n in graph['nodes']}
    edges = wire_set(graph)
    for step in steps:
        update_graph(graph, registry, step['op'], step, nodes=nodes, edges=edges)
    return dict(nodes=text.created, operations=len(steps))


def prepare_operations(operations, graph, registry, scene, assets, function, protected=()):
    elements = {}
    profiles = ProfileEdits(assets)
    had_features = 'features' in scene
    original_groups = set(scene.get('features', {}))
    removed = set()
    remaining = 512 - len(operations)
    for i, args in enumerate(operations):
        try:
            op = args['op']
            fields = OPERATIONS[op].split()
            if {k for k in fields if not k.endswith('?')} - args.keys() or args.keys() - {'op', *(k.rstrip('?') for k in fields)}:
                raise ValueError(f'Expected {OPERATIONS[op]}')
            if op == 'graph':
                expansion = expand_graph(graph, registry, args['code'], removed, remaining + 1, scene['variables'])
                remaining -= expansion['operations'] - 1
                elements[str(i)] = expansion
            elif op == 'function.add':
                if function is not None:
                    raise ValueError('Declare functions from the main graph')
                try:
                    registry, definition, code = define_function(args['code'], graph, registry)
                except (RecursionError, OverflowError) as exc:
                    raise ValueError('Function expression too complex') from exc
                body = definition['graph']
                local = function_scope(registry, definition)
                expansion = expand_graph(body, local, code, set(), remaining, scene['variables'])
                remaining -= expansion['operations']
                body['nodes'][1]['position'] = [max(n['position'][0] for n in body['nodes']) + 320, 0]
                check_expansion(body, local)
                elements[str(i)] = dict(id=definition['id'], name=definition['name'], **expansion)
            elif op in motion_sound.OPERATIONS:
                result = motion_sound.apply_operation(scene, args)
                if 'code' in result:
                    if function is not None:
                        raise ValueError('Use a main graph for motion and audio recipes')
                    expansion = expand_graph(graph, registry, result['code'], removed, remaining + 1, scene['variables'])
                    remaining -= expansion['operations'] - 1
                    result.update(expansion)
                elements[str(i)] = result
            elif op == 'graph.prune':
                if any(type(v) is not bool for k, v in args.items() if k != 'op'):
                    raise ValueError('Use booleans for named, merge and inline')
                report = prune_graph(graph, registry, protected, named=args.get('named', False),
                                     merge=args.get('merge', True), inline=args.get('inline', False))
                removed.update(report['unused'])
                removed.update(report['merged'])
                removed.update(report.get('inlined', ()))
                elements[str(i)] = report
            elif op == 'event.add':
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
    if any(op['op'] == 'graph' or op['op'] in motion_sound.OPERATIONS for op in operations):
        check_expansion(graph, registry)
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
        if function is None and document != before:
            if document.get('functions', []) != before.get('functions', []):
                stack.push(FunctionsCommand(window, document['functions'], label))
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
