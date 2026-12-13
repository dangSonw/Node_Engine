"""Replay the same walk against independent obstacles in both native hosts."""
import json

import pytest

from editor.core.builder import GraphBuilder
from editor.core.document import default_scene, save_json
from editor.core.exploration import AXES, BOUNDS, controller
from editor.core.physics import default_body
from tests.test_native import native


def walking_fixture():
    scene = default_scene()
    base = scene['entities'].pop()
    scene['variables'] = {'walk_' + name: value for name, value in BOUNDS.items()}
    scene['input'] = dict(version=1, actions={}, axes=AXES)

    def body(name, position, half, layer=1, **shape):
        collider = dict(default_body(), motion='static', half_extents=half, **shape)
        scene['entities'].append(dict(base, id=name, name=name, position=position,
                                      rigid_body=collider, layer=layer))

    body('ground', [0, -.5, 0], [21, .5, 20], 0)
    body('wall', [-14, .5, -1.5], [3, .5, .25])
    body('rock', [-6.2, .32, -2.2], [.5, .5, .5], shape='sphere', radius=.65)
    body('back', [0, .5, -1.5], [3, .5, .25])
    body('side', [1.5, .5, 0], [.25, .5, 3])
    body('bank', [8, -.25, 0], [3, .5, 1], 0)
    walk = controller()
    graph = GraphBuilder(functions=[walk])
    last = graph.add('tick', 'On Update')
    for name, x in [('flat', -15), ('round', -8), ('corner', 0), ('shore', 7), ('limit', 18)]:
        height = .25 if name == 'shore' else 0
        scene['entities'].append(dict(base, id=name, name=name, position=[x, height + 1.58, 0]))
        move = graph.add('walk_' + name, walk['name'], Camera=name, MinGround=height - .1)
        graph.connect(last, 'Out', move, 'In')
        last = move
    return graph.graph, scene


@pytest.mark.parametrize('diagonal', [False, True])
def test_swept_walk_and_slide(native, tmp_path, diagonal):
    graph, scene = walking_fixture()
    replay = tmp_path / 'walk.json'
    events = [dict(frame=0, button='W', down=True)]
    if diagonal:
        events.append(dict(frame=0, button='D', down=True))
    events.extend([dict(frame=30, release_all=True), dict(frame=33, button='W', down=True)])
    if diagonal:
        events.append(dict(frame=33, button='D', down=True))
    save_json(replay, dict(version=1, events=events))
    preview, game = native(graph, scene=scene, frames=93, extra=['--input-replay', str(replay)])
    assert preview.returncode == game.returncode == 0, preview.stderr + game.stderr
    state = json.loads(preview.stdout)
    assert state == json.loads(game.stdout)
    positions = {key: value['position'] for key, value in state['entities'].items()}
    x, _, z = positions['flat']
    assert -1.001 <= z < -.93
    assert x == pytest.approx(-15 + (3.5 * 1.5 / 2**.5 if diagonal else 0), abs=.001)
    x, _, z = positions['corner']
    assert 0 <= x <= 1.001 and -1.001 <= z < -.93
    if diagonal:
        assert x > .93
    x, _, z = positions['round']
    assert (x + 6.2)**2 + (z + 2.2)**2 >= .899**2
    if diagonal:
        assert z < -2.2
    assert positions['limit'][0] == pytest.approx(19 if diagonal else 18)
    assert positions['shore'][1] == pytest.approx(1.83, abs=.001)
    assert -1.001 <= positions['shore'][2] < -.93
