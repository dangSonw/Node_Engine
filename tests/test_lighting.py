import subprocess
from copy import deepcopy
import pytest
import numpy as np
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QDialogButtonBox, QWidget
from editor.core.app_starters import create_starter_project
from editor.core.builder import GraphBuilder
from editor.core.camera import default_camera
from editor.core.compiler import compile_graph
from editor.core.codegen import export
from editor.core.document import default_scene, load_project, save_json
from editor.core.primitives import primitive_asset
from editor.core.registry import ROOT
from editor.ui.lighting import LightingDialog
from editor.ui.main_window import MainWindow
from editor.ui.reflections import ReflectionDialog
from tests.test_environment import pixels


def test_light_budget_and_exclusions(app):
    window = QWidget()
    window.scene = default_scene()
    dialog = LightingDialog(window)
    for _ in range(5):
        dialog.add_light()
    assert 'Over limit (1)' in dialog.budget_status.text()
    dialog.light_budget.setValue(5)
    assert '5 active' in dialog.budget_status.text()
    dialog.intensity.setValue(0)
    assert '4 active, 1 off' in dialog.budget_status.text()
    dialog.apply()
    assert dialog.result_scene()['features']['3d']['light_budget'] == 5
    window.deleteLater()


def test_legacy_scene_and_editing_beyond_four_lights(app):
    window = QWidget()
    window.scene = default_scene()
    try:
        assert ReflectionDialog(window).result_scene() == default_scene()
        dialog = LightingDialog(window)
        dialog.apply()
        assert dialog.result_scene() == default_scene()

        dialog = LightingDialog(window)
        for intensity in range(1, 7):
            dialog.add_light()
            dialog.intensity.setValue(intensity)
        dialog.index.setCurrentIndex(4)
        assert dialog.intensity.value() == 5
        dialog.remove_light()
        assert dialog.index.count() == 5
        assert dialog.intensity.value() == 6
        dialog.intensity.setValue(7)
        dialog.apply()
        lights = dialog.result_scene()['features']['3d']['lights']
        assert [light['intensity'] for light in lights] == [1, 2, 3, 4, 7]
        assert window.scene == default_scene()
    finally:
        window.close()


@pytest.mark.parametrize('setting', ['lights', 'shadows', 'reflections'])
def test_render_settings_round_trip(app, tmp_path, monkeypatch, setting):
    path = create_starter_project(tmp_path/'Render', 'Render', 'sandbox')
    _, _, original = load_project(path)
    three = original['features']['3d']
    three['lights'].append(dict(kind='spot', range=42, intensity=1.1234567, angle=23.123456,
                                color=[36, .23456789, .8], direction=[.123456, -2, 0],
                                position=[10001, .1234567, -3], custom={'id': 7}))
    three['shadows'] = dict(resolution=1024, soft_filter=True, refresh_hz=24,
                            bias=.000654321, distance=39.123456)
    three['reflections'] = dict(entity='ground', enabled=False, mirror_divisor=4,
                                refresh_hz=15, water_fresnel=True, strength=.835678,
                                temporal=.2123456, thickness=.0912345)
    save_json(path.parent/'scenes/main.json', original)
    expected = deepcopy(original)
    settings = expected['features']['3d']
    if setting == 'lights':
        settings['lights'][1]['color'][2] = .5
    elif setting == 'shadows':
        settings['shadows']['distance'] = 60
    else:
        settings['reflections']['ssr'] = False
    window = MainWindow(path, QSettings(str(tmp_path/'render.ini'), QSettings.IniFormat))
    dialog_type = ReflectionDialog if setting == 'reflections' else LightingDialog
    edit = window.edit_reflections if setting == 'reflections' else window.edit_lighting

    def accept(dialog):
        if setting == 'lights':
            dialog.index.setCurrentIndex(1)
            dialog.fields['color'][2].setValue(.5)
            dialog.index.setCurrentIndex(0)
        elif setting == 'shadows':
            dialog.distance.setValue(60)
        else:
            dialog.ssr.setChecked(False)
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
        return dialog.result()

    monkeypatch.setattr(dialog_type, 'exec', accept)
    try:
        dialog = dialog_type(window)
        if dialog_type is LightingDialog:
            dialog.index.setCurrentIndex(1)
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
        assert dialog.result_scene() == original
        assert window.scene == original
        edit()
        assert window.scene == expected
        window.actions['Undo'].trigger()
        assert window.scene == original
        window.actions['Redo'].trigger()
        assert window.scene == expected
        assert window.save_project(), window.console.toPlainText()
    finally:
        window.dirty = False
        window.close()
    assert load_project(path)[2] == expected


@pytest.mark.skipif(not (ROOT/'build/node_view.exe').is_file(), reason='Windows GPU preview required')
def test_directional_shadow_and_spot_cone(app, tmp_path):
    path=create_starter_project(tmp_path/'Shadows','Shadows','sandbox')
    window=MainWindow(path,QSettings(str(tmp_path/'settings.ini'),QSettings.IniFormat))
    try:
        dialog=LightingDialog(window)
        if not dialog.lights: dialog.add_light()
        dialog.kind.setCurrentText('directional')
        dialog.casts.setChecked(True)
        dialog.intensity.setValue(4)
        dialog.distance.setValue(12)
        dialog.apply()
        window.push_scene('Lighting',dialog.result_scene())
        assert window.save_project()
    finally:
        window.dirty=False
        window.close()
    _,graph,scene=load_project(path)
    three=scene['features']['3d']
    light=three['lights'][0]
    def frame(name):
        folder=tmp_path/name
        export(compile_graph(graph,scene),folder)
        path_image=folder/'frame.bmp'
        result=subprocess.run([ROOT/'build/node_view.exe','--project-root',path.parent,'--ir',folder/'game.ir.json',
                '--frames','2','--capture',path_image],capture_output=True,timeout=40)
        assert result.returncode==0,result.stderr
        return pixels(path_image)
    shadow=frame('shadow')
    three['shadows']['debug']=2
    mask=frame('visibility')
    three['shadows']['debug']=1
    cascades=frame('splits')
    assert np.abs(cascades-mask).mean()>3
    three['shadows']['debug']=0
    light['casts_shadow']=False
    unshadowed=frame('flat')
    assert (unshadowed-shadow).max()>30
    assert ((unshadowed-shadow).max(axis=2)>10).sum()>100
    light.update(kind='spot',position=[0,3,0],direction=[0,-1,0],intensity=45,angle=25)
    downward=frame('down')
    light['direction']=[0,1,0]
    upward=frame('up')
    assert ((downward-upward).max(axis=2)>20).sum()>1000


@pytest.mark.skipif(not (ROOT/'build/node_view.exe').is_file(), reason='Windows GPU preview required')
def test_oblique_sun_shadows_only_the_occluded_floor(tmp_path):
    scene = default_scene()
    base = scene['entities'].pop()
    camera = dict(base, id='camera', camera=default_camera(), position=[0, 1, 5])
    floor = dict(base, id='floor', mesh=primitive_asset(tmp_path, 'Plane'), scale=[48, 1, 48])
    scene['entities'].extend([camera, floor])
    scene['active_camera'] = 'camera'
    sun = dict(kind='directional', direction=[3, 1, .1], intensity=1)
    scene['features'] = {'3d': {'lights': [sun], 'shadows': {'resolution': 512, 'bias': .0006},
                                'presentation': {'fps': 60, 'vsync': True}}}
    graph = GraphBuilder()
    graph.add('start', 'On Game Start')

    def frame(name, shadows):
        sun['casts_shadow'] = shadows
        ir = tmp_path / f'{name}.ir.json'
        save_json(ir, graph.compile(scene))
        capture = tmp_path / f'{name}.bmp'
        result = subprocess.run([ROOT / 'build/node_view.exe', '--project-root', tmp_path,
                                 '--ir', ir, '--frames', '2', '--capture', capture],
                                capture_output=True, timeout=40)
        assert result.returncode == 0, result.stderr
        return pixels(capture)

    # A bare plane must stay uniformly lit under a grazing sun.
    reference = frame('unshadowed', False)
    assert np.abs(frame('bare', True) - reference).max() <= 5
    # The box is beyond the right edge of the camera but its shadow reaches the floor in view.
    scene['entities'].append(dict(base, id='box', mesh=primitive_asset(tmp_path, 'Box'),
                                  position=[6.7, 1, 0], scale=[1, 2, 1]))
    assert np.array_equal(frame('offscreen', False), reference)
    assert np.count_nonzero((reference - frame('shadow', True)).max(axis=2) > 5) > 1000
