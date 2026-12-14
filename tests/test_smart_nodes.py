"""Authoring, source inspection and native parity for compound game nodes."""
from copy import deepcopy
import json
import math

import pytest
from PySide6.QtWidgets import QMessageBox

from editor.core.builder import GraphBuilder
from editor.core.codegen import CppEmitter, generate_adapters
from editor.core.compact_nodes import compact_functions
from editor.core.document import default_scene
from editor.core.functions import new_function
from editor.core.node_code import runtime_source_excerpt
from editor.core.registry import Registry
from editor.core.ui import new_asset
from editor.ui.functions import FunctionEditorDialog
from tests.test_native import native


def label_function():
    function = new_function('Percent', [dict(name='fraction', type='float')],
                            [dict(name='label', type='string')], pure=True)
    b = GraphBuilder(functions=[function], function=function['id'])
    b.add('entry', 'Function Input')
    b.add('scale', 'Multiply', B=100.)
    b.add('round', 'Round')
    b.add('integer', 'Truncate to Integer')
    b.add('format', 'Format Integer')
    b.add('suffix', 'Concat Strings', B='%')
    b.add('return', 'Function Output')
    b.connect('entry', 'fraction', 'scale', 'A').connect('scale', 'Value', 'round', 'Value')
    b.connect('round', 'Value', 'integer', 'Value').connect('integer', 'Value', 'format', 'Value')
    b.connect('format', 'Value', 'suffix', 'A').connect('suffix', 'Value', 'return', 'label')
    function['graph'] = b.graph
    return function


def test_compact_and_save(app, monkeypatch):
    f = label_function()
    dialog = FunctionEditorDialog([f], f['id'], default_scene())
    monkeypatch.setattr(QMessageBox, 'exec', lambda prompt: QMessageBox.Cancel)
    dialog.compact_and_save()
    assert dialog.result_definitions is None
    monkeypatch.setattr(QMessageBox, 'exec', lambda prompt: QMessageBox.Save)
    dialog.compact_and_save()
    result = dialog.result_definitions
    assert {n['id']: n['type'] for n in result[0]['graph']['nodes']} == {
        'entry': 6001, 'return': 6002, 'suffix': 3060}
    assert len(f['graph']['nodes']) == 7
    assert compact_functions(result) == result
    GraphBuilder(functions=result).compile()


@pytest.mark.parametrize('reason', ['shared', 'custom', 'layout', 'imported', 'named'])
def test_preserve_owned_intermediates(reason):
    f = label_function()
    graph = f['graph']
    if reason == 'shared':
        graph['nodes'].append(dict(id='other', type=4045, values={}))
        graph['links'].append({'from': ['scale', 'Value'], 'to': ['other', 'Value']})
    elif reason == 'custom':
        graph['nodes'][1]['code'] = 'return 5.0;'
    elif reason == 'layout':
        graph['layout'] = {'marks': [{'kind': 'Group', 'nodes': ['scale']}]}
    elif reason == 'imported':
        f['source_import'] = {'file': 'percent.py'}
    else:
        graph['nodes'][1]['label'] = 'Gameplay multiplier'
    before = deepcopy(f)
    assert compact_functions([f]) == [before]
    assert f == before


def test_compact_vector_wave_and_widget_keep_ids_and_values():
    f = new_function('Lantern')
    b = GraphBuilder(functions=[f], function=f['id'])
    b.add('entry', 'Function Input')
    b.add('vector', 'Make Vector3')
    for axis, speed, amplitude in [('X', 2., 4.), ('Y', 3., -1.)]:
        b.add('time' + axis, 'Get Variable', Name='clock')
        b.add('speed' + axis, 'Multiply', B=speed)
        b.add('phase' + axis, 'Add', B=.25)
        b.add('sin' + axis, 'Sin')
        b.add('scale' + axis, 'Multiply', B=amplitude)
        b.connect('time' + axis, 'Value', 'speed' + axis, 'A')
        b.connect('speed' + axis, 'Value', 'phase' + axis, 'A')
        b.connect('phase' + axis, 'Value', 'sin' + axis, 'Radians')
        b.connect('sin' + axis, 'Value', 'scale' + axis, 'A')
        b.connect('scale' + axis, 'Value', 'vector', axis)
    b.add('base', 'Get Vector3 Variable', Name='anchor')
    b.add('offset', 'Vector Add')
    b.connect('base', 'Value', 'offset', 'A').connect('vector', 'Value', 'offset', 'B')
    b.add('move', 'Set Position')
    b.connect('entry', 'Out', 'move', 'In').connect('offset', 'Value', 'move', 'Value')
    b.add('flag', 'Get Boolean Variable', Name='active')
    b.add('select', 'Select String', **{'True': 'block', 'False': 'none'})
    b.add('show', 'Set Widget Style', Property='display')
    b.connect('flag', 'Value', 'select', 'Condition').connect('select', 'Value', 'show', 'Value')
    b.connect('move', 'Out', 'show', 'In')
    f['graph'] = b.graph
    compact = compact_functions([f])
    graph = compact[0]['graph']
    nodes = {n['id']: n for n in graph['nodes']}
    assert nodes['offset']['type'] == 4141
    assert nodes['offset']['values'] == dict(Amplitude=[4., -1., 0.], Speed=[2., 3., 0.], Phase=[.25, .25, 0.])
    assert nodes['show']['type'] == 18017
    assert nodes['show']['values']['False'] == 'none'
    assert {'from': ['flag', 'Value'], 'to': ['show', 'Condition']} in graph['links']
    assert 'timeY' not in nodes and 'timeX' in nodes
    GraphBuilder(functions=compact).compile()


def test_compacting_widget_preserves_both_execution_paths():
    f = new_function('Merged')
    b = GraphBuilder(functions=[f], function=f['id'])
    b.add('entry', 'Function Input')
    b.add('branch', 'Branch')
    b.add('flag', 'Get Boolean Variable', Name='active')
    b.add('choice', 'Select String', **{'True': 'On', 'False': 'Off'})
    b.add('caption', 'Set Widget Text')
    b.connect('entry', 'Out', 'branch', 'In')
    for port in ['True', 'False']:
        b.connect('branch', port, 'caption', 'In')
    b.connect('flag', 'Value', 'choice', 'Condition').connect('choice', 'Value', 'caption', 'Text')
    f['graph'] = b.graph
    compact = compact_functions([f])
    graph = compact[0]['graph']
    assert [link['from'] for link in graph['links'] if link['to'] == ['caption', 'In']] == [
        ['branch', 'True'], ['branch', 'False']]
    GraphBuilder(functions=compact).compile()


@pytest.mark.parametrize('kind', ['2d', '3d', 'app2d', 'viewer', 'portable'])
def test_shared_node_suggestions_and_starter_compilation(app, tmp_path, kind):
    from editor.core.app_starters import create_starter_project
    from editor.core.document import load_project
    from editor.core.projects import compile_project, project_snapshot
    from editor.ui.graph import GraphAdapter

    path = create_starter_project(tmp_path / kind, 'Starter', kind)
    manifest, graph, _ = load_project(path)
    adapter = GraphAdapter()
    try:
        adapter.node_workflow = manifest['editor']['node_workflow']
        adapter.load(graph)
        ids = {spec.id for spec in adapter.suggested_specs()}
        assert {4140, 4141, 4142, 4143, 3060, 18017, 4009, 4021, 3051, 18005, 18014} <= ids
        compile_project(project_snapshot(path))
    finally:
        adapter.deleteLater()


def smart_program():
    b = GraphBuilder()
    scene = default_scene()
    markup = ('<rml><head><style>body {font-family:node-ui;}</style></head>'
              '<body><p id="score">Start</p></body></rml>')
    scene['ui_assets'] = [dict(new_asset(rml=markup), id='hud')]
    b.add('start', 'On Game Start')
    b.add('hud', 'Create Widget', Template='hud')
    b.add('state', 'Set Widget State', Condition=False, **{'True': 'Show', 'False': 'Hide'})
    b.connect('start', 'Out', 'hud', 'In').connect('hud', 'Out', 'state', 'In')
    previous = 'state'
    for key, name, values, setter in [
        ('wave', 'Sample Wave', dict(Time=math.pi/2, Amplitude=2., Offset=3.), 'Set Variable'),
        ('saw', 'Sample Wave', dict(Time=-math.pi/2, Waveform='saw'), 'Set Variable'),
        ('shift', 'Oscillate Vector3', dict(Base=[1, 2, 3], Time=math.pi/2,
             Amplitude=[0, 4, 2], Speed=[0, 1, -1]), 'Set Vector3 Variable'),
        ('damp', 'Damped Float', {'Rate': 1., 'Delta Time': math.log(2)}, 'Set Variable'),
        ('ease', 'Ease Range', dict(Curve='cubic-bezier'), 'Set Variable'),
        ('label', 'Format Number Label', dict(Value=-0.001, Scale=100., Decimals=2,
             Prefix='Gain ', Suffix='%'), 'Set String Variable'),
        ('caption', 'Get Widget Text', {}, 'Set String Variable'),
    ]:
        b.add(key, name, **values)
        target = 'set_' + key
        b.add(target, setter, Name=key)
        b.connect(previous, 'Out', target, 'In').connect(key, 'Value', target, 'Value')
        previous = target
    return b.compile(scene)


def test_smart_nodes_lower_to_cpp():
    code = CppEmitter().generate(smart_program())
    adapters = generate_adapters()
    registry = Registry()
    for key in (4140, 4141, 4142, 4143, 3060, 18017):
        call = f'rt::{registry[key].function}('
        assert call in code and call in adapters
        assert 'smart_nodes.hpp' in runtime_source_excerpt(registry[key])


def test_native_smart_nodes(native):
    preview, game = native(program=smart_program(), frames=1)
    assert preview.returncode == game.returncode == 0, preview.stderr + game.stderr
    result = json.loads(preview.stdout)
    assert result == json.loads(game.stdout)
    values = result['variables']
    assert values['wave'] == pytest.approx(5.)
    assert values['saw'] == pytest.approx(.5)
    assert values['shift']['value'] == pytest.approx([1, 6, 1])
    assert values['damp'] == pytest.approx(.5)
    assert values['ease'] == pytest.approx(.8024033876)
    assert values['label']['value'] == 'Gain -0.10%'
    assert values['caption']['value'] == 'Hide'
