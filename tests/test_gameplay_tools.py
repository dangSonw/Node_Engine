"""Exercise high-level gameplay nodes through both native graph entry points."""
import pytest

from editor.core.builder import GraphBuilder
from editor.core.document import default_scene
from editor.core.physics import default_body
from editor.core.prefabs import capture_prefab
from tests.test_camera import camera_scene
from tests.test_native import native
from tests.test_physics_scene import chain, run


def add_entity(scene, name, position, **properties):
    scene['entities'].append(dict(id=name, name=name, position=position,
                                  rotation=[0, 0, 0], scale=[1, 1, 1], **properties))


def test_camera_rigs_sweep_wall_and_respect_heading(native):
    scene = camera_scene()
    scene['entities'][0]['rotation'] = [0, 90, 0]
    add_entity(scene, 'wall', [0, 0, 2], rigid_body=dict(default_body(), motion='static'))
    graph = GraphBuilder()
    graph.add('start', 'On Game Start')
    last = 'start'
    for key, rig in [('first', 'First Person Rig'), ('third', 'Third Person Rig'), ('orbit', 'Orbit Camera Rig')]:
        chain(graph, last, (key, rig, {'World Offset': [0, 0, 0], 'Damping': 0}),
              (key + '_store', 'Set Vector3 Variable', {'Name': key}))
        graph.add(key + '_read', 'Get World Position', Entity='camera')
        graph.connect(key + '_read', 'Value', key + '_store', 'Value')
        last = key + '_store'
    result = run(native, graph, scene)['variables']
    assert result['first']['value'] == pytest.approx([0, 0, 0])
    assert result['third']['value'] == pytest.approx([4, 0, 0], abs=1e-5)
    assert result['orbit']['value'] == pytest.approx([0, 0, 1.349], abs=.01)


def test_sensor_pickup_door_and_cooldown(native):
    scene = default_scene()
    add_entity(scene, 'pickup', [1, 0, 0], tags=['interactable'],
               rigid_body=dict(default_body(), motion='static', sensor=True))
    add_entity(scene, 'door', [3, 0, 0])
    graph = GraphBuilder()
    graph.add('start', 'On Game Start')
    graph.add('sensor', 'Sensor Occupants', Sensor='player', Tag='interactable')
    graph.add('near', 'Nearest Interactable')
    last = chain(graph, 'start', ('s', 'Set Entity Array Variable', {'Name': 'occupants'}),
                 ('n', 'Set Entity Variable', {'Name': 'nearest'}))
    graph.connect('sensor', 'Value', 's', 'Value').connect('near', 'Value', 'n', 'Value')
    for key, action in [('picked', 'Collect Pickup'), ('twice', 'Collect Pickup'),
                        ('ready', 'Try Cooldown'), ('busy', 'Try Cooldown')]:
        last = chain(graph, last, (key, action, {}), (key + '_save', 'Set Boolean Variable', {'Name': key}))
        graph.connect(key, 'Value', last, 'Value')
    chain(graph, last, ('open', 'Set Door Open', {}))
    result = run(native, graph, scene)
    values = result['variables']
    assert values['nearest']['value'] == 'pickup' and values['occupants']['value'] == ['pickup']
    assert [values[key]['value'] for key in ('picked', 'twice', 'ready', 'busy')] == [True, False, True, False]
    assert result['entities']['door']['rotation'] == [0, 90, 0]


def test_pool_capacity_reuse_and_checkpoint(native):
    scene = default_scene()
    scene['prefab_assets'] = [capture_prefab(scene, 'player', 'Object', asset_id='object')]
    add_entity(scene, 'checkpoint', [3, 2, -1])
    graph = GraphBuilder()
    graph.add('start', 'On Game Start')
    last = chain(graph, 'start', ('mark', 'Mark Checkpoint', {}), ('restore', 'Return to Checkpoint', {}))
    for key in ('first', 'full', 'reuse'):
        if key == 'reuse':
            last = chain(graph, last, ('release', 'Release Pooled Prefab', {}))
            graph.connect('first', 'Value', last, 'Entity')
        last = chain(graph, last, (key, 'Acquire Pooled Prefab', {'Capacity': 1, 'World Position': [2, 4, 6]}),
                     (key + '_store', 'Set Entity Variable', {'Name': key}))
        graph.connect(key, 'Value', last, 'Value')
    result = run(native, graph, scene)
    values = result['variables']
    root = values['first']['value']
    assert root and values['full']['value'] == '' and values['reuse']['value'] == root
    assert result['entities'][root]['position'] == [2, 4, 6]
    assert result['entities']['player']['position'] == [3, 2, -1]


def test_timeline_cancel_tween_and_kinematic_spline(native):
    scene = default_scene()
    add_entity(scene, 'cart', [0, 0, 0], rigid_body=dict(default_body(), motion='kinematic'))
    add_entity(scene, 'follower', [0, 0, 0])
    graph = GraphBuilder()
    graph.add('start', 'On Game Start')
    graph.add('tick', 'On Late Update')
    graph.add('fixed', 'On Fixed Update')
    graph.add('progress', 'Motion Progress')
    points = [[0, 0, 0], [2, 1, 0], [4, 0, 0]]
    chain(graph, 'fixed', ('cart', 'Drive Moving Platform', {'Entity': 'cart', 'Points': points, 'Progress': 1}))
    chain(graph, 'start', ('play', 'Play Motion Timeline', {'Duration': 1}),
          ('follow', 'Follow Motion Spline', {'Entity': 'follower', 'Points': points, 'Progress': .5}))
    chain(graph, 'tick', ('cancel', 'Cancel Motion Timeline', {}),
          ('save', 'Set Variable', {'Name': 'frozen'}),
          ('tween', 'Tween Transform', {'End Position': [1, 0, 0]}))
    graph.connect('progress', 'Value', 'save', 'Value').connect('progress', 'Value', 'tween', 'Progress')
    result = run(native, graph, scene, frames=12)
    t = result['variables']['frozen']
    assert 0 < t < .05
    assert result['entities']['player']['position'][0] == pytest.approx(t*t*(3-2*t))
    assert result['entities']['follower']['position'] == [2, 1, 0]
    assert result['entities']['cart']['position'] == pytest.approx([4, 0, 0], abs=.001)
