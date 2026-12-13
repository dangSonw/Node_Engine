"""Surface authoring and controlled Jolt comparisons in both native hosts."""
from copy import deepcopy

import pytest
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication, QPushButton

from editor.core.builder import GraphBuilder
from editor.core.document import create_project, default_scene, save_json
from editor.core.materials import new_asset
from editor.core.physics import SURFACE_PRESETS, default_body, default_character
from editor.core.prefabs import capture_prefab, instantiate_scene_prefab
from editor.core.scene import entity
from editor.ui.main_window import MainWindow
from editor.ui.physics import RigidBodyDialog
from tests.test_native import native
from tests.test_physics_scene import chain, run


def test_manual_values_and_invalid_edits_are_atomic(app):
    body = dict(default_body(), friction=.123, restitution=.44, mass=7.)
    dialog = RigidBodyDialog(body)
    assert dialog.surface.currentText() == 'Manual'
    dialog.accept()
    assert dialog.result_body == body

    dialog = RigidBodyDialog(body)
    dialog.surface.setCurrentText('Wood')
    dialog.fields['friction'].setText('0.5500')
    assert dialog.surface.currentText() == 'Wood'
    assert dialog.fields['friction'].text() == '0.5500'
    dialog.fields['restitution'].setText('1.01')
    assert dialog.surface.currentText() == 'Manual'
    dialog.accept()
    assert not dialog.result() and 'restitution' in dialog.error.text()
    dialog.fields['restitution'].setText('.72')
    dialog.accept()
    assert dialog.result_body == dict(body, friction=.55, restitution=.72)
    assert body == dict(default_body(), friction=.123, restitution=.44, mass=7.)


@pytest.mark.parametrize('shape', ['compound', 'mesh', 'capsule'])
def test_surface_change_preserves_geometry_and_controller(app, shape):
    body = dict(default_body(), shape=shape, mass=3., mask=42, continuous=True)
    if shape == 'capsule':
        body.update(motion='kinematic', character=dict(default_character(), max_slope=33.))
    else:
        part = dict(shape='box', position=[1, 0, 0], rotation=[1, 0, 0, 0],
                    half_extents=[.2, .3, .4], radius=.5, half_height=.5,
                    vertices=[], triangles=[])
        if shape == 'mesh':
            body['motion'] = 'static'
            part.update(shape='mesh', vertices=[[0, 0, 0], [0, 0, 1], [1, 0, 0]],
                        triangles=[[0, 1, 2]])
        body['parts'] = [part]
    expected = deepcopy(body)
    dialog = RigidBodyDialog(body)
    dialog.surface.setCurrentText('Ice')
    dialog.accept()
    assert dialog.result_body == dict(expected, friction=.02, restitution=.05)
    assert body == expected


def test_inspector_surface_is_one_undoable_prefab_override(app, tmp_path):
    path = create_project(tmp_path / 'game', 'Surface test')
    scene = default_scene()
    visual = new_asset('Paint')
    scene['material_assets'] = [visual]
    body = dict(default_body(), mass=4., friction=.31, restitution=.02)
    scene['entities'][0].update(rigid_body=body, material=dict(asset=visual['id'], overrides={}))
    scene['prefab_assets'] = [capture_prefab(scene, 'player', 'Block', asset_id='block')]
    scene, root = instantiate_scene_prefab(scene, 'block')
    save_json(path.parent / 'scenes/main.json', scene)
    window = MainWindow(path, QSettings(str(tmp_path / 'layout.ini'), QSettings.IniFormat))
    try:
        window.refresh_hierarchy(root)
        before = deepcopy(window.scene)

        def choose_rubber():
            dialog = QApplication.activeModalWidget()
            if isinstance(dialog, RigidBodyDialog):
                dialog.surface.setCurrentText('Rubber')
                dialog.accept()
            if dialog and dialog.isVisible():
                dialog.reject()

        button = next(w for w in window.inspector.findChildren(QPushButton)
                      if w.accessibleName() == f'{root} rigid body settings')
        QTimer.singleShot(0, choose_rubber)
        button.click()
        expected = deepcopy(before)
        entity(expected, root)['rigid_body'].update(friction=1., restitution=.8)
        expected['prefab_instances'][0]['owned_components']['root'] = ['rigid_body']
        assert window.scene == expected
        window.actions['Undo'].trigger()
        assert window.scene == before
        window.actions['Redo'].trigger()
        assert window.scene == expected
        assert window.save_project() and window.open_project(path)
        assert window.scene == expected
        reopened = RigidBodyDialog(entity(window.scene, root)['rigid_body'])
        assert reopened.surface.currentText() == 'Rubber'
    finally:
        window.deleteLater()


def test_native_surface_slide_and_bounce(app, native):
    # Parallel lanes on a single level floor. Sliding boxes start in contact.
    scene = default_scene()
    floor = scene['entities'][0]
    floor.update(position=[0, -.5, 0], rigid_body=dict(
        default_body(), motion='static', half_extents=[15, .5, 8], friction=1.))
    graph = GraphBuilder()
    graph.add('start', 'On Game Start')
    last = 'start'
    for lane, name in enumerate(('Ice', 'Wood', 'Rubber')):
        dialog = RigidBodyDialog(dict(default_body(), mass=2., linear_damping=0.))
        dialog.surface.setCurrentText(name)
        dialog.accept()
        body = dialog.result_body
        assert body == dict(default_body(), mass=2., linear_damping=0., **SURFACE_PRESETS[name])
        z = (lane - 1) * 3
        box = 'slide_' + name
        ball = 'drop_' + name
        scene['entities'].append(dict(floor, id=box, name=box, position=[0, .2, z],
                                      rigid_body=dict(body, half_extents=[1., .2, .5])))
        scene['entities'].append(dict(floor, id=ball, name=ball, position=[-4, 2.5, z],
                                      rigid_body=dict(body, shape='sphere')))
        last = chain(graph, last, ('launch_' + name, 'Set Velocity',
                                   {'Entity': box, 'Value': [6., 0., 0.]}))

    result = run(native, graph, scene, frames=60, extra=['--dt', str(1 / 60)])
    bodies = result['physics']['bodies']
    assert result['physics']['ticks'] == 60
    assert bodies['slide_Ice']['position'][0] > 5.
    assert 2.1 < bodies['slide_Wood']['position'][0] < 3.
    assert bodies['slide_Rubber']['position'][0] < 2.
    assert bodies['drop_Ice']['position'][1] == pytest.approx(.5, abs=.03)
    assert bodies['drop_Wood']['position'][1] == pytest.approx(.5, abs=.05)
    assert bodies['drop_Rubber']['position'][1] > 1.4


def test_weather_contact_friction_respects_shelter_and_graph(native):
    scene = default_scene()
    ground = scene['entities'][0]
    floor = dict(default_body(), motion='static', half_extents=[15, .5, 8], friction=1.)
    ground.update(position=[0, -.5, 0], rigid_body=floor)
    scene['entities'].append(dict(ground, id='roof', position=[0, 5, -3],
                                  rigid_body=dict(floor, half_extents=[15, .25, 2])))
    graph = GraphBuilder()
    graph.add('start', 'On Game Start')
    last = 'start'
    for name, z in [('covered', -3), ('outside', 3)]:
        body = dict(default_body(), linear_damping=0., half_extents=[1., .2, .5], **SURFACE_PRESETS['Wood'])
        scene['entities'].append(dict(ground, id=name, position=[0, .2, z], rigid_body=body))
        last = chain(graph, last, ('launch_' + name, 'Set Velocity', {'Entity': name, 'Value': [6., 0., 0.]}))
    weather = dict(kind='storm', wind_x=0, wind_z=0, particles=0, intensity_variable='rain')
    scene['features'] = {'3d': {'weather': weather}}
    scene['variables'] = {'rain': 1.}

    def slide():
        state = run(native, graph, scene, frames=60, extra=['--dt', str(1 / 60)])
        bodies = state['physics']['bodies']
        return [bodies[key]['position'][0] for key in ('covered', 'outside')]

    baseline = slide()
    assert baseline[0] == pytest.approx(baseline[1], abs=.02)
    weather['friction_multiplier'] = .25
    inside, outside = slide()
    assert inside == pytest.approx(baseline[0], abs=.02)
    assert outside > inside + 1.
    scene['variables']['rain'] = 0.
    assert slide() == pytest.approx(baseline)


def test_weather_zones_update_friction_during_a_slide(native):
    scene = default_scene()
    ground = scene['entities'][0]
    floor = dict(default_body(), motion='static', half_extents=[15, .5, 8], friction=1.)
    ground.update(position=[0, -.5, 0], rigid_body=floor)
    graph = GraphBuilder()
    graph.add('start', 'On Game Start')
    last = 'start'
    for name, z in [('dry', -6), ('partial', -3), ('crossing', 0), ('wet', 3), ('covered', 6)]:
        body = dict(default_body(), linear_damping=0., half_extents=[1., .2, .5], **SURFACE_PRESETS['Wood'])
        scene['entities'].append(dict(ground, id=name, position=[0, .2, z], rigid_body=body))
        last = chain(graph, last, ('launch_' + name, 'Set Velocity', {'Entity': name, 'Value': [6., 0., 0.]}))
    scene['entities'].append(dict(ground, id='roof', position=[0, 5, 6],
                                  rigid_body=dict(floor, half_extents=[15, .25, 1.5])))
    # The crossing lane starts dry and reaches the wet strip without a new contact.
    weather = dict(kind='storm', wind_x=0, wind_z=0, particles=0, friction_multiplier=.25, surface=.5, zones=[
        dict(min=[-15, -7], max=[15, -5], dry_seconds=0, surface=0),
        dict(min=[-15, -4], max=[15, -2], dry_seconds=0, surface=.5),
        dict(min=[-15, -1], max=[1.2, 1], dry_seconds=0, surface=0),
        dict(min=[-15, 5], max=[15, 7], dry_seconds=0),
    ])
    scene['features'] = {'3d': {'weather': weather}}
    result = run(native, graph, scene, frames=60, extra=['--dt', str(1 / 60)])
    x = {name: body['position'][0] for name, body in result['physics']['bodies'].items()}
    assert x['dry'] == pytest.approx(x['covered'], abs=.02)
    assert x['dry'] < x['partial'] < x['wet']
    assert x['dry'] < x['crossing'] < x['wet']
