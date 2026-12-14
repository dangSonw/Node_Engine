import subprocess

import numpy as np
import pytest

from editor.core.app_starters import create_starter_project
from editor.core.builder import GraphBuilder
from editor.core.codegen import export
from editor.core.compiler import compile_graph
from editor.core.document import load_project, save_json
from editor.core.registry import ROOT
from editor.core.surface_graph import LIMIT, default_graph
from tests.test_environment import pixels


VIEWER = ROOT / 'build/node_view.exe'
pytestmark = pytest.mark.skipif(not VIEWER.is_file(), reason='Windows GPU preview required')


@pytest.fixture
def weather_scene(tmp_path):
    project = create_starter_project(tmp_path / 'Weather', 'Weather', 'sandbox')
    _, graph, scene = load_project(project)
    scene['variables']['rainAmount'] = 0.
    scene['features']['3d']['atmosphere'] = {'preset': 'Day'}
    return project, graph, scene


@pytest.fixture
def render(tmp_path, weather_scene):
    project, graph, scene = weather_scene
    three = scene['features']['3d']

    def frame(name, weather=None, ticks=5, *, sky=True, roof=False, clear=False):
        if not sky:
            three.pop('atmosphere', None)
        if roof:
            scene['entities'].append(dict(
                id='roof', name='Roof', mesh=scene['entities'][0]['mesh'],
                position=[0, 7, 0], scale=[44, .25, 44], rotation=[0, 0, 0]))
        if weather is None:
            three.pop('weather', None)
        else:
            three['weather'] = weather
        folder = tmp_path / name
        export(compile_graph(graph, scene), folder)
        if roof:
            scene['entities'].pop()
        image = folder / 'frame.bmp'
        replay = []
        if clear:
            keys = folder / 'stop.json'
            save_json(keys, dict(version=1, events=[dict(frame=1, button='C', down=True)]))
            replay = ['--input-replay', keys]
        result = subprocess.run(
            [VIEWER, '--project-root', project.parent, '--ir', folder / 'game.ir.json',
             '--frames', str(ticks), '--capture', image, *replay],
            cwd=folder, capture_output=True, timeout=45,
        )
        assert result.returncode == 0 and b'node_error' not in result.stdout, result.stderr
        return pixels(image)

    return frame


def changed_pixels(a, b):
    return np.count_nonzero(np.abs(a - b).max(axis=2) > 5)


@pytest.mark.parametrize('kind, clear', [('snow', False), ('rain', True)])
def test_weather_zones_split_one_mesh_and_outlast_global_drying(weather_scene, render, kind, clear):
    _, graph, scene = weather_scene
    scene['entities'] = [e for e in scene['entities'] if e['id'] != 'cube']
    camera = next(e for e in scene['entities'] if e['id'] == 'camera')
    camera.update(position=[0, 4, 4], rotation=[-45, 0, 0])
    scene['variables']['rainAmount'] = 1.
    builder = GraphBuilder()
    builder.graph = graph
    builder.add('clear', 'On Key Pressed', Filter='C')
    builder.add('stop', 'Set Variable', Name='rainAmount', Value=0.)
    builder.connect('clear', 'Out', 'stop', 'In')

    # Exercise the last packed level alongside a full surface program.
    material = default_graph()
    for i in range(LIMIT - 1):
        node_id = f'identity{i}'
        material['nodes'].append(dict(id=node_id, op='ScaleUV', inputs=[material['output']]))
        material['output'] = node_id
    scene['features']['3d']['shader_graph'] = material
    weather = dict(kind=kind, intensity_variable='rainAmount', particles=0, wind_x=0, wind_z=0)
    dry = render('dry', dict(weather, surface=0), clear=clear)
    wet = render('wet', dict(weather, dry_seconds=2), clear=clear)
    left = dict(min=[-20, -20], max=[0, 20], dry_seconds=2)
    right = dict(min=[0, -20], max=[20, 20], dry_seconds=0, surface=0)
    outside = [dict(min=[i, 0], max=[i+1, 1], dry_seconds=0) for i in range(30, 37)]
    # During snow the first match on the right must override the broad snowy zone.
    # After rain the background dries immediately while the last zone stays wet.
    zones = outside + [left] if clear else outside[:6] + [right, dict(left, max=[20, 20])]
    split = render('split', dict(weather, zones=zones), clear=clear)
    mid = split.shape[1] // 2
    for side, reference in [(slice(None, mid-2), wet), (slice(mid+2, None), dry)]:
        assert changed_pixels(wet[:, side], dry[:, side]) > 1000
        assert changed_pixels(split[:, side], reference[:, side]) == 0


def test_implicit_sky_starts_at_original_lighting(render):
    rain = dict(kind='rain', particles=0)
    original = render('off', dict(rain, intensity=0), sky=False)
    first = render('first', dict(rain, intensity=.001), sky=False)
    assert changed_pixels(original, first) == 0
    assert changed_pixels(original, render('full', rain, sky=False)) > 10000


@pytest.mark.parametrize('kind', ['rain', 'snow'])
def test_overhead_cover_blocks_particles_and_surface(render, kind):
    weather = dict(kind=kind, wind_x=0, wind_z=0)
    dry = dict(weather, particles=0, surface=0)
    reference = render('covered', dry, roof=True)
    wet = render('surface', dict(weather, particles=0), roof=True)
    drops = render('drops', dict(weather, surface=0), roof=True)
    assert changed_pixels(reference, wet) == 0
    assert changed_pixels(reference, drops) == 0
    assert changed_pixels(render('outdoors', dry), render('exposed', weather)) > 1000


def test_storm_replay_and_graph_intensity(render):
    clear = render('clear')
    storm = dict(kind='storm', seed=37, particles=32768)
    np.testing.assert_array_equal(clear, render('off', dict(storm, intensity=0)))
    np.testing.assert_array_equal(clear, render('dry', dict(storm, intensity_variable='rainAmount')))
    first = render('first', storm)
    np.testing.assert_array_equal(first, render('repeat', storm))
    assert changed_pixels(first, render('clouds', dict(storm, particles=0))) > 500
    assert changed_pixels(first, render('later', storm, ticks=9)) > 500
    assert changed_pixels(first, render('other', dict(storm, seed=38))) > 500


def test_surface_and_precipitation_controls_are_independent(render):
    for kind in ('rain', 'snow', 'blizzard', 'drizzle', 'dust'):
        sky = render(kind + '-sky', dict(kind=kind, particles=0, surface=0))
        particles = render(kind, dict(kind=kind, surface=0))
        assert changed_pixels(sky, particles) > 100, kind
        if kind in ('rain', 'snow'):
            surface = render(kind + '-surface', dict(kind=kind, particles=0))
            assert changed_pixels(sky, surface) > 100, kind
    fog = render('fog', dict(kind='fog'))
    assert changed_pixels(fog, render('clear')) > 1000
    np.testing.assert_array_equal(fog, render('no-sprites', dict(kind='fog', particles=0)))
