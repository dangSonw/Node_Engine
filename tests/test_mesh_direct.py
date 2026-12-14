from copy import deepcopy
import json
import struct
import subprocess

import numpy as np
import pytest
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication, QDialogButtonBox

from editor.core.app_starters import create_starter_project
from editor.core.assets import model_dependencies, model_document
from editor.core.document import load_project, save_json
from editor.core.mesh_bake import read_geometry
from editor.core.mesh_direct import open_mesh
from editor.core.primitives import SHAPES, primitive_asset, store_mesh
from editor.core.profile_mesh import profile_mesh
from editor.core.projects import compile_project, project_snapshot
from editor.core.registry import ROOT
from editor.core.scene import duplicate_entity, entity
from editor.ui.main_window import MainWindow


@pytest.mark.parametrize('shape', SHAPES)
def test_primitive_vertex_seams_and_glb_roundtrip(tmp_path, shape):
    source = primitive_asset(tmp_path, shape)
    mesh = open_mesh(tmp_path, source)
    doc = model_document(tmp_path / source)
    mesh.points[0] += [.05, .03, .01]
    relative = mesh.save(tmp_path)
    path = tmp_path / relative
    assert path.suffix == '.glb' and model_dependencies(path) == [path]
    assert struct.unpack('<4sII', path.read_bytes()[:12]) == (b'glTF', 2, path.stat().st_size)
    assert model_document(path)['materials'] == doc['materials']
    edited = open_mesh(tmp_path, relative)
    assert np.array_equal(edited.indices, mesh.indices)
    assert np.all(edited.vertices[mesh.groups == 0] == mesh.points[0])
    assert np.allclose(edited.vertices.min(axis=0), edited.position['min'])
    assert np.allclose(edited.vertices.max(axis=0), edited.position['max'])
    assert np.allclose(np.linalg.norm(edited.normals, axis=1), 1)
    geometry = read_geometry(tmp_path, {'mesh': relative})
    assert len(geometry.faces) == len(mesh.faces)
    if shape == 'Box':
        assert len(mesh.points) == 8 and np.count_nonzero(mesh.groups == 0) == 3
        assert len(np.unique(edited.normals[mesh.groups == 0], axis=0)) == 3
        geometry.merge_vertices()
        assert geometry.is_watertight


@pytest.mark.parametrize('shape,count,triangles', [
    ('Tetrahedron', 4, 4), ('Octahedron', 6, 8), ('Dodecahedron', 20, 36), ('Icosahedron', 12, 20)])
def test_platonic_solids_are_closed_and_editable(tmp_path, shape, count, triangles):
    source = primitive_asset(tmp_path, shape)
    assert source == primitive_asset(tmp_path, shape, 9)
    mesh = open_mesh(tmp_path, source)
    assert len(mesh.points) == count and len(mesh.faces) == triangles
    assert np.allclose(np.linalg.norm(mesh.points, axis=1), .5)
    assert mesh.uv.min() >= 0 and mesh.uv.max() <= 1
    geometry = read_geometry(tmp_path, {'mesh': source})
    geometry.merge_vertices()
    assert geometry.is_watertight and geometry.is_volume


def test_texture_coordinates_preserve_split_seams_and_other_attributes(tmp_path):
    source = primitive_asset(tmp_path, 'Sphere', 12)
    mesh = open_mesh(tmp_path, source)
    u, v = mesh.uv.T
    mesh.set_uv_matrix(mesh.transformed_uv([2, -1], 90, [.25, .75], [0, 0]))
    assert np.allclose(mesh.uv, np.column_stack((v + .25, 2 * u + .75)))
    edited = open_mesh(tmp_path, mesh.save(tmp_path))
    assert np.array_equal(edited.uv, mesh.uv)
    for field in ('normals', 'vertices', 'indices'):
        assert np.array_equal(getattr(edited, field), getattr(mesh, field))
    assert np.array_equal(open_mesh(tmp_path, source).uv, mesh.original_uv)
    edited.points[0] += [.01, .01, .01]
    assert np.array_equal(open_mesh(tmp_path, edited.save(tmp_path)).uv, mesh.uv)


def test_uv_dialog_undo_and_geometry_move(app, tmp_path):
    from editor.ui.mesh_direct import DirectMeshDialog
    mesh = open_mesh(tmp_path, primitive_asset(tmp_path, 'Box'))
    dialog = DirectMeshDialog(tmp_path, mesh)
    try:
        save = dialog.buttons.button(QDialogButtonBox.Save)
        assert not save.isEnabled() and mesh.uv is None
        dialog.uv_fields[0].setValue(0)
        dialog.apply_uv.click()
        assert dialog.error.text() and not dialog.history.canUndo()
        dialog.uv_fields[0].setValue(2)
        dialog.apply_uv.click()
        assert save.isEnabled()
        uv = mesh.uv.copy()
        assert np.allclose(uv.min(axis=0), [-.5, 0]) and np.allclose(uv.max(axis=0), [1.5, 1])
        a, b, c = uv[mesh.indices].transpose(1, 0, 2)
        assert np.allclose(abs(np.linalg.det(np.stack([b-a, c-a], axis=1))), 2)
        dialog.move_by([.05, 0, 0])
        dialog.history.undo()
        assert np.array_equal(mesh.points, mesh.original) and save.isEnabled()
        dialog.history.undo()
        assert mesh.uv is None and not save.isEnabled()
        dialog.history.redo()
        assert np.array_equal(mesh.uv, uv) and save.isEnabled()
        dialog.history.redo()
        save.click()
        reopened = open_mesh(tmp_path, dialog.relative)
        assert np.array_equal(reopened.uv, uv)
        assert np.array_equal(reopened.vertices, mesh.points[mesh.groups])
    finally:
        dialog.close()
        dialog.deleteLater()


def test_edited_sphere_shares_normals_at_pole_and_adjacent_uv_seam(tmp_path):
    mesh = open_mesh(tmp_path, primitive_asset(tmp_path, 'Sphere', 32))
    pole = mesh.points[:, 1].argmax()
    copies = mesh.groups == pole
    mesh.points[pole, 1] += .03
    edited = open_mesh(tmp_path, mesh.save(tmp_path))
    assert np.allclose(edited.normals[copies], [0, 1, 0], atol=1e-6)
    # Move one neighbor. Only one copy of the UV seam touches the moved triangles.
    ring = np.unique(mesh.faces[(mesh.faces == pole).any(axis=1)])
    seam = ring[mesh.points[ring, 0].argmax()]
    neighbors = mesh.faces[(mesh.faces == seam).any(axis=1) & (mesh.faces == pole).any(axis=1)]
    neighbor = neighbors[0]
    side, = set(neighbor) - {pole, seam}
    edited.points[side, 1] += .02
    reopened = open_mesh(tmp_path, edited.save(tmp_path))
    for point in (pole, seam):
        normals = reopened.normals[mesh.groups == point]
        assert len(normals) > 1 and np.all(normals == normals[0])
    bottom = mesh.groups == mesh.points[:, 1].argmin()
    assert np.array_equal(reopened.normals[bottom], mesh.normals[bottom])


def test_camera_selects_only_visible_parts_of_triangles(app):
    js = pytest.importorskip('PySide6.QtQml').QJSEngine()
    source = (ROOT / 'editor/ui/mesh_view/camera.js').read_text('utf-8')
    result = js.evaluate(source + """
        const camera = new OrbitCamera({clientWidth: 400, clientHeight: 400});
        camera.yaw = camera.pitch = 0;
        camera.fit([-1, -1, 0, 1, 1, 0]);
        camera.orient();
        function pick(mode, points, x, y) {
            const faces = points.length === 9 ? [0,1,2] : [0,1,2,3,4,5];
            return camera.pick(points, faces, [0,1,1,2,0,2], mode,
                               200 + x * camera.scale, 200 - y * camera.scale);
        }
        const front = [-1,-1,48, 1,-1,48, 0,1,48];
        const back = [-1,-1,0, 1,-1,0, 0,1,0];
        const huge = [-10,-10,0, 10,-10,0, 0,10,0];
        JSON.stringify([
            pick('Face', front.concat(back), 0, 0),
            pick('Face', [-1,-1,-48, 1,-1,-48, 0,1,-48], 0, 0),
            pick('Vertex', [0,0,26, -.5,1,0, .5,1,0], .01, .1),
            pick('Edge', [-.25,0,26, .25,0,26, 0,1,0], .02, .1),
            pick('Face', huge, 0, 0),
            pick('Vertex', huge, 0, 0),
            pick('Edge', huge, 0, 0)
        ]);
    """)
    assert not result.isError(), result.toString()
    assert json.loads(result.toString()) == [1, None, 2, 1, 0, None, None]


def test_profile_rejects_collapsed_face_and_external_changes(tmp_path):
    model = profile_mesh('Extrude', [[0, 0], [1, 0], [0, 1]], [[0, 0, 0], [0, 1, 0]])
    source = store_mesh(tmp_path, 'procedural', 'extrude', model)
    mesh = open_mesh(tmp_path, source)
    a, b = mesh.edges[0]
    with pytest.raises(ValueError, match='collapse'):
        mesh.translated([a], mesh.points[b] - mesh.points[a])
    assert np.array_equal(mesh.points, mesh.original)
    mesh.points[mesh.faces[0]] += [0, .1, 0]
    relative = mesh.save(tmp_path)
    assert len(open_mesh(tmp_path, relative).faces) == 8
    (tmp_path / relative).write_bytes(b'external')
    with pytest.raises(ValueError, match='modified'):
        mesh.save(tmp_path)
    assert (tmp_path / relative).read_bytes() == b'external'
    (tmp_path / source).write_bytes(b'newer')
    with pytest.raises(ValueError, match='source mesh changed'):
        mesh.save(tmp_path)


@pytest.mark.parametrize('key, value', [('animations', [{}]), ('skins', [{}]), ('images', [{}])])
def test_unsupported_source_is_rejected(tmp_path, key, value):
    relative = primitive_asset(tmp_path, 'Plane')
    doc = model_document(tmp_path / relative)
    doc[key] = value
    (tmp_path / relative).write_text(json.dumps(doc))
    with pytest.raises(ValueError, match='static'):
        open_mesh(tmp_path, relative)


def test_geometry_action_is_local_cancelable_and_persistent(app, tmp_path):
    project = create_starter_project(tmp_path / 'Workshop', 'Workshop', 'sandbox')
    window = MainWindow(project, QSettings(str(tmp_path / 'editor.ini'), QSettings.IniFormat))
    try:
        before, other = duplicate_entity(window.scene, 'cube')
        window.push_scene('Two cubes', before, 'cube')
        original = entity(before, 'cube')['mesh']
        old = (project.parent / original).read_bytes()
        moves = []
        errors = []

        def launch(save):
            def edit():
                dialog = QApplication.activeModalWidget()
                try:
                    for kind in ('Vertex', 'Edge', 'Face'):
                        dialog.mode.setCurrentText(kind)
                        points = dialog.mesh.points.copy()
                        dialog.axes[0].setValue(.125)
                        dialog.apply.click()
                        changed = dialog.mesh.points.copy()
                        moves.append(np.count_nonzero(np.any(points != changed, axis=1)))
                        dialog.history.undo()
                        assert np.array_equal(points, dialog.mesh.points)
                        dialog.history.redo()
                        assert np.array_equal(changed, dialog.mesh.points)
                    if save:
                        dialog.buttons.button(QDialogButtonBox.Save).click()
                        assert dialog.relative, dialog.error.text()
                except Exception as error:
                    errors.append(error)
                finally:
                    if dialog.isVisible():
                        dialog.reject()

            def click():
                parent = QApplication.activeModalWidget()
                QTimer.singleShot(0, parent, edit)
                parent.edit_mesh.click()
                if parent.isVisible():
                    parent.reject()

            QTimer.singleShot(0, click)
            window.actions['LOD and Collision Proxy…'].trigger()
            assert not errors, errors

        launch(False)
        assert window.scene == before
        assert not list((project.parent / 'assets/procedural').glob('*.glb'))
        launch(True)
        assert moves == [1, 2, 3] * 2
        changed = entity(window.scene, 'cube')['mesh']
        assert changed != original and entity(window.scene, other)['mesh'] == original
        expected = deepcopy(before)
        entity(expected, 'cube')['mesh'] = changed
        assert window.scene == expected
        window.actions['Undo'].trigger()
        assert window.scene == before
        window.actions['Redo'].trigger()
        assert window.scene == expected
        assert window.save_project()
        assert entity(load_project(project)[2], 'cube')['mesh'] == changed
        assert changed in json.dumps(compile_project(project_snapshot(project)))
        assert old == (project.parent / original).read_bytes()
    finally:
        window.dirty = False
        window.close()


@pytest.mark.skipif(not (ROOT / 'build/node_view.exe').exists(), reason='Requires native Windows viewer')
def test_edited_glb_renders_in_native_game(tmp_path):
    project = create_starter_project(tmp_path / 'NativeMesh', 'NativeMesh', 'sandbox')
    scene = load_project(project)[2]
    cube = entity(scene, 'cube')
    mesh = open_mesh(project.parent, cube['mesh'])
    mesh.points[mesh.points[:, 1] > 0, 1] += .4
    edited = mesh.save(project.parent)
    from tests.test_environment import pixels

    def capture(name):
        save_json(tmp_path / 'game.ir.json', compile_project(project_snapshot(project)))
        image = tmp_path / f'{name}.bmp'
        result = subprocess.run([ROOT / 'build/node_view.exe', '--project-root', project.parent,
                                 '--ir', tmp_path / 'game.ir.json', '--frames', '3', '--capture', image],
                                capture_output=True, timeout=25)
        assert result.returncode == 0 and b'node_error' not in result.stdout, result.stderr
        return pixels(image)

    before = capture('original')
    cube['mesh'] = edited
    save_json(project.parent / 'scenes/main.json', scene)
    after = capture('glb')
    assert np.count_nonzero(np.abs(before - after).max(axis=2) > 10) > 1000
