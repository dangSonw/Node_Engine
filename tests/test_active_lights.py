import subprocess

import numpy as np
import pytest

from editor.core.app_starters import create_starter_project
from editor.core.codegen import export
from editor.core.compiler import compile_graph
from editor.core.document import load_project
from editor.core.registry import ROOT
from tests.test_environment import pixels


VIEWER = ROOT / 'build/node_view.exe'
pytestmark = pytest.mark.skipif(not VIEWER.is_file(), reason='Windows GPU preview required')


@pytest.fixture
def render(tmp_path):
    path = create_starter_project(tmp_path / 'Lights', 'Lights', 'sandbox')
    _, graph, scene = load_project(path)

    def frame(name, lights, **settings):
        scene['features']['3d'].update(lights=lights, **settings)
        folder = tmp_path / name
        export(compile_graph(graph, scene), folder)
        image = folder / 'frame.bmp'
        result = subprocess.run(
            [VIEWER, '--project-root', path.parent, '--ir', folder / 'game.ir.json',
             '--frames', '2', '--capture', image],
            cwd=folder, capture_output=True, timeout=40,
        )
        assert result.returncode == 0, result.stderr
        return pixels(image)

    return frame


def test_scene_light_limit_changes_visible_contribution(render):
    dim = [dict(kind='directional', intensity=.1)] * 4
    bright = dict(kind='directional', intensity=8)
    default = render('default', dim)
    np.testing.assert_array_equal(default, render('capped', dim + [bright]))
    raised = render('raised', dim + [bright], light_budget=5)
    assert np.count_nonzero((raised - default).max(axis=2) > 10) > 1000
    full = render('full', dim + [bright] + [dict(kind='point', intensity=0)] * 27, light_budget=32)
    np.testing.assert_array_equal(raised, full)


def test_inactive_lights_do_not_consume_slots(render):
    disabled = [dict(kind='point', intensity=0), dict(kind='point', color=[0, 0, 0])] * 4
    bright = dict(kind='directional', intensity=4)
    lit = render('lit', [bright])
    np.testing.assert_array_equal(render('filtered', [*disabled, bright]), lit)
    dark = render('disabled', disabled)
    assert np.count_nonzero((lit - dark).max(axis=2) > 20) > 1000


def test_atmosphere_sun_last_preserves_spot_and_cascaded_shadows(render):
    sun = dict(kind='directional', casts_shadow=True)
    spot = dict(kind='spot', position=[0, 3, 0], direction=[0, -1, 0], intensity=35, angle=25)
    points = [dict(kind='point', position=[x, 2, 1], intensity=2) for x in (-2, -1, 0)]
    settings = dict(atmosphere={'preset': 'Day'}, shadows={'distance': 12})
    reference = render('four', [sun, spot, *points[:2]], **settings)
    crowded = render('five', [spot, *points, sun], **settings)
    np.testing.assert_array_equal(crowded, reference)

    upward = render('up', [dict(spot, direction=[0, 1, 0]), *points, sun], **settings)
    flat = render('flat', [spot, *points, dict(sun, casts_shadow=False)], **settings)
    assert np.count_nonzero((crowded - upward).max(axis=2) > 10) > 1000
    assert np.count_nonzero((flat - crowded).max(axis=2) > 10) > 100
