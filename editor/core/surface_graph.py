"""Compile the surface graph to bounded, ordered GPU instructions shared by all targets."""
import math

OPERATIONS = ('Color', 'UV', 'Normal', 'Texture', 'Add', 'Multiply', 'Mix', 'Checker', 'Sine')
INPUT_COUNTS = (0, 0, 0, 0, 2, 2, 2, 1, 1)
LIMIT = 24


def default_graph():
    return {'version': 1, 'output': 'base', 'edges': [], 'nodes': [
        {'id': 'base', 'op': 'Texture', 'inputs': [], 'value': [1, 1, 1]}]}


def compile_surface(graph):
    nodes = graph.get('nodes', [])
    if not isinstance(nodes, list) or not 1 <= len(nodes) <= LIMIT:
        raise ValueError(f'Surface graph needs 1 to {LIMIT} nodes')
    by_id = {}
    for node in nodes:
        name = node.get('id') if isinstance(node, dict) else None
        if not isinstance(name, str) or not name.strip() or name in by_id:
            raise ValueError(f'{name}: node ID must be a unique name')
        by_id[name] = node
    order, active, registers, instructions = [], set(), {}, []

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
                type(v) not in (int, float) or not math.isfinite(v) or abs(v) > 1024 for v in value):
            raise ValueError(f'{name}: expected three finite values between -1024 and 1024')
        indices = [visit(i, name) for i in inputs] + [0, 0]
        registers[name] = len(instructions)
        instructions.append([[code, indices[0], indices[1], 0], value + [0]])
        active.remove(name)
        order.append(name)
        return registers[name]

    output = visit(graph.get('output'), 'Surface output')
    for node_id in by_id:
        visit(node_id, node_id)
    return {'instructions': instructions, 'output': output}
