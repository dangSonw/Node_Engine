import base64
import json
import struct

import pytest

from editor.core.app_starters import create_starter_project
from editor.core.primitives import SHAPES, primitive_asset, primitive_settings
from editor.core.projects import compile_project, project_snapshot


@pytest.mark.parametrize('shape',SHAPES)
def test_portable_mesh_indices_and_winding(tmp_path,shape):
    relative=primitive_asset(tmp_path,shape)
    assert primitive_asset(tmp_path,shape)==relative
    mesh=json.loads((tmp_path/relative).read_text())
    data=base64.b64decode(mesh['buffers'][0]['uri'].split(',')[1])
    prim=mesh['meshes'][0]['primitives'][0]
    def values(index,fmt):
        accessor=mesh['accessors'][index]
        view=mesh['bufferViews'][accessor['bufferView']]
        start=view.get('byteOffset',0)
        return list(struct.iter_unpack(fmt,data[start:start+view['byteLength']]))
    positions=values(prim['attributes']['POSITION'],'<3f')
    normals=values(prim['attributes']['NORMAL'],'<3f')
    indices=[i for (i,) in values(prim['indices'],'<H')]
    assert len(indices)%3==0 and max(indices)<len(positions)
    for i,j,k in zip(indices[::3],indices[1::3],indices[2::3]):
        u=[b-a for a,b in zip(positions[i],positions[j])]
        v=[c-a for a,c in zip(positions[i],positions[k])]
        cross=[u[(axis+1)%3]*v[(axis+2)%3]-u[(axis+2)%3]*v[(axis+1)%3] for axis in range(3)]
        assert sum(n*f for n,f in zip(normals[i],cross))>0


def test_sandbox_compiles_and_preserves_modified_mesh(tmp_path):
    path=create_starter_project(tmp_path/'Sandbox','Sandbox','sandbox')
    ir=compile_project(project_snapshot(path))
    assert ir['scenes']['main']['scene']['active_camera']=='camera'
    mesh=path.parent/primitive_asset(path.parent,'Box')
    mesh.write_text('edited')
    with pytest.raises(ValueError,match='modified'):
        primitive_asset(path.parent,'Box')
    assert mesh.read_text()=='edited'


def test_static_solid_and_editable_mesh_component(app,tmp_path):
    from PySide6.QtCore import QSettings,QTimer
    from PySide6.QtWidgets import QApplication
    from editor.ui.main_window import MainWindow
    path=create_starter_project(tmp_path/'World','World','sandbox')
    window=MainWindow(path,QSettings(str(tmp_path/'layout.ini'),QSettings.IniFormat))
    try:
        mat=window.scene['material_assets'][0]['id']
        window.create_shape('Cylinder',17,[2.,1.,2.],mat,True)
        eid=window.selected_entity_id()
        def change():
            dialog=QApplication.activeModalWidget()
            if dialog.shape.currentText()=='Cylinder' and dialog.segments.value()==17:
                dialog.shape.setCurrentText('Torus'); dialog.segments.setValue(24); dialog.accept()
            else: dialog.reject()
        QTimer.singleShot(0,change)
        window.choose_primitive_mesh(eid)
        item=next(e for e in window.scene['entities'] if e['id']==eid)
        assert primitive_settings(path.parent,item['mesh'])==('Torus',24)
        assert item['rigid_body']['motion']=='static' and item['material']['asset']==mat
        assert window.save_project()
        assert compile_project(project_snapshot(path))['scenes']['main']['scene']['entities']
    finally:
        window.dirty=False; window.close()


def test_spawn_preset_graph_undo_and_runtime(app,tmp_path):
    import subprocess
    from PySide6.QtCore import QSettings
    from editor.core.document import save_json
    from editor.core.registry import ROOT
    from editor.ui.main_window import MainWindow
    path=create_starter_project(tmp_path/'test','Preset','sandbox')
    window=MainWindow(path,QSettings(str(tmp_path/'config.ini'),QSettings.IniFormat))
    try:
        material=window.scene['material_assets'][0]['id']
        window.create_shape('Torus',12,[2.,1.,2.],material,True,spawn=True)
        assert len(window.scene['entities'])==3
        assert len(window.scene['prefab_assets'])==1
        window.actions['Undo'].trigger()
        assert not window.scene.get('prefab_assets') and len(window.adapter.document()['nodes'])==2
        window.actions['Redo'].trigger()
        spawn=next(n for n in window.adapter.graph.all_nodes() if n.name()=='Spawn Torus')
        start=next(n for n in window.adapter.graph.all_nodes() if n.get_property('stable_id')=='start')
        start.outputs()['Out'].connect_to(spawn.inputs()['In'])
        assert window.save_project()
        program=compile_project(project_snapshot(path))
        native=ROOT/'build/node_preview.exe'
        if native.exists():
            ir=tmp_path/'program.json'
            save_json(ir,program)
            run=subprocess.run([str(native),'--ir',str(ir),'--frames','2','--project-root',str(path.parent)],
                               capture_output=True,encoding='utf-8',timeout=25,check=True)
            state=json.loads(run.stdout)
            torus=next(e for e in state['scene']['entities'] if e['name']=='Torus')
            assert torus['scale']==[2,1,2] and torus['rigid_body']['motion']=='static'
            assert torus['material']['asset']==material and 'torus' in torus['mesh']
    finally:
        window.dirty=False
        window.close()
