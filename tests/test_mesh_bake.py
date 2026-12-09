import json
import subprocess

import numpy as np
import pytest
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication, QDialogButtonBox
from editor.core.app_starters import create_starter_project
from editor.core.document import save_json
from editor.core.mesh_bake import bake_boolean, box_proxy, read_geometry, world_transform
from editor.core.projects import compile_project, project_snapshot
from editor.core.registry import ROOT
from editor.core.scene import duplicate_entity, entity
from editor.ui.main_window import MainWindow


def test_transformed_solids_and_empty_cut(tmp_path):
    path = create_starter_project(tmp_path/'Cut', 'Cut', 'sandbox')
    scene = json.loads((path.parent/'scenes/main.json').read_text())
    scene, second = duplicate_entity(scene, 'cube')
    entity(scene, second)['position'][0] = .4
    parent = dict(id='parent', name='Parent', position=[-3, 2, 4], scale=[1,1,1], rotation=[20,45,30])
    scene['entities'].append(parent)
    for eid in ('cube', second):
        entity(scene, eid)['parent'] = 'parent'
    for operation, volume in [('Union',1.4), ('Subtract',.4), ('Intersect',.6)]:
        after, eid = bake_boolean(path.parent, scene, 'cube', second, operation, True)
        output = entity(after, eid)
        mesh = read_geometry(path.parent, output)
        assert mesh.volume == pytest.approx(volume, abs=1e-6)
        assert not entity(after,'cube')['visible']
        mesh.apply_transform(world_transform(after, output))
        if operation=='Union':
            center = world_transform(scene, parent) @ [.2,.5,0,1]
            assert np.allclose(mesh.center_mass, center[:3])
        mesh.apply_translation([8,0,0])
        proxy = box_proxy(mesh)
        assert np.allclose(proxy['parts'][0]['position'], mesh.bounds.mean(axis=0))
        assert proxy['parts'][0]['rotation'] == [1,0,0,0]
    entity(scene, second)['position'][0] = 3
    with pytest.raises(ValueError, match='empty'):
        bake_boolean(path.parent, scene, 'cube', second, 'Intersect', True)
    with pytest.raises(ValueError, match='closed'):
        bake_boolean(path.parent, scene, 'cube', 'ground', 'Subtract', False)


def test_mesh_workshop_menu_and_native_loading(app,tmp_path):
    path = create_starter_project(tmp_path/'Bake', 'Bake', 'sandbox')
    window = MainWindow(path,QSettings(str(tmp_path/'layout.ini'),QSettings.IniFormat))

    def choose(operation, action, other=None):
        def click():
            dialog = QApplication.activeModalWidget()
            dialog.operation.setCurrentText(operation)
            if other:
                dialog.other.setCurrentIndex(dialog.other.findData(other))
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
            # An unexpected worker error must fail the test instead of hanging it.
            QTimer.singleShot(4000, dialog, dialog.reject)
        QTimer.singleShot(0, click)
        window.actions[action].trigger()

    try:
        window.create_shape('Sphere',24,[1,1,1],None,False)
        sphere = window.selected_entity_id()
        window.commit_entity_property(sphere,'position',[.4,.5,0])
        window.refresh_hierarchy('cube')
        choose('Subtract','Boolean Solids…',sphere)
        result = window.selected_entity_id()
        assert entity(window.scene,result)['name']=='Subtract'
        original = entity(window.scene,result)['mesh']
        triangles = len(read_geometry(path.parent,entity(window.scene,result)).faces)
        choose('Bake reduced mesh','LOD and Collision Proxy…')
        changed = entity(window.scene,result)
        assert changed['mesh']!=original and len(read_geometry(path.parent,changed).faces)<triangles
        window.actions['Undo'].trigger()
        assert entity(window.scene,result)['mesh']==original
        window.actions['Redo'].trigger()
        choose('Fit box collider','LOD and Collision Proxy…')
        assert entity(window.scene,result)['rigid_body']['motion']=='static'
        assert window.save_project()
        ir=tmp_path/'model.json'
        save_json(ir,compile_project(project_snapshot(path)))
        exe=ROOT/'build/node_view.exe'
        if exe.is_file():
            capture=tmp_path/'geometry.bmp'
            completed=subprocess.run([str(exe),'--project-root',str(path.parent),'--ir',str(ir),
                         '--frames','3','--capture',str(capture)],capture_output=True,timeout=30)
            assert completed.returncode==0, completed.stderr
            assert capture.stat().st_size>1000
    finally:
        window.dirty=False
        window.close()
