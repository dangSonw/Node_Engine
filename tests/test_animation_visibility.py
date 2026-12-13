"""Exercise native animation visibility, pose sharing and auxiliary passes."""
import json
import shutil
import time

from editor.core.builder import GraphBuilder
from editor.core.camera import default_camera
from editor.core.document import default_scene, save_json
from editor.core.primitives import primitive_asset
from editor.core.registry import ROOT
from editor.core.runtime_build import current
from editor.services import RuntimeClient
from editor.ui.frame_debugger import FrameDebugger
from tests.test_physics_scene import chain
from tools.animation_fixture import add_accessor, replace_values, write
from tools.create_animated_robot import create


def capture_walk(app, root, positions, *, shadows=False, split=False, mirror=False, mixed=False,
                 speeds=None, taa=False, interleaved=False, weighted_cpu=False, create_model=create):
    executable = ROOT / 'build/node_view.exe'
    assert current(executable)
    create_model(root)
    if weighted_cpu:
        build = executable.parent
        fallback = root / 'fallback'
        fallback.mkdir()
        for file in (executable, build / 'runtime-build.json', *build.glob('*.dll')):
            shutil.copy2(file, fallback)
        shutil.copytree(build / 'fonts', fallback / 'fonts')
        shutil.copytree(build / 'shaders', fallback / 'shaders',
                        ignore=shutil.ignore_patterns('WeightedSkin.comp.spv'))
        executable = fallback / executable.name
    if mixed:
        doc = json.loads((root / 'robot.gltf').read_bytes())
        binary = bytearray((root / 'animation data.bin').read_bytes())
        weights = doc['meshes'][3]['primitives'][0]['attributes']['WEIGHTS_0']
        # Both implementations must normalize a non-unit sum.
        replace_values(doc, binary, weights, [1, 1, 0, 0] * doc['accessors'][weights]['count'])
        write(root, doc, binary, mode='glb', name='weighted')
    scene = default_scene()
    actor = scene['entities'].pop()
    graph = GraphBuilder()
    graph.add('start', 'On Game Start')
    source = 'start'
    for index, x in enumerate(positions):
        name = f'actor{index}'
        model = 'weighted.glb' if mixed and index == 1 else 'robot.glb'
        if interleaved and index % 2:
            model = 'robot.gltf'
        scene['entities'].append(dict(actor, id=name, mesh=model, position=[x, 0, 4 if mirror else 0]))
        clip = 'Wave' if split and index == 1 else 'Walk'
        speed = speeds[index] if speeds else 1
        source = chain(graph, source, (f'play{index}', 'Play Animation', {'Entity': name, 'Clip': clip, 'Speed': speed}))
    scene['entities'].append(dict(actor, id='camera', position=[0, .8, 5], camera=default_camera()))
    scene['active_camera'] = 'camera'
    if taa:
        scene['features'] = {'3d': {'post_process': {'enabled': True, 'taa': True}}}
    if shadows:
        light = dict(kind='directional', direction=[1, 1, 0], intensity=1, casts_shadow=True)
        scene['features'] = {'3d': {'lights': [light]}}
    if mirror:
        plane = primitive_asset(root, 'Plane')
        scene['entities'].append(dict(actor, id='mirror', mesh=plane, rotation=[90, 0, 0], scale=[10, 1, 10]))
        scene['features'] = {'3d': {'reflections': {'entity': 'mirror', 'planar': True}}}
    ir = root / 'walk.ir.json'
    save_json(ir, graph.compile(scene))
    client = RuntimeClient()
    events, errors = [], []
    client.message.connect(events.append)
    client.log.connect(errors.append)

    def wait(check):
        deadline = time.monotonic() + 12
        while not check():
            app.processEvents()
            assert time.monotonic() < deadline, (events[-3:], errors)
            time.sleep(.005)

    try:
        client.start(executable, ir, root)
        wait(lambda: client.ready)
        client.send('play')
        wait(lambda: any(e.get('event') == 'metrics' and e['frame'] > 2 for e in events))
        client.send('capture_passes', directory=str(root))
        wait(lambda: any(e.get('event') == 'frame_passes' for e in events))
        return next(e for e in events if e.get('event') == 'frame_passes')
    finally:
        client.shutdown()
        wait(lambda: not client.active)


def test_offscreen_crowd_skips_skinning_and_draws(app, tmp_path):
    result = capture_walk(app, tmp_path, range(150, 200))
    assert result['frustum_culled'] == 50
    assert result['draws'] == result['triangles'] == result['animation_upload_bytes'] == 0
    assert result['animation_uploaded_poses'] == result['animation_upload_batches'] == 0


def test_shadow_pass_can_still_use_offscreen_actor(app, tmp_path):
    result = capture_walk(app, tmp_path, [8], shadows=True)
    assert result['draws'] == 0
    assert result['shadow_triangles'] > 0
    assert result['animation_upload_bytes'] > 0


def test_mirror_pass_can_still_use_offscreen_actor(app, tmp_path):
    result = capture_walk(app, tmp_path, [3], mirror=True)
    assert result['frustum_culled'] == 1
    assert result['mirror_triangles'] > 0
    assert result['animation_upload_bytes'] > 0


def test_only_matching_poses_share_uploads(app, tmp_path):
    same = capture_walk(app, tmp_path / 'same', [-1, 1])
    split = capture_walk(app, tmp_path / 'split', [-1, 1], split=True)
    assert same['triangles'] == split['triangles'] > 0
    assert split['animation_upload_bytes'] == 16 + 2 * 6 * 48
    assert split['animation_dispatches'] == same['animation_dispatches'] == 1
    assert same['animation_uploaded_poses'] == 1
    assert split['animation_uploaded_poses'] == 2
    assert split['animation_upload_batches'] == same['animation_upload_batches'] == 1
    assert split['animation_compute_poses'] == 2
    assert same['animation_upload_bytes'] == 16 + 6 * 48


def test_distinct_poses_batch_across_vertex_slices(app, tmp_path):
    # Fourteen six-joint poses fit in one packed 4 KiB uniform block.
    positions = [(i - 6.5) * .4 for i in range(14)]
    speeds = [.75 + .01 * i for i in range(14)]
    for taa in (False, True):
        result = capture_walk(app, tmp_path / str(taa), positions, speeds=speeds, taa=taa)
        assert (result['taa_frames'] > 0) == taa
        assert result['animation_compute_poses'] == 14
        assert result['animation_dispatches'] == 1
        assert result['animation_upload_bytes'] == 16 + 14 * 6 * 48
        assert result['triangles'] == 14 * 108
        assert 0 < result['draws'] < 14 * 9

    overflow = capture_walk(app, tmp_path / 'overflow', positions + [0], speeds=speeds + [1])
    assert overflow['animation_compute_poses'] == 15
    assert overflow['animation_dispatches'] == 2
    assert overflow['animation_upload_bytes'] == 2 * 16 + 15 * 6 * 48


def test_storage_palette_batches_large_mixed_rigs_for_shadow_and_camera(app, tmp_path):
    def large_robot(root):
        create(root)
        doc = json.loads((root / 'robot.gltf').read_bytes())
        blob = bytearray((root / 'animation data.bin').read_bytes())
        weights = doc['meshes'][3]['primitives'][0]['attributes']['WEIGHTS_0']
        replace_values(doc, blob, weights, [.75, .25, 0, 0] * doc['accessors'][weights]['count'])
        # 80 independent node transforms and six joints cross the uniform limit.
        tri = add_accessor(doc, blob, [[0, 0, 0], [.01, 0, 0], [0, .01, 0]], 'VEC3')
        mesh = len(doc['meshes'])
        doc['meshes'].append({'primitives': [{'attributes': {'POSITION': tri}}]})
        for i in range(80):
            doc['scenes'][0]['nodes'].append(len(doc['nodes']))
            doc['nodes'].append(dict(mesh=mesh, translation=[0, i * .01, 0]))
        write(root, doc, blob, mode='glb', name='robot')

    result = capture_walk(app, tmp_path, [-1, 1], split=True, shadows=True, create_model=large_robot)
    assert result['triangles'] == 2 * (108 + 80)
    assert result['shadow_triangles'] > 0
    assert result['animation_compute_poses'] == result['animation_uploaded_poses'] == 2
    assert result['animation_dispatches'] == result['animation_upload_batches'] == 1
    assert result['animation_upload_bytes'] == 16 + 2 * 86 * 48
    assert result['animation_output_bytes'] == 2 * (108 + 80) * 3 * 52


def test_interleaved_models_allocate_only_visible_slices(app, tmp_path):
    # Alternating glTF and GLB assets share neither mesh nor compute buffer.
    positions = [-2, -1, 0, 1, 2, 3, 150, 151, 152, 153]
    speeds = [.75 + .01 * i for i in range(10)]
    result = capture_walk(app, tmp_path, positions, speeds=speeds, interleaved=True)
    assert result['frustum_culled'] == 4
    assert result['animation_compute_poses'] == 6
    assert result['animation_dispatches'] == 2
    assert result['animation_output_bytes'] == 6 * 108 * 3 * 52
    assert result['animation_upload_bytes'] == 2 * 16 + 6 * 6 * 48


def test_rigid_and_weighted_compute_use_separate_dispatches(app, tmp_path):
    result = capture_walk(app, tmp_path, [-1, 1], mixed=True, shadows=True)
    assert result['triangles'] == 2 * 108
    assert result['shadow_triangles'] > 0
    assert result['animation_compute_poses'] == result['animation_uploaded_poses'] == 2
    assert result['animation_dispatches'] == 2
    assert result['animation_upload_batches'] == 1
    assert result['animation_upload_bytes'] == 2 * (16 + 6 * 48)


def test_compute_and_weighted_cpu_poses_share_one_submission(app, tmp_path):
    result = capture_walk(app, tmp_path, [-1, 1], mixed=True, shadows=True, weighted_cpu=True)
    assert result['triangles'] == 2 * 108
    assert result['shadow_triangles'] > 0
    assert result['animation_compute_poses'] == 1
    assert result['animation_uploaded_poses'] == 2
    assert result['animation_upload_batches'] == 1
    assert result['animation_upload_bytes'] == 16 + 6 * 48 + 108 * 3 * 52
    debugger = FrameDebugger(tmp_path, result, None)
    assert '2 updated poses · 1 on GPU' in debugger.info.text()
    assert '17,152 B uploaded' in debugger.info.text()
    debugger.close()
