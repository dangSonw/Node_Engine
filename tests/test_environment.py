import subprocess
import numpy as np
import pytest
from PySide6.QtGui import QImage
from PySide6.QtCore import QSettings
from editor.core.app_starters import create_starter_project
from editor.core.codegen import export
from editor.core.compiler import compile_graph
from editor.core.document import load_project
from editor.core.registry import ROOT
from editor.ui.environment import EnvironmentDialog
from editor.ui.main_window import MainWindow


def pixels(path):
    image=QImage(str(path)).convertToFormat(QImage.Format_RGBA8888)
    assert not image.isNull()
    return np.frombuffer(image.constBits(),np.uint8).reshape(image.height(),image.width(),4)[...,:3].astype(float)


@pytest.mark.skipif(not (ROOT/'build/node_view.exe').exists(),reason='Requires Windows GPU preview')
def test_baked_probe_affects_sky_diffuse_and_rough_reflections(app,tmp_path):
    path=create_starter_project(tmp_path/'Light','Probe','sandbox')
    w=MainWindow(path,QSettings(str(tmp_path/'settings.ini'),QSettings.IniFormat))
    try:
        dialog=EnvironmentDialog(w)
        dialog.resolution.setCurrentText('64')
        dialog.position[2].setValue(2)
        dialog.bake()
        assert dialog.after is not None,dialog.error.text()
        w.push_scene('Bake reflection probe',dialog.after)
        assert w.save_project()
    finally:
        w.dirty=False;w.close()
    _,graph,scene=load_project(path)
    three=scene['features']['3d']
    texture=pixels(path.parent/three['environment']['atlas'])
    sky,mirror,*_,irradiance=np.split(texture,7)
    assert np.abs(sky-mirror).mean()>2 and np.abs(mirror-irradiance).mean()>2
    def frame(name,roughness,visible=True):
        three['environment']['visible']=visible
        three['pbr']={'metallic':1.,'roughness':roughness}
        out=tmp_path/name
        export(compile_graph(graph,scene),out)
        im=out/'image.bmp'
        p=subprocess.run([ROOT/'build/node_view.exe','--ir',out/'game.ir.json','--project-root',path.parent,
                          '--frames','3','--capture',im],cwd=path.parent,capture_output=True,text=True,timeout=30)
        assert p.returncode==0,p.stderr+p.stdout[-500:]
        return pixels(im)
    sharp=frame('sharp',.05)
    rough=frame('rough',.95)
    no_sky=frame('hidden',.95,False)
    assert np.abs(rough-no_sky).mean()>4
    assert np.count_nonzero(np.abs(sharp-rough).max(axis=2)>2)>100
