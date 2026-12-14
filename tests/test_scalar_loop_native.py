"""A batched scalar recurrence must preserve every checked execution boundary."""
import json

import pytest

from editor.core.builder import GraphBuilder
from tests.test_native import native


def recurrence(factor, dynamic=False):
    graph = GraphBuilder()
    graph.add('start', 'On Game Start')
    graph.add('init', 'Set Variable', Name='x', Value=2.)
    graph.add('loop', 'For Loop', Count=12)
    graph.add('read', 'Get Variable', Name='x')
    graph.add('scale', 'Multiply', B=factor)
    graph.add('offset', 'Subtract', B=1.)
    graph.add('save', 'Set Variable', Name='x')
    graph.connect('start', 'Out', 'init', 'In').connect('init', 'Out', 'loop', 'In')
    graph.connect('loop', 'Body', 'save', 'In')
    graph.connect('read', 'Value', 'scale', 'A').connect('scale', 'Value', 'offset', 'A')
    if dynamic:
        graph.connect('read', 'Value', 'offset', 'B')
    graph.connect('offset', 'Value', 'save', 'Value')
    return graph.compile()


@pytest.mark.parametrize('factor,dynamic,budget,expected', [
    (2., False, 62, 4097.),
    (2., False, 45, 'offset'),  # Two startup ticks, eight complete iterations, three ticks.
    (1e50, False, 62, 'scale'),  # Fails after the initial checked iteration.
    (3., True, 74, 8192.),  # A mutable second operand must be re-read each time.
])
def test_interpreted_scalar_recurrence(native, factor, dynamic, budget, expected):
    hosts = native(program=recurrence(factor, dynamic), frames=0, extra=['--budget', str(budget)])
    for result in hosts:
        if isinstance(expected, str):
            assert result.returncode == 1
            assert json.loads(result.stderr)['node'] == expected
        else:
            assert result.returncode == 0, result.stderr
            assert json.loads(result.stdout)['variables']['x'] == expected
