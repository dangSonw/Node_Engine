import subprocess
import pytest
import numpy as np
from PySide6.QtCore import QSettings
from editor.core.registry import ROOT
from editor.core.compiler import compile_graph
from editor.core.codegen import export
from editor.core.document import load_project
from editor.ui.main_window import MainWindow
from editor.ui.effects import EffectsDialog
from tests.test_environment import pixels


@pytest.mark.skipif(not (ROOT/'build/node_view.exe').is_file(), reason='Windows GPU preview required')
def test_effect_types_and_soft_intersection(app,tmp_path):
    import shutil
    folder=tmp_path/'FX'
    shutil.copytree(ROOT/'examples/AndroidPhysicsCube',folder,ignore=shutil.ignore_patterns('dist','build','generated'))
    path=folder/'AndroidPhysicsCube.nen'
    window=MainWindow(path,QSettings(str(tmp_path/'settings.ini'),QSettings.IniFormat))
    try:
        dialog=EffectsDialog(window)
        dialog.add_effect()
        dialog.anchor.setCurrentIndex(dialog.anchor.findData('cube'))
        scene=dialog.result_scene()
        window.push_scene('Effects',scene)
        assert window.save_project()
    finally:
        window.dirty=False;window.close()
    _,graph,scene=load_project(path)
    three=scene['features']['3d']
    fx=three['effects'][0]
    fx.update(radius=.65,rate=65,color=[1,0,0],opacity=1)
    def frame(name):
        out=tmp_path/name
        export(compile_graph(graph,scene),out)
        file=out/'frame.bmp'
        p=subprocess.run([ROOT/'build/node_view.exe','--ir',out/'game.ir.json','--project-root',folder,
                          '--frames','34','--capture',file],capture_output=True,timeout=45)
        assert p.returncode==0,p.stderr
        return pixels(file)
    three['effects']=[]
    base=frame('base')
    three['effects']=[fx]
    for kind in ('emitter','trail','decal','fog'):
        fx['kind']=kind
        im=frame(kind)
        assert (np.abs(im-base).max(axis=2)>5).sum()>100,kind
        if kind=='emitter':
            fx['softness']=8
            soft=frame('soft')
            assert (np.abs(soft-im).max(axis=2)>5).sum()>100
            fx['softness']=.3
