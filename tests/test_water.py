from copy import deepcopy
import json
import subprocess
import pytest

import numpy as np
from PySide6.QtCore import Qt, QSettings
from editor.core.codegen import export
from editor.core.compiler import compile_graph
from editor.core.document import load_project
from editor.core.registry import ROOT
from editor.ui.main_window import MainWindow
from editor.ui.water import WaterDialog
from tests.test_environment import pixels


@pytest.mark.skipif(not (ROOT/'build/node_view.exe').is_file(), reason='Windows GPU preview required')
def test_water_fft_gerstner_and_buoyancy(app,tmp_path):
    import shutil
    folder=tmp_path/'Water'
    shutil.copytree(ROOT/'examples/AndroidPhysicsCube',folder,ignore=shutil.ignore_patterns('dist','generated','build'))
    path=folder/'AndroidPhysicsCube.nen'
    window=MainWindow(path,QSettings(str(tmp_path/'ui.ini'),QSettings.IniFormat))
    try:
        dialog=WaterDialog(window)
        dialog.bodies.item(0).setCheckState(Qt.Checked)
        scene,eid=dialog.result_scene()
        surface=next(e for e in scene['entities'] if e['id']==eid)
        surface['position']=[0,1.6,0]
        window.push_scene('Add water',scene)
        assert window.save_project()
    finally:
        window.dirty=False
        window.close()
    _,graph,scene=load_project(path)
    water=scene['features']['3d']['water']
    def run(name,frames,display=True):
        out=tmp_path/name
        export(compile_graph(graph,scene),out)
        binary=ROOT/('build/node_view.exe' if display else 'build/node_preview.exe')
        args=[binary,'--ir',out/'game.ir.json','--project-root',folder,'--frames',str(frames),'--output',out/'state.json']
        if display: args+=['--capture',out/'water.bmp']
        p=subprocess.run(args,capture_output=True,timeout=45)
        assert p.returncode==0,p.stderr
        if display: return pixels(out/'water.bmp')
        return json.loads((out/'state.json').read_text())['entities']['cube']['position'][1]
    initial=run('gerstner',1)
    moved=run('moved',24)
    water['mode']='FFT'
    fft=run('fft',24)
    assert np.abs(initial-moved).mean()>1 and np.abs(fft-moved).mean()>1
    water['foam']=0
    clean=run('nofoam',24)
    assert np.count_nonzero(np.abs(fft-clean).max(axis=2)>5)>100
    y=run('float',180,False)
    water['bodies']=[]
    sink=run('sink',180,False)
    assert y>sink+.5 and abs(sink-.55)<.02
