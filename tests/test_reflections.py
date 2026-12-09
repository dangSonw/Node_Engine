import subprocess
import pytest
import numpy as np
from PySide6.QtCore import QSettings
from editor.core.codegen import export
from editor.core.compiler import compile_graph
from editor.core.document import load_project
from editor.core.registry import ROOT
from editor.core.app_starters import create_starter_project
from editor.ui.main_window import MainWindow
from editor.ui.reflections import ReflectionDialog
from tests.test_environment import pixels


@pytest.mark.skipif(not (ROOT/'build/node_view.exe').is_file(), reason='Windows GPU preview required')
def test_reflected_cube_ssr_planar_and_probe_fallback(app,tmp_path):
    path=create_starter_project(tmp_path/'Mirror','Mirror','sandbox')
    w=MainWindow(path,QSettings(str(tmp_path/'mirror.ini'),QSettings.IniFormat))
    try:
        dialog=ReflectionDialog(w)
        dialog.surface.setCurrentIndex(dialog.surface.findData('ground'))
        dialog.fields['strength'].setValue(1)
        scene=dialog.result_scene()
        assert scene['features']['3d']['reflections']['entity']=='ground'
        w.push_scene('Edit reflections',scene)
        assert w.save_project()
    finally:
        w.dirty=False; w.close()
    _,graph,scene=load_project(path)
    cfg=scene['features']['3d']['reflections']
    def frame(name,planar,ssr):
        cfg.update(planar=planar,ssr=ssr)
        out=tmp_path/name
        export(compile_graph(graph,scene),out)
        file=out/'frame.bmp'
        p=subprocess.run([ROOT/'build/node_view.exe','--project-root',path.parent,'--ir',out/'game.ir.json',
            '--frames','4','--capture',file],capture_output=True,timeout=40)
        assert p.returncode==0,p.stderr
        return pixels(file)
    fallback=frame('fallback',False,False)
    mirror=frame('planar',True,False)
    ssr=frame('ssr',False,True)
    assert (np.abs(mirror-fallback).max(axis=2)>12).sum()>120
    assert (np.abs(ssr-fallback).max(axis=2)>12).sum()>120
