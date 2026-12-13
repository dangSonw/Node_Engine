import json
import math
import shutil
import time

import numpy as np
import pytest

from editor.core.app_starters import create_starter_project
from editor.core.codegen import export
from editor.core.compiler import compile_graph
from editor.core.document import load_project
from editor.core.feature_pipeline import validate_feature_document
from editor.core.registry import ROOT
from editor.services import RuntimeClient
from tests.test_environment import pixels


def test_temporal_and_lod_settings_validation():
    for invalid in ({"post_process": {"taa": 1}}, {"lod": {"models": {}, "hysteresis": .5}}):
        with pytest.raises(ValueError):
            validate_feature_document({"features": {"3d": invalid}})


@pytest.mark.skipif(not (ROOT / 'build/node_view.exe').exists(), reason='Requires Windows GPU preview')
@pytest.mark.parametrize('missing_motion', [False, True])
def test_lod_crossings_and_temporal_history(app, tmp_path, monkeypatch, missing_motion):
    monkeypatch.setenv('SDL_WINDOW_ACTIVATE_WHEN_SHOWN', '0')
    executable = ROOT / 'build/node_view.exe'
    if missing_motion:
        # An older shader directory can lack just the optional TAA variant.
        private = tmp_path / 'partial'
        private.mkdir()
        for file in (executable, *executable.parent.glob('*.dll')):
            shutil.copy2(file, private)
        shutil.copytree(executable.parent / 'fonts', private / 'fonts')
        shutil.copytree(executable.parent / 'shaders', private / 'shaders',
                        ignore=shutil.ignore_patterns('BasicMotion.frag.spv'))
        executable = private / executable.name
    path = create_starter_project(tmp_path / 'Detail', 'Detail', 'sandbox')
    _, graph, scene = load_project(path)
    cube, ground, camera = (next(e for e in scene['entities'] if e['id'] == key)
                            for key in ('cube', 'ground', 'camera'))
    camera.update(position=[0, .5, 4], rotation=[0, 0, 0])
    cube['tags'] = ['wind']
    scene.setdefault('features', {})['3d'] = {
        'lod': {'models': {cube['mesh']: ground['mesh']}, 'radius': 5, 'hysteresis': .1},
        'wind': {'strength': .05},
        'post_process': {'enabled': True, 'taa': True},
    }
    export(compile_graph(graph, scene), tmp_path)
    client = RuntimeClient()
    events, logs = [], []
    client.log.connect(logs.append)
    client.message.connect(events.append)

    def wait(predicate):
        deadline = time.monotonic() + 25
        while not predicate():
            app.processEvents()
            assert time.monotonic() < deadline and (client.active or predicate()), logs
            time.sleep(.01)

    def capture():
        events.clear()
        client.send('capture_passes', directory=str(tmp_path))
        wait(lambda: any(e['event'] == 'frame_passes' for e in events))
        return next(e for e in events if e['event'] == 'frame_passes')

    try:
        client.start(executable, tmp_path / 'game.ir.json', path.parent)
        wait(lambda: any(e['event'] == 'scene_loaded' for e in events))
        client.send('render_preferences', editor_fps=20)
        first = capture()
        assert first['basic_material'] == (not missing_motion)
        assert first['taa_frames'] > 0 and first['lod_swaps'] == 0
        assert capture()['taa_frames'] > first['taa_frames']
        for distance, expected in ((5.1, 0), (4.9, 0), (5.6, 1), (4.9, 1), (4.4, 0)):
            client.send('set_property', entity='camera', property='position', value=[0, .5, distance])
            sample = capture()
            assert sample['lod_swaps'] == expected
            assert sample['draws'] <= first['draws']
        client.send('set_property', entity='camera', property='position', value=[0, .5, 9])
        # A property edit can trigger its own draw before the capture request.
        cut = capture()['taa_frames']
        assert 1 <= cut <= 2
        assert capture()['taa_frames'] > cut
        assert capture()['taa_frames'] > 2
        client.send('render_scale', scale=.5)
        reduced = capture()
        assert 1 <= reduced['taa_frames'] <= 2
        assert reduced['scene_width'] == first['scene_width'] // 2
        assert np.ptp(pixels(tmp_path / 'output.bmp')) > 5
        # At five units, the front of the one-unit box is 4.5 units away.
        # Set a projected threshold for this particular viewport and DPI.
        features = scene['features']['3d']
        focal = reduced['scene_height'] / (2 * math.tan(math.radians(camera['camera']['fov'] / 2)))
        features['lod']['screen_pixels'] = {cube['mesh']: focal / 4.5}
        features['post_process']['taa'] = False
        export(compile_graph(graph, scene), tmp_path)
        client.send('load_ir', ir=json.loads((tmp_path / 'game.ir.json').read_bytes()))
        without_taa = capture()
        assert without_taa['taa_frames'] == 0
        assert without_taa['basic_material']
        for distance, expected in ((5.1, 0), (5.8, 1), (4.9, 1), (4.3, 0)):
            client.send('set_property', entity='camera', property='position', value=[0, .5, distance])
            assert capture()['lod_swaps'] == expected

        # Reuse the same device while both the material and motion targets change.
        for extra, taa in [
            ({'pbr': {'metallic': .2, 'roughness': .4}}, False),
            ({}, False),
            ({'lights': [{'kind': 'directional', 'intensity': 1}]}, True),
            ({'weather': {'kind': 'rain', 'particles': 0}}, True),
            ({}, True),
        ]:
            scene['features']['3d'] = {**features, **extra, 'post_process': {'enabled': True, 'taa': taa}}
            export(compile_graph(graph, scene), tmp_path)
            client.send('load_ir', ir=json.loads((tmp_path / 'game.ir.json').read_bytes()))
            sample = capture()
            assert sample['basic_material'] == (not extra and not (missing_motion and taa))
            assert (sample['taa_frames'] > 0) == taa
            assert np.ptp(pixels(tmp_path / 'output.bmp')) > 5
    finally:
        client.shutdown()
        wait(lambda: not client.active)
