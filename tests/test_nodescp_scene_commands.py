"""Exercise native scene recipes through the same transactional calls used by AI clients."""
import json
from math import atan2, degrees, tan, radians
import subprocess

import numpy as np
import pytest
from PySide6.QtCore import QSettings
from PySide6.QtGui import QImage

from editor.core.compiler import compile_graph
from editor.core.document import create_project, load_project, save_json
from editor.core.registry import ROOT
from editor.core.scene import entity
from editor.ui.main_window import MainWindow
from editor.ui.materials import MaterialParametersDialog
from tests.test_environment import pixels


@pytest.fixture
def editor(app, tmp_path):
    window = MainWindow(create_project(tmp_path / 'Editor', 'Editor'),
                        QSettings(str(tmp_path / 'prefs.ini'), QSettings.IniFormat))
    try:
        window.plugins.enable('nodescp')
        yield window, window.plugins.plugins['nodescp'].instance
    finally:
        window.dirty = False
        window.close()


SCENE = """
camera.put("eye", [5, 3, 8], [0, 1, 0], fov=48)
material.put("water", "#267993", metallic=.2, roughness=.22)
material.put("lamp", "#ffd759", emission=[4, 1, .1])
light.sun("sun", "#ffdca1", 2, casts_shadow=true)
light.point("fire", "#e89645", 3, position=[0, 2, 0])
shadows.set(resolution=512, soft_filter=true)
post.set(exposure=.7, bloom=.4, fxaa=true)
water.put("bay", 30, material="water", reflection=.5)
surface.set("water", "water", params={"drift":[.03,.01,0]})
geometry.set("sail", [[0,0,0],[1,0,0],[0,2,0]], [0,1,2], colors=[[1,1,0],[1,0,1],[1,1,1]], double_sided=true)
mesh.instances("flags", "sail", 16, step=[2,0,1], jitter=[.1,0,.2], seed=21, yaw=[-10,10])
mesh.instances("bulb", shape="Sphere", segments=8, positions=[[0,2,0],[1,2,0]], material="lamp")
particles.put("embers", "Embers", entity="bulb_1")
"""


def test_preview_commit_undo_reopen_scene_commands(editor):
    window, service = editor
    root = window.project_path.parent
    args = dict(revision=service.revision(), operations=SCENE)
    preview = service.dispatch('edit.preview', args)
    files = preview['changes']['files']['added']
    assert len(files) == 3 and not any((root / f).exists() for f in files)
    assert preview['changes']['material_assets']['added'] == ['lamp', 'water']
    result = service.dispatch('edit.apply', args)
    assert result['elements'] == preview['elements']
    assert all((root / f).is_file() for f in files)
    assert window.adapter.graph.undo_stack().count() == 1
    window.actions['Undo'].trigger()
    assert service.revision() == args['revision']
    window.actions['Redo'].trigger()
    assert service.dispatch('project.validate', {})['valid']
    assert service.dispatch('project.save', dict(revision=result['revision']))['saved']
    _, _, scene = load_project(window.project_path)
    assert scene['active_camera'] == 'eye'
    assert entity(scene, 'eye')['rotation'][1] == pytest.approx(degrees(atan2(5, 8)))
    features = scene['features']['3d']
    assert features['effects'][0]['entity'] == 'bulb_1'
    assert features['reflections']['entity'] == 'bay'
    assert features['shader_graph']['material'] == 'water'
    assert features['lights'][0]['casts_shadow']
    assert features['post_process']['enabled'] and features['shadows']['soft_filter']
    assert entity(scene, 'flags_16')['mesh'] == entity(scene, 'sail')['mesh']
    assert entity(scene, 'flags_16')['position'][0] == pytest.approx(30, abs=.1)
    model = json.loads((root / entity(scene, 'sail')['mesh']).read_text('utf-8'))
    assert 'COLOR_0' in model['meshes'][0]['primitives'][0]['attributes']
    assert model['materials'][0]['doubleSided']
    lamp = next(a for a in scene['material_assets'] if a['id'] == 'lamp')
    dialog = MaterialParametersDialog(lamp, name=lamp['name'])
    assert dialog.enable_pbr.isChecked()
    dialog.accept()
    assert dialog.result_parameters['pbr'] == dict(metallic=0, roughness=.5, emission=[4, 1, .1])
    update = 'light.point("fire", intensity=1)\nwater.put("bay", mode="FFT")\nsurface.set(params={"deep":[.1,.2,.3]})'
    edited = service.dispatch('edit.preview', dict(revision=result['revision'], operations=update))
    assert 'files' not in edited['changes']
    service.dispatch('edit.apply', dict(revision=result['revision'], operations=update))
    lights = window.scene['features']['3d']['lights']
    assert len(lights) == 2 and lights[1]['intensity'] == 1
    assert window.scene['features']['3d']['water']['mode'] == 'FFT'


def test_particle_profile_commit_reset_and_undo(editor):
    window, service = editor
    command = ('particles.put("pulse", "Sparks", position=[0,1,0], burst=36, rate=0, seed=7, '
               'acceleration=[2,0,0], floor_y=-1, bounce=.4, size_curve=[.2,1,0], opacity_curve=[1,.9,0])')
    args = dict(revision=service.revision(), operations=command)
    service.dispatch('edit.preview', args)
    assert service.revision() == args['revision']
    result = service.dispatch('edit.apply', args)
    assert service.dispatch('project.save', dict(revision=result['revision']))['saved']
    _, graph, scene = load_project(window.project_path)
    effect = compile_graph(graph, scene)['scene']['features']['3d']['effects'][0]
    assert effect['burst'] == 36 and effect['rate'] == 0 and effect['seed'] == 7
    assert effect['acceleration'] == [2, 0, 0] and effect['bounce'] == .4
    assert effect['opacity_curve'] == [1, .9, 0] and effect['size_curve'] == [.2, 1, 0]
    reset = 'particles.put("pulse", floor_y=null, size_curve=null, opacity_curve=null)'
    service.dispatch('edit.apply', dict(revision=service.revision(), operations=reset))
    updated = window.scene['features']['3d']['effects'][0]
    assert not updated.keys() & {'floor_y', 'bounce', 'size_curve', 'opacity_curve'}
    window.actions['Undo'].trigger()
    assert window.scene['features']['3d']['effects'] == [effect]


def make_sheet(window):
    path = window.project_path.parent / 'assets' / 'flip.png'
    path.parent.mkdir(exist_ok=True)
    image = QImage(8, 8, QImage.Format_RGBA8888)
    colors = [0xffff0000, 0xff00ff00, 0xff0000ff, 0x00000000]
    for y in range(8):
        for x in range(8):
            image.setPixel(x, y, colors[(y // 4) * 2 + x // 4])
    assert image.save(str(path))


def test_particle_sheet_edit_reuse_reopen_and_reset(editor):
    from editor.ui.effects import EffectsDialog, EmitterProfileDialog
    window, service = editor
    make_sheet(window)
    sheet = "sheet='assets/flip.png', grid=[2,2]"
    code = f"particles.put('pulse', {sheet}, fps=8, field=[1,0,0,2,-8]); particles.put('echo', {sheet})"
    args = dict(revision=service.revision(), operations=code)
    service.dispatch('edit.preview', args)
    assert service.revision() == args['revision']
    service.dispatch('edit.apply', args)
    assert window.save_project()
    _, graph, scene = load_project(window.project_path)
    asset, = scene['sprite_assets']
    pulse, echo = compile_graph(graph, scene)['scene']['features']['3d']['effects']
    assert pulse['sheet'] == echo['sheet'] == asset['id']
    assert pulse['fps'] == 8 and pulse['field'][-1] == -8 and 'fps' not in echo
    assert not any(entity.get('sprite') for entity in scene['entities'])
    dialog = EffectsDialog(window)
    profile = EmitterProfileDialog(dialog, dialog.entries[0])
    assert profile.sheet.currentData() == asset['id']
    profile.sheet.setCurrentIndex(0)
    assert not profile.inputs['fps'].isEnabled()
    profile.accept()
    assert not dialog.entries[0].keys() & {'sheet', 'fps'}
    dialog.reject()
    code = "particles.put('pulse', sheet=null, field=null)"
    service.dispatch('edit.apply', dict(operations=code, revision=service.revision()))
    assert not window.scene['features']['3d']['effects'][0].keys() & {'sheet', 'fps', 'field'}
    window.actions['Undo'].trigger()
    assert window.scene['features']['3d']['effects'][0] == pulse
    for invalid in ("sheet='missing'", "sheet='assets/flip.png', grid=[3,2]", "grid=[2,2]",
                    "fps=12", f"{sheet}, fps=0", f"{sheet}, fps=true", "field=[1,1,1]",
                    "field=[0,0,0,0,4]", "field=[0,0,0,1,101]", "field=[0,true,0,1,1]"):
        revision = service.revision()
        with pytest.raises(ValueError):
            service.dispatch('edit.apply', dict(revision=revision, operations=f"particles.put('bad', {invalid})"))
        assert service.revision() == revision


@pytest.mark.skipif(not (ROOT / 'build/node_view.exe').exists(), reason='Requires Windows GPU preview')
def test_gpu_particle_sheet_animation_and_radial_field(editor, tmp_path):
    window, service = editor
    make_sheet(window)
    command = """
camera.put("cam", [0,0,5], [0,0,0], fov=60)
particles.put("pulse", position=[-1,0,0], burst=1, rate=0, speed=0, gravity=0, lifetime=.9, radius=.3, opacity=1, size_curve=[1,1], opacity_curve=[1,1], sheet="assets/flip.png", grid=[2,2], fps=10, field=[1,0,0,4,16])
"""
    service.dispatch('edit.apply', dict(revision=service.revision(), operations=command))
    ir = tmp_path / 'scene.json'
    save_json(ir, compile_graph(window.adapter.document(), window.scene))
    process = subprocess.run(
        [ROOT / 'build/node_view.exe', '--project-root', window.project_path.parent, '--ir', ir,
         '--frames', '30', '--viewport-size', '320', '180', '--capture-frames', tmp_path],
        cwd=tmp_path, capture_output=True, timeout=45)
    assert process.returncode == 0 and b'node_error' not in process.stdout, process.stderr
    # At 60 Hz the fourth cell is fully transparent between frames 18 and 23.
    background = pixels(tmp_path / '21.bmp')
    centers = []
    for frame, channel in ((0, 0), (9, 1), (15, 2), (27, 0)):
        change = pixels(tmp_path / f'{frame}.bmp') - background
        rows, cols = np.where(change[:, :, channel] > 50)
        assert rows.size > 100
        assert np.max(np.delete(change, channel, axis=2)) < 10
        centers.append(cols.mean())
    assert centers[-1] - centers[0] > 16


def test_terrain_heightmap_scatter_and_native_collision(app, editor):
    from tests.test_nodescp import request
    window, service = editor
    image = QImage(16, 16, QImage.Format_RGBA8888)
    image.fill(0xffffffff)
    assert image.save(str(window.project_path.parent/'assets/hill.png'))
    code = """mesh.cone('tree',[20,0,0],[.35,1,.35],'#205549')
terrain.add('hill',12,1,'Alpine',steps=8,image='assets/hill.png',solid=true,scatter='tree',count=10)
mesh.sphere('ball',[0,3,0],body='dynamic')"""
    revision = service.revision()
    params = dict(revision=revision, operations=code)
    plan = service.dispatch('edit.preview', params)
    assert plan['elements']['1']['placed'] == 10
    assert plan['elements']['1']['triangles'] == 128
    if (ROOT/'build/node_preview.exe').exists():
        reply = request(app, service.endpoint, 'preview.replay', revision=revision, frames=120,
                        draft=code, only=['physics.bodies.ball.position'])
        assert 'result' in reply, reply
        assert reply['result']['physics.bodies.ball.position'][1] == pytest.approx(1.5, abs=.05)
    assert service.revision() == revision
    change = service.dispatch('edit.apply', params)
    assert change['elements'] == plan['elements']
    props = [e for e in window.scene['entities'] if e.get('parent') == 'hill']
    assert len(props) == 10 and all(e['position'][1] == 1 for e in props)
    assert entity(window.scene, 'hill')['rigid_body']['shape'] == 'mesh'
    window.actions['Undo'].trigger()
    assert service.revision() == revision
    for bad in ('solid=1','size=-1','steps=true','count=2','biome="Unknown"','image="../hill.png"'):
        with pytest.raises(ValueError):
            service.dispatch('edit.apply', dict(revision=revision,operations=f"terrain.add('hill',{bad})"))
        assert service.revision() == revision


def test_inline_material_physics_and_layer_stack(editor):
    window, service = editor
    image = QImage(32, 16, QImage.Format_RGBA8888)
    image.fill(0xff80bbcc)
    assert image.save(str(window.project_path.parent/'assets/sky.png'))
    source = """camera.side('eye')
parallax.stack({'sky':[24,'assets/sky.png'],'near':[6,'assets/sky.png']},aspect=2,overscan=1)
mesh.sphere('ball',[0,2,0],material='#ef6633',body='dynamic')
mesh.capsule('actor',[3,4,0],material='#EF6633',body='kinematic')
mesh.instances('row',shape='Box',count=3,material='#ef6633',body='fixed')"""
    revision = service.revision()
    params = dict(revision=revision, operations=source)
    before = window.adapter.document()
    plan = service.dispatch('edit.preview', params)
    assert len(plan['changes']['sprite_assets']['added']) == 1
    assert plan['changes']['material_assets']['added'] == ['rgb_ef6633']
    service.dispatch('edit.apply', params)
    assert window.adapter.document() == before
    sky, near = (entity(window.scene, key) for key in ('sky', 'near'))
    assert sky['sprite'] == near['sprite']
    assert sky['scale'][0] == pytest.approx(4 * near['scale'][0])
    assert sky['position'][2] == -14 and near['position'][2] == 4
    sprite = window.scene['sprite_assets'][-1]
    assert sprite['filter'] == 'trilinear' and sprite['width'] == 2 * sprite['height']
    assert entity(window.scene, 'ball')['rigid_body']['shape'] == 'sphere'
    actor = entity(window.scene, 'actor')['rigid_body']
    assert actor['shape'] == 'capsule' and actor['radius'] == actor['half_height'] == .25
    assert all(entity(window.scene, 'row_'+str(i))['rigid_body']['motion'] == 'static' for i in range(1,4))
    window.actions['Undo'].trigger()
    assert service.revision() == revision
    for bad in ("mesh.box('crate',body='test')", "mesh.box('crate',solid=true,body='dynamic')",
                "mesh.box('crate',material='#fff')", "parallax.stack({'a':[1,'assets/../sky.png']})",
                "parallax.stack({'a':[1,'assets/sky.png'],'b':[2,'missing']})",
                "material.put('rgb_123456','#888888'); mesh.box('new',material='#123456')"):
        with pytest.raises(ValueError):
            service.dispatch('edit.apply', dict(revision=revision, operations="camera.side('eye');"+bad))
        assert service.revision() == revision


def test_parallax_cover_and_noncentral_pivot(editor):
    window, service = editor
    path = window.project_path.parent / 'assets' / 'cloud.png'
    path.parent.mkdir(exist_ok=True)
    image = QImage(16, 16, QImage.Format_RGBA8888)
    image.fill(0xff909090)
    assert image.save(str(path))
    code = """
camera.put("eye", preset="side")
sprite.add("back", "assets/cloud.png", asset="cloud", width=2, height=1, pivot=[.25,.75])
parallax.set("back", 8, aspect=2, overscan=1, sorting_order=-2)
parallax.set("front", 4, "cloud", aspect=2, overscan=1)
surface.set("fog")
"""
    service.dispatch('edit.apply', dict(revision=service.revision(), operations=code))
    front, back = (entity(window.scene, key) for key in ('front', 'back'))
    height = 16 * tan(radians(30))
    assert back['position'] == pytest.approx([-.5 * height, .25 * height, 2])
    assert back['scale'] == pytest.approx([height, height, 1])
    assert front['scale'][0] == pytest.approx(height / 2)
    assert front['sprite']['asset'] == back['sprite']['asset']
    assert window.scene['features']['3d']['shader_graph']['opacity'] == 'veil'


def test_invalid_operations_leave_no_files_or_edits(editor):
    window, service = editor
    revision = service.revision()
    for command in (
        'mesh.instances("m", shape="Box", count=4097)',
        'mesh.instances("m", shape="Box", count=2, scale_range=[1,0])',
        'mesh.instances("m", shape="Box", count=2)\nmesh.instances("m", "m_1", 1)',
        'geometry.set("bad", [[0,0,0],[0,1,0],[1,1,1]], [0,1,3])',
        'material.put("bad", roughness=2)',
        'material.put("bad", emission=[-1,0,0])',
        'particles.put("bad", burst=513)',
        'particles.put("bad", burst=true)',
        'particles.put("bad", burst=5, kind="fog")',
        'particles.put("bad", acceleration=[1,2])',
        'particles.put("bad", acceleration=[0,101,0])',
        'particles.put("bad", bounce=.5)',
        'particles.put("bad", floor_y=0, bounce=2)',
        'particles.put("bad", size_curve=[1])',
        'particles.put("bad", size_curve=[0,-2])',
        'particles.put("bad", opacity_curve=[1,1.1])',
        'light.put("spot", "spot", direction=[0,0,0])',
        'water.put("pool", reflection=1.1)',
        'water.put("pond", ripple_detail=5)',
        'water.put("pond", bodies=["missing"])',
        'camera.put("cam", [0,1,0], [0,1,0])',
        'surface.set("water", params={"missing":[1,1,1]})',
        'surface.set("water", detail_sprite="missing")',
    ):
        code = 'mesh.box("staged")\n' + command
        with pytest.raises(ValueError):
            service.dispatch('edit.apply', dict(revision=revision, operations=code))
        assert service.revision() == revision
        assert not list(window.project_path.parent.rglob('*.gltf'))


@pytest.mark.skipif(not (ROOT / 'build/node_view.exe').exists(), reason='Requires Windows GPU preview')
def test_gpu_particle_burst_curve_drift_and_bounce(editor, tmp_path):
    window, service = editor
    command = """
camera.put("cam", [0,0,5], [0,0,0], fov=60)
particles.put("pulse", position=[-.5,.5,0], burst=1, rate=0, speed=0, gravity=16, lifetime=.6, radius=.3, color=[1,0,0], opacity=1, acceleration=[6,0,0], floor_y=-.5, bounce=1, size_curve=[.5,1,.5], opacity_curve=[1,1,1,0])
"""
    service.dispatch('edit.apply', dict(revision=service.revision(), operations=command))
    ir = tmp_path / 'scene.json'
    save_json(ir, compile_graph(window.adapter.document(), window.scene))
    process = subprocess.run(
        [ROOT / 'build/node_view.exe', '--project-root', window.project_path.parent, '--ir', ir,
         '--frames', '41', '--viewport-size', '320', '180', '--capture-frames', tmp_path],
        cwd=tmp_path, capture_output=True, timeout=45)
    assert process.returncode == 0 and b'node_error' not in process.stdout, process.stderr
    # The final frame is past the lifetime, so it provides the clear background.
    background = pixels(tmp_path / '40.bmp')

    def footprint(index):
        frame = pixels(tmp_path / f'{index}.bmp')
        rows, cols = np.where(frame[:, :, 0] - background[:, :, 0] > 25)
        assert rows.size > 10
        return cols.mean(), rows.mean(), rows.size

    start_x, start_y, initial_area = footprint(0)
    middle_x, bottom_y, middle_area = footprint(21)
    end_x, end_y, _ = footprint(30)
    assert middle_area > 2 * initial_area
    assert start_x < middle_x < end_x and end_x - start_x > 10
    assert bottom_y - start_y > 15 and bottom_y - end_y > 8
    assert np.array_equal(pixels(tmp_path / '39.bmp'), background)


@pytest.mark.skipif(not (ROOT / 'build/node_view.exe').exists(), reason='Requires Windows GPU preview')
def test_gpu_local_pbr_and_water_surface_color(editor, tmp_path):
    window, service = editor

    def frame(name, commands):
        service.dispatch('edit.apply', dict(revision=service.revision(), operations=commands))
        ir = tmp_path / 'scene.json'
        save_json(ir, compile_graph(window.adapter.document(), window.scene))
        image = tmp_path / (name + '.bmp')
        process = subprocess.run(
            [ROOT / 'build/node_view.exe', '--project-root', window.project_path.parent, '--ir', ir,
             '--frames', '2', '--viewport-size', '320', '180', '--capture', image],
            cwd=tmp_path, capture_output=True, timeout=45)
        assert process.returncode == 0 and b'node_error' not in process.stdout, process.stderr
        return pixels(image)

    red = frame('red', """
camera.put("cam", [0,2,5], [0,1,0])
material.put("left", "#101010", emission=[2,0,0])
material.put("right", "#101010", emission=[0,2,0])
mesh.box("a", [-1,1,0], material="left")
mesh.box("b", [1,1,0], material="right")
""")
    dark = frame('dark', 'material.put("left", emission=[0,0,0])')
    assert np.count_nonzero(red[:, :160, 0] - dark[:, :160, 0] > 50) > 100
    assert np.array_equal(red[:, 160:], dark[:, 160:])
    sea = frame('sea', """
material.put("sea", "#336699")
water.put("bay", material="sea", foam=0)
surface.set("water", "sea")
""")
    lava = frame('lava', 'surface.set(params={"deep":[1,0,0],"shallows":[1,0,0]})')
    assert np.count_nonzero(lava[:, :, 0] - sea[:, :, 0] > 20) > 500
