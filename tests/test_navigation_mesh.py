import json
import subprocess
import pytest
from PySide6.QtCore import QSettings
from editor.core.app_starters import create_starter_project
from editor.core.builder import GraphBuilder
from editor.core.codegen import export
from editor.core.document import load_project
from editor.core.registry import ROOT
from editor.ui.main_window import MainWindow
from editor.ui.navmesh import NavMeshDialog


@pytest.mark.skipif(not (ROOT/'build/node_nav_bake.exe').exists(),reason='Requires Windows native navmesh bake')
def test_bake_preview_undo_then_move_and_patrol(app,tmp_path):
    path=create_starter_project(tmp_path/'Nav','Crowd','sandbox')
    w=MainWindow(path,QSettings(str(tmp_path/'settings.ini'),QSettings.IniFormat))
    try:
        dialog=NavMeshDialog(w)
        dialog.preview_mesh()
        assert dialog.apply.isEnabled(),dialog.info.text()
        assert len(dialog.scene.items())>1
        w.push_scene('Bake navigation mesh',dialog.after)
        w.actions['Undo'].trigger()
        assert 'navmesh' not in w.scene.get('features',{}).get('gameplay',{})
        w.actions['Redo'].trigger()
        assert w.save_project()
        scene=load_project(path)[2]
    finally:
        w.dirty=False
        w.close()
    for name,x in [('walker',-2.5),('patroller',2.5)]:
        scene['entities'].append(dict(id=name,name=name,position=[x,0,0],rotation=[0,0,0],scale=[1,1,1]))
    g=GraphBuilder()
    g.add('start','On Game Start')
    previous='start'
    for key,name,values in [('a','Add Nav Agent',{'Entity':'walker'}),('b','Add Nav Agent',{'Entity':'patroller'}),
        ('move','Nav Move To',{'Entity':'walker','Goal':[2.5,0,0]}),
        ('patrol','Nav Patrol',{'Entity':'patroller','Points':[[-2.5,0,0],[2.5,0,0]]})]:
        g.add(key,name,**values)
        g.add(key+'_ok','Set Boolean Variable',Name=key)
        g.connect(previous,'Out',key,'In').connect(key,'Out',key+'_ok','In').connect(key,'Accepted',key+'_ok','Value')
        previous=key+'_ok'
    out=tmp_path/'ir'
    export(g.compile(scene),out)
    at={}
    for frames in (1,25,50,75,100,135,180,225,280):
        result=subprocess.run([ROOT/'build/node_preview.exe','--ir',out/'game.ir.json','--frames',str(frames)],
                              cwd=path.parent,capture_output=True,text=True,timeout=20)
        assert result.returncode==0,result.stderr
        snapshot=json.loads(result.stdout)
        assert all(snapshot['variables'][k]['value'] for k in ('a','b','move','patrol'))
        at[frames]=[snapshot['entities'][n]['position'] for n in ('walker','patroller')]
    assert at[225][0][0]==pytest.approx(2.5,abs=.25)
    assert min(positions[1][0] for positions in at.values()) < -1.8
    assert at[280][1][0] > -1
    assert max(abs(positions[0][2]) for positions in at.values())>.55
    for first,second in at.values():
        assert (first[0]-second[0])**2+(first[2]-second[2])**2 > .30**2
