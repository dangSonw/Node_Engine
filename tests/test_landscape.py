import json

import numpy as np
import pytest
from PySide6.QtCore import QSettings

from editor.core.app_starters import create_starter_project
from editor.core.landscape import batch_colliders, mesh_signature, paint
from editor.core.scene import entity
from editor.ui.settings import mouse_preferences


def test_brush_transformed_surface_masks_and_reproducibility(tmp_path):
    project=create_starter_project(tmp_path/'Terrain','Terrain','sandbox')
    scene=json.loads((project.parent/'scenes/main.json').read_bytes())
    ground=entity(scene,'ground')
    ground.update(position=[0,2,0],rotation=[0,0,20])
    model=entity(scene,'cube')['mesh']
    brush=dict(radius=1,density=5,seed=8,slope=25,low=0,high=4)
    def stamp(**kwargs):
        result,group=paint(project.parent,scene,'ground',model,[0,2,0],**(brush|kwargs))
        return [e['position'] for e in result['entities'] if e.get('parent')==group]
    points=stamp()
    assert len(points)>5 and points==stamp() and points!=stamp(seed=9)
    assert np.allclose([p[1] for p in points],[2+p[0]*np.tan(np.deg2rad(20)) for p in points])
    for mask in (dict(slope=15),dict(low=5,high=6)):
        with pytest.raises(ValueError,match='No terrain samples'):
            stamp(**mask)


def test_batch_collider_source_and_query_layer(tmp_path):
    project=create_starter_project(tmp_path/'World','World','sandbox')
    scene=json.loads((project.parent/'scenes/main.json').read_bytes())
    fitted=batch_colliders(project.parent,scene,['cube','ground'])
    for eid in ('cube','ground'):
        item=entity(fitted,eid)
        assert item['layer']==1 and item['rigid_body']['motion']=='static'
        assert item['collider_source']==mesh_signature(project.parent,item['mesh'])
    cube=entity(fitted,'cube')
    mesh=project.parent/cube['mesh']
    doc=json.loads(mesh.read_bytes())
    doc['meshes'][0]['name']='Updated source'
    mesh.write_text(json.dumps(doc))
    assert cube['collider_source']!=mesh_signature(project.parent,cube['mesh'])


def test_mouse_bindings_fall_back_after_invalid_saved_values(tmp_path):
    settings=QSettings(str(tmp_path/'mouse.ini'),QSettings.IniFormat)
    settings.setValue('viewport/select',3)
    settings.setValue('viewport/orbit',3)
    settings.setValue('viewport/invert_y',False)
    prefs=mouse_preferences(settings)
    assert (prefs['select'],prefs['orbit'],prefs['pan'])==(1,3,2)
    assert not prefs['invert_y']
