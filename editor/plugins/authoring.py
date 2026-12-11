"""Prepare NodeSCP edits on copies, compile them, then commit to the editor undo stack."""
from copy import deepcopy

from editor.core.app_widgets import insert_widget, WIDGETS
from editor.core.projects import compile_project
from editor.core.scene import finite_number, entity_text
from editor.core.switches import node_spec
from editor.ui.graph import class_name
from editor.ui.functions import FunctionsCommand


# Optional fields are suffixed with '?' in the protocol description.
OPERATIONS = {
    'node.add': 'id type values? position?', 'node.set': 'id values',
    'node.remove': 'id', 'wire.connect': 'from to', 'wire.disconnect': 'from to',
    'entity.put': 'id properties', 'variable.set': 'name value',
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


def update_scene(scene, op, args):
    if op == 'variable.set':
        scene['variables'][args['name']] = args['value']
    elif op == 'entity.put':
        eid = args['id']
        props = args['properties']
        if not isinstance(props, dict) or props.keys() - {
            'name','position','rotation','scale','parent','mesh','visible','active','camera',
            'rigid_body','material','sprite','sprite_state','layer','tags','components'
        }:
            raise ValueError('Unknown entity properties')
        entity = next((e for e in scene['entities'] if e['id'] == eid), None)
        if entity is None:
            entity = dict(id=eid, name=eid, position=[0,0,0], rotation=[0,0,0], scale=[1,1,1])
            scene['entities'].append(entity)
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


def apply_batch(window, operations, function=None, label='NodeSCP edit'):
    if not isinstance(operations, list) or not 1 <= len(operations) <= 512 or not entity_text(label, 128):
        raise ValueError('Supply 1–512 operations and a short undo label')
    before = window.adapter.document()
    document, scene = deepcopy(before), deepcopy(window.scene)
    graph = document
    registry = window.adapter.registry
    if function is not None:
        from editor.core.functions import scoped_registry
        definition = next((f for f in document.get('functions', []) if f['id'] == function), None)
        if definition is None:
            raise ValueError('Unknown function ID')
        graph = definition['graph']
        registry = scoped_registry(registry, document['functions'], function, document.get('event_definitions', []))
    elements = {}
    removed = set()
    for i, args in enumerate(operations):
        try:
            op = args['op']
            fields = OPERATIONS[op].split()
            if {k for k in fields if not k.endswith('?')} - args.keys() or args.keys() - {'op', *(k.rstrip('?') for k in fields)}:
                raise ValueError(f'Expected {OPERATIONS[op]}')
            if op.startswith(('node.', 'wire.')):
                if op == 'node.remove':
                    removed.add(args['id'])
                if op == 'node.add' and args['id'] in removed:
                    raise ValueError('Use a fresh ID for a replacement node')
                update_graph(graph, registry, op, args)
            else:
                result = update_scene(scene, op, args)
                if result is not None:
                    elements[str(i)] = result
        except (ValueError, TypeError, KeyError, StopIteration, AttributeError) as error:
            raise ValueError(f'Operation {i + 1}: {error or "unknown item"}') from error
    compile_project(window.snapshot_project(scene=scene, graph=document))
    if document == before and scene == window.scene:
        return elements
    adapter = window.adapter
    stack = adapter.graph.undo_stack()
    adapter.loading = True
    stack.beginMacro(label)
    try:
        if function is None:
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
    return elements
