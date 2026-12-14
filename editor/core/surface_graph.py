"""Compile the surface graph to bounded, ordered GPU instructions shared by all targets."""
import re

# The order is the on-disk opcode ABI, shared with SurfaceGraph.hlsli.
OPERATIONS = ('Color', 'UV', 'Normal', 'Texture', 'Add', 'Multiply', 'Mix', 'Checker', 'Sine',
              'Time', 'PanUV', 'Noise', 'DistortUV', 'SampleBase', 'SampleDetail', 'Smoothstep',
              'MaskMix', 'Fresnel', 'Saturate', 'Subtract', 'OneMinus', 'WorldPosition',
              'Dot', 'ScaleUV', 'Repeat', 'LocalUV')
INPUT_COUNTS = (0, 0, 0, 0, 2, 2, 2, 1, 1, 0, 1, 1, 2, 1, 1, 1, 3, 0, 1, 2, 1, 0, 1, 1, 1, 0)
LIMIT = 48


def default_graph():
    return {'version': 1, 'output': 'base', 'edges': [], 'nodes': [
        {'id': 'base', 'op': 'Texture', 'inputs': [], 'value': [1, 1, 1]}]}


def compile_surface(graph):
    if not isinstance(graph, dict):
        raise ValueError('Surface graph must be an object')
    nodes = graph.get('nodes', [])
    if not isinstance(nodes, list) or not 1 <= len(nodes) <= LIMIT:
        raise ValueError(f'Surface graph needs 1 to {LIMIT} nodes')
    by_id = {}
    for node in nodes:
        name = node.get('id') if isinstance(node, dict) else None
        if not isinstance(name, str) or not name.strip() or name in by_id:
            raise ValueError(f'{name}: node ID must be a unique name')
        by_id[name] = node
    active, registers, instructions = set(), {}, []

    def visit(name, owner):
        if not isinstance(name, str) or name not in by_id:
            raise ValueError(f'{owner}: missing input {name!r}')
        if name in active:
            raise ValueError(f'{name}: connection creates a cycle')
        if name in registers:
            return registers[name]
        active.add(name)
        node = by_id[name]
        op = node.get('op')
        if op not in OPERATIONS:
            raise ValueError(f'{name}: unknown operation {op!r}')
        code = OPERATIONS.index(op)
        inputs = node.get('inputs', [])
        if not isinstance(inputs, list) or len(inputs) != INPUT_COUNTS[code]:
            raise ValueError(f'{name}: {op} requires {INPUT_COUNTS[code]} inputs')
        value = node.get('value', [1, 1, 1])
        if not isinstance(value, list) or len(value) != 3 or any(
                type(v) not in (int, float) or not -1024 <= v <= 1024 for v in value):
            raise ValueError(f'{name}: expected three finite values between -1024 and 1024')
        if op == 'Smoothstep' and value[1] - value[0] < .0001:
            raise ValueError(f'{name}: Smoothstep requires Y greater than X by at least 0.0001')
        indices = [visit(i, name) for i in inputs]
        indices.extend([0] * (3 - len(indices)))
        registers[name] = len(instructions)
        instructions.append([[code, *indices], value + [0]])
        active.remove(name)
        return registers[name]

    output = visit(graph.get('output'), 'Surface output')
    opacity = visit(graph['opacity'], 'Opacity output') if 'opacity' in graph else None
    # Validate disconnected nodes for the author, but omit them from the GPU loop.
    program = {'instructions': instructions.copy(), 'output': output}
    if opacity is not None:
        program['opacity'] = opacity
    for node_id in by_id:
        visit(node_id, node_id)
    for key in ('material', 'detail_sprite'):
        if key in graph:
            if not isinstance(graph[key], str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,48}', graph[key]):
                raise ValueError(f'Invalid surface {key} ID')
            program[key] = graph[key]
    if 'detail_sprite' not in graph and any(n['op'] == 'SampleDetail' for n in nodes):
        raise ValueError('SampleDetail requires a detail sprite')
    if type(graph.get('vertex_wind', False)) is not bool:
        raise ValueError('Vertex wind must be a boolean')
    if graph.get('vertex_wind'):
        if 'material' not in graph:
            raise ValueError('Select a material to apply vertex wind')
        program['vertex_wind'] = True
    return program


def validate_surface_bindings(graph, scene):
    from . import materials, sprites
    if 'material' in graph and not any(a['id'] == graph['material'] for a in materials.scene_assets(scene)):
        raise ValueError('Surface graph references an unknown material')
    if 'detail_sprite' in graph:
        details = {a['id']: a for a in sprites.scene_assets(scene)}
        sprite = details.get(graph['detail_sprite'])
        if sprite is None or sprite['columns'] != 1 or sprite['rows'] != 1:
            raise ValueError('Surface detail must reference a single-frame sprite')
