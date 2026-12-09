from copy import deepcopy
import subprocess

import numpy as np
import pytest
from PySide6.QtCore import QSettings
from editor.core.app_starters import create_starter_project
from editor.core.codegen import export
from editor.core.compiler import compile_graph
from editor.core.document import load_project
from editor.core.registry import ROOT
from editor.core.surface_graph import compile_surface
from editor.ui.main_window import MainWindow
from editor.ui.surface_graph import SurfaceGraphDialog
from tests.test_environment import pixels


@pytest.mark.skipif(not (ROOT/'build/node_view.exe').is_file(), reason='Windows GPU preview required')
def test_surface_editor_diagnostics_and_native_export(app,tmp_path):
    path=create_starter_project(tmp_path/'Surface','Surface','sandbox')
    window=MainWindow(path,QSettings(str(tmp_path/'settings.ini'),QSettings.IniFormat))
    try:
        dialog=SurfaceGraphDialog(window)
        dialog.operation.setCurrentText('Multiply')
        dialog.new_node()
        assert 'n1' in dialog.status.text() and not dialog.apply_button.isEnabled()
        dialog.table.item(1,2).setText('base')
        dialog.table.item(1,3).setText('n1')
        assert 'cycle' in dialog.status.text()
        dialog.table.item(1,1).setText('Color')
        dialog.table.item(1,2).setText('')
        dialog.table.item(1,3).setText('')
        dialog.table.item(1,4).setText('1, 0, 0')
        dialog.output.setCurrentText('n1')
        assert dialog.apply_button.isEnabled() and dialog.preview.pixmap().width()==128
        window.push_scene('Surface graph', dialog.result_scene())
        assert window.save_project()
    finally:
        window.dirty=False
        window.close()
    _,graph,scene=load_project(path)
    material=scene['features']['3d']['shader_graph']
    def frame(name):
        folder=tmp_path/name
        ir=compile_graph(graph,scene)
        assert ir['scene']['features']['3d']['surface_program']==compile_surface(material)
        export(ir,folder)
        file=folder/'frame.bmp'
        subprocess.run([ROOT/'build/node_view.exe','--project-root',path.parent,'--ir',folder/'game.ir.json',
                        '--frames','2','--capture',file],check=True,capture_output=True,timeout=30)
        return pixels(file)
    red=frame('red')
    material['nodes'][1]['value']=[0,0,1]
    blue=frame('blue')
    assert ((red[:,:,0]-blue[:,:,0]>80)&(blue[:,:,2]-red[:,:,2]>80)).sum()>1000
