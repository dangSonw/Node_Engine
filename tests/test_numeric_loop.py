"""Checked execution and local-variable batching must agree on side effects and failures."""
import json

import pytest

from editor.core.builder import GraphBuilder
from editor.core.codegen import CppEmitter
from tests.test_native import native


def movement(count=32, initial=0):
    graph = GraphBuilder()
    graph.add('start', 'On Game Start')
    graph.add('init', 'Set Variable', Name='speed', Value=1)
    graph.add('origin', 'Set Vector3 Variable', Name='position', Value=[0, 0, 0])
    graph.add('zero', 'Set Global Integer Variable', Name='ticks', Value=initial)
    graph.add('loop', 'For Loop', Count=count)
    graph.connect('start', 'Out', 'init', 'In').connect('init', 'Out', 'origin', 'In')
    graph.connect('origin', 'Out', 'zero', 'In').connect('zero', 'Out', 'loop', 'In')
    graph.add('speed', 'Get Variable', Name='speed')
    graph.add('faster', 'Add', B=1)
    graph.add('accelerate', 'Set Variable', Name='speed')
    graph.connect('loop', 'Body', 'accelerate', 'In')
    graph.connect('speed', 'Value', 'faster', 'A').connect('faster', 'Value', 'accelerate', 'Value')
    graph.add('position', 'Get Vector3 Variable', Name='position')
    graph.add('step', 'Make Vector3', Y=1, Z=-1)
    graph.add('offset', 'Vector Add')
    graph.add('move', 'Set Vector3 Variable', Name='position')
    graph.connect('speed', 'Value', 'step', 'X').connect('step', 'Value', 'offset', 'B')
    graph.connect('position', 'Value', 'offset', 'A').connect('offset', 'Value', 'move', 'Value')
    graph.connect('accelerate', 'Out', 'move', 'In')
    graph.add('ticks', 'Get Global Integer Variable', Name='ticks')
    graph.add('increment', 'Integer Add', B=1)
    graph.add('advance', 'Set Global Integer Variable', Name='ticks')
    graph.connect('ticks', 'Value', 'increment', 'A').connect('increment', 'Value', 'advance', 'Value')
    graph.connect('move', 'Out', 'advance', 'In')
    return graph.compile()


def test_batch_preserves_checked_loop_and_skips_unsafe_bodies():
    program = movement()
    source = CppEmitter().generate(program)
    assert 'ctx.remaining / 12' in source
    assert source.index('rt::Tick(ctx, "advance");') < source.index('#if defined(NDEBUG)')
    assert 'const int batch' not in CppEmitter().generate(movement(2))
    loop = program['events']['start'][-1]
    store = loop['body'][0]
    store['code'] = 'custom'
    assert 'const int batch' not in CppEmitter().generate(program)
    del store['code']
    store['type'] = 50090  # Explicit scene write could alias the implicit speed read.
    assert 'const int batch' not in CppEmitter().generate(program)
    store['type'] = 3005
    store['args'][0] = dict(op='call', type=3003, node='dynamic', args=[store['args'][0]])
    assert 'const int batch' not in CppEmitter().generate(program)


@pytest.mark.parametrize('initial,budget,failed_node', [
    (0, 4 + 12 * 32, None),
    (0, 4 + 12 * 10 + 6, 'step'),
    (2**63 - 18, 1000, 'increment'),
])
def test_numeric_loop_native(native, initial, budget, failed_node):
    hosts = native(program=movement(initial=initial), frames=0, extra=['--budget', str(budget)])
    for host in hosts:
        assert host.returncode == int(failed_node is not None), host.stderr
    if failed_node:
        left, right = [json.loads(h.stderr) for h in hosts]
        assert left == right
        assert left['node'] == failed_node
    else:
        left, right = [json.loads(h.stdout) for h in hosts]
        assert left == right
        assert left['variables']['position']['value'] == [560, 32, -32]
        assert left['scene']['global_variables']['ticks']['value'] == 32
