"""Project compilation reuses independent IR bodies across editor/build processes."""
from copy import deepcopy
from dataclasses import replace
import sqlite3

import pytest

from editor.core import compiler, graph_cache
from editor.core.builder import GraphBuilder
from editor.core.document import default_scene
from editor.core.functions import new_function
from editor.core.projects import compile_project
from editor.core.registry import Registry


@pytest.fixture
def fragments(tmp_path, monkeypatch):
    monkeypatch.setattr(graph_cache, 'cache_directory', lambda: tmp_path)
    original = compiler._lower_graph
    lowered = []

    def track(nodes, inputs, edges, registry, function, origin, fail):
        lowered.append(function['name'] if function else 'events')
        return original(nodes, inputs, edges, registry, function, origin, fail)

    monkeypatch.setattr(compiler, '_lower_graph', track)
    return lowered


def snapshot():
    definitions = []
    for name in ('Tint', 'Alpha'):
        function = new_function(name, [dict(name='x', type='float')],
                                [dict(name='Result', type='float')], pure=True)
        function['graph']['nodes'].append(dict(id='gain', type=4003, values={'B': 2.}))
        function['graph']['links'] = [
            {'from': ['entry', 'x'], 'to': ['gain', 'A']},
            {'from': ['gain', 'Value'], 'to': ['return', 'Result']},
        ]
        definitions.append(function)
    graph = GraphBuilder(functions=definitions)
    graph.add('start', 'On Game Start')
    graph.add('call', 'Tint')
    graph.add('set', 'Set Variable', Name='strength')
    graph.connect('start', 'Out', 'set', 'In').connect('call', 'Result', 'set', 'Value')
    return dict(graph=graph.graph, scene=default_scene())


def test_cache_handles_edits_and_port_default_dependencies(fragments):
    data = snapshot()
    original = compile_project(data)
    assert sorted(fragments) == ['Alpha', 'Tint', 'events']
    fragments.clear()
    data['graph']['nodes'][1]['position'] = [100, 20]
    assert compile_project(data) == original
    assert not fragments
    tint = data['graph']['functions'][0]
    tint['graph']['nodes'][2]['values']['B'] = 5.
    edited = compile_project(data)
    assert fragments == ['Tint'] and edited != original
    fragments.clear()
    tint['inputs'][0]['default'] = 3.
    changed = compile_project(data)
    assert sorted(fragments) == ['Tint', 'events']
    assert changed['events']['start'][0]['args'][1]['args'][0]['value'] == 3.
    assert changed == compiler.compile_graph(**data)


def test_cache_keeps_results_independent_and_rechecks_variables(fragments):
    data = snapshot()
    first = compile_project(data)
    original = deepcopy(first)
    first['events']['start'].clear()
    fragments.clear()
    assert compile_project(data) == original and not fragments
    data['scene']['variables']['strength'] = dict(type='string', value='')
    with pytest.raises(compiler.GraphError, match='strength'):
        compile_project(data)


def test_cache_detects_damage_and_falls_back(tmp_path, fragments):
    data = snapshot()
    first = compile_project(data)
    with sqlite3.connect(tmp_path/'fragments.db') as db:
        db.execute("UPDATE fragments SET data = zeroblob(60)")
    db.close()
    fragments.clear()
    assert compile_project(data) == first
    assert len(fragments) == 3
    fragments.clear()
    assert compile_project(data) == first
    assert not fragments
    (tmp_path / 'fragments.db').write_bytes(b'not a database')
    assert compile_project(data) == first
    assert len(fragments) == 3


def test_cache_resolves_registry_and_rechecks_graph_cycles(fragments):
    data = snapshot()
    registry = Registry()
    with graph_cache.GraphCache() as cache:
        compiler.compile_graph(**data, registry=registry, cache=cache)
    fragments.clear()
    multiply = registry[4003]
    registry.nodes[4003] = replace(multiply, name='Renamed')
    with graph_cache.GraphCache() as cache:
        compiler.compile_graph(**data, registry=registry, cache=cache)
    assert sorted(fragments) == ['Alpha', 'Tint']
    function = data['graph']['functions'][0]
    function['graph']['links'][0]['from'] = ['gain', 'Value']
    with pytest.raises(compiler.GraphError, match='Data cycle'):
        compile_project(data)
