import subprocess
import pytest
import numpy as np
from PySide6.QtCore import QSettings
from editor.core.app_starters import create_starter_project
from editor.core.compiler import compile_graph
from editor.core.codegen import export
from editor.core.document import load_project
from editor.core.registry import ROOT
from editor.ui.lighting import LightingDialog
from editor.ui.main_window import MainWindow
from tests.test_environment import pixels


@pytest.mark.skipif(not (ROOT/'build/node_view.exe').is_file(), reason='Windows GPU preview required')
def test_directional_shadow_and_spot_cone(app, tmp_path):
    path=create_starter_project(tmp_path/'Shadows','Shadows','sandbox')
    window=MainWindow(path,QSettings(str(tmp_path/'settings.ini'),QSettings.IniFormat))
    try:
        dialog=LightingDialog(window)
        if not dialog.lights: dialog.add_light()
        dialog.kind.setCurrentText('directional')
        dialog.casts.setChecked(True)
        dialog.intensity.setValue(4)
        dialog.distance.setValue(12)
        dialog.apply()
        window.push_scene('Lighting',dialog.result_scene())
        assert window.save_project()
    finally:
        window.dirty=False
        window.close()
    _,graph,scene=load_project(path)
    three=scene['features']['3d']
    light=three['lights'][0]
    def frame(name):
        folder=tmp_path/name
        export(compile_graph(graph,scene),folder)
        path_image=folder/'frame.bmp'
        result=subprocess.run([ROOT/'build/node_view.exe','--project-root',path.parent,'--ir',folder/'game.ir.json',
                '--frames','2','--capture',path_image],capture_output=True,timeout=40)
        assert result.returncode==0,result.stderr
        return pixels(path_image)
    shadow=frame('shadow')
    three['shadows']['debug']=2
    mask=frame('visibility')
    three['shadows']['debug']=1
    cascades=frame('splits')
    assert np.abs(cascades-mask).mean()>3
    three['shadows']['debug']=0
    light['casts_shadow']=False
    unshadowed=frame('flat')
    assert (unshadowed-shadow).max()>30
    assert ((unshadowed-shadow).max(axis=2)>10).sum()>100
    light.update(kind='spot',position=[0,3,0],direction=[0,-1,0],intensity=45,angle=25)
    downward=frame('down')
    light['direction']=[0,1,0]
    upward=frame('up')
    assert ((downward-upward).max(axis=2)>20).sum()>1000
