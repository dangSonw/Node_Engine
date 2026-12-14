import json

import numpy as np
import pytest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QFileDialog, QWidget

from editor.core import materials, sprites
from editor.core.builder import GraphBuilder
from editor.core.compiler import compile_graph
from editor.core.scene import validate_scene
from editor.core.surface_graph import INPUT_COUNTS, LIMIT, OPERATIONS, compile_surface, default_graph
from editor.ui.surface_graph import SurfaceGraphDialog, template
from editor.ui.surface_preview import SIZE, render


def test_surface_registers_and_unreachable_nodes():
    graph = default_graph()
    assert compile_surface(graph) == {'instructions': [[[3, 0, 0, 0], [1, 1, 1, 0]]], 'output': 0}
    graph['nodes'].extend([
        dict(id='red', op='Color', value=[1, 0, 0]),
        dict(id='mask', op='LocalUV'),
        dict(id='mix', op='MaskMix', inputs=['base', 'red', 'mask']),
        dict(id='alpha', op='OneMinus', inputs=['mask']),
        dict(id='unused', op='Color'),
    ])
    graph.update(output='mix', opacity='alpha')
    program = compile_surface(graph)
    assert program['output'] == 3 and program['opacity'] == 4
    assert len(program['instructions']) == 5
    assert program['instructions'][3][0] == [16, 0, 1, 2]
    graph['nodes'][-1].update(op='OneMinus', inputs=['unused'])
    with pytest.raises(ValueError, match='cycle'):
        compile_surface(graph)
    graph['nodes'].pop()
    graph['nodes'].extend(dict(id=f'node{i}', op='Color') for i in range(LIMIT))
    with pytest.raises(ValueError, match=f'to {LIMIT} nodes'):
        compile_surface(graph)


def test_surface_asset_dependencies():
    material = materials.new_asset()
    detail = sprites.new_asset('assets/detail.png')
    graph = template('Water reflection')
    with pytest.raises(ValueError, match='detail sprite'):
        compile_surface(graph)
    graph.update(vertex_wind=True, detail_sprite=detail['id'])
    with pytest.raises(ValueError, match='material'):
        compile_surface(graph)
    graph['material'] = material['id']
    scene = dict(entities=[], variables={}, sprite_assets=[detail], material_assets=[material],
                 features={'3d': {'shader_graph': graph}})
    validate_scene(scene)
    ir = compile_graph(GraphBuilder().graph, scene)
    program = ir['scene']['features']['3d']['surface_program']
    assert program == compile_surface(graph)
    assert program['vertex_wind'] and program['detail_sprite'] == detail['id']
    assert 'surface_program' not in scene['features']['3d']
    with pytest.raises(ValueError, match='unknown material'):
        materials.remove_asset(scene, material['id'])
    with pytest.raises(ValueError, match='single-frame'):
        sprites.remove_asset(scene, detail['id'])
    detail['rows'] = 2
    with pytest.raises(ValueError, match='single-frame'):
        validate_scene(scene)


def test_surface_preview_operations():
    base = np.ones((SIZE, SIZE, 4), np.float32)
    detail = base.copy()
    detail[:, :, 1:3] = 0
    for op, count in zip(OPERATIONS, INPUT_COUNTS, strict=True):
        nodes = [dict(id='uv', op='LocalUV'),
                 dict(id='test', op=op, inputs=['uv'] * count, value=[.1, .8, 1])]
        program = compile_surface(dict(output='test', nodes=nodes, detail_sprite='cloud'))
        image = render(program, 1.5, base, detail, np.ones(4))
        assert image.width() == SIZE, op
        if op == 'SampleDetail':
            assert image.pixelColor(0, 0).name() == '#ff0000'
    fog = compile_surface(template('Drifting fog'))
    first = render(fog, 0, base, None, np.ones(4))
    assert first == render(fog, 0, base, None, np.ones(4))
    assert first != render(fog, 2, base, None, np.ones(4))


def test_surface_template_export_and_rebind(app, tmp_path, monkeypatch):
    window = QWidget()
    window.project_path = tmp_path / 'project.nen'
    material = materials.new_asset()
    detail = sprites.new_asset('assets/detail.png')
    (tmp_path / 'assets').mkdir()
    image = QImage(16, 16, QImage.Format_RGBA8888)
    image.fill(0xff00ff00)
    assert image.save(str(tmp_path / detail['texture']))
    window.scene = dict(entities=[], variables={}, sprite_assets=[detail], material_assets=[material])
    dialog = SurfaceGraphDialog(window)
    dialog.material.setCurrentIndex(1)
    dialog.wind.setChecked(True)
    dialog.templates.setCurrentText('Water reflection')
    dialog.replace_nodes()
    assert not dialog.apply_button.isEnabled()
    dialog.detail.setCurrentIndex(1)
    assert dialog.apply_button.isEnabled(), dialog.status.text()
    graph = dialog.graph()
    path = tmp_path / 'water.json'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: (str(path), ''))
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *args: (str(path), ''))
    dialog.export_graph()
    assert json.loads(path.read_text('utf-8')) == graph
    dialog.load_graph(default_graph())
    dialog.import_graph()
    assert dialog.graph() == graph
    window.scene = dialog.result_scene()
    validate_scene(window.scene)
    reopened = SurfaceGraphDialog(window)
    assert reopened.graph() == graph
    reopened.load_graph(dict(graph, material='missing'))
    assert not reopened.apply_button.isEnabled()
    reopened.material.setCurrentIndex(1)
    assert reopened.apply_button.isEnabled()
    window.deleteLater()
