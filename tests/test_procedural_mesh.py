import json
import subprocess
from pathlib import Path
import pytest
from PySide6.QtCore import QSettings,QTimer
from PySide6.QtGui import QImage,QColor
from PySide6.QtWidgets import QApplication
from editor.core.app_starters import create_starter_project
from editor.core.document import save_json
from editor.core.profile_mesh import polygon
from editor.core.projects import compile_project,project_snapshot
from editor.core.registry import ROOT
from editor.core.terrain import height_field,terrain_mesh
from editor.ui.main_window import MainWindow


def test_concave_profile_and_invalid_crossings():
    ring,cap=polygon([[0,0],[2,0],[2,1],[1,1],[1,2],[0,2]])
    assert len(cap)==12
    with pytest.raises(ValueError): polygon([[0,0],[4,1],[0,2],[3,0]])


def test_terrain_seed_flat_heightmap_slope_and_scatter(tmp_path):
    heights=height_field(15,8,5)
    assert heights==height_field(15,8,5) and heights!=height_field(16,8,5)
    image=QImage(3,3,QImage.Format_RGB32); image.fill(QColor('white'))
    path=tmp_path/'height.png'; image.save(str(path))
    model,scatter=terrain_mesh(19,10,3,8,'Desert',10,0,path)
    assert len(scatter)==10 and all(abs(p[1]-3)<1e-6 for p,_ in scatter)
    assert model['accessors'][-1]['count']==8*8*6
    assert 'COLOR_0' in model['meshes'][0]['primitives'][0]['attributes']
    assert not terrain_mesh(19,10,3,8,'Alpine',10,0)[1]


def test_menu_bakes_load_on_native_gpu(app,tmp_path):
    path=create_starter_project(tmp_path/'Landscape','Landscape','sandbox')
    window=MainWindow(path,QSettings(str(tmp_path/'user.ini'),QSettings.IniFormat))
    try:
        for mode in ('Extrude','Sweep','Revolve'):
            def bake():
                dlg=QApplication.activeModalWidget()
                dlg.mode.setCurrentText(mode); dlg.bake()
            QTimer.singleShot(0,bake)
            window.actions['Model from Profile…'].trigger()
        def terrain():
            dlg=QApplication.activeModalWidget()
            dlg.model.setCurrentIndex(1); dlg.count.setValue(6); dlg.slope.setValue(90); dlg.bake()
        QTimer.singleShot(0,terrain)
        window.actions['Terrain and Scatter…'].trigger()
        assert len(window.scene['entities'])==13
        window.actions['Undo'].trigger()
        assert len(window.scene['entities'])==6
        window.actions['Redo'].trigger()
        assert window.save_project()
        ir=tmp_path/'scene.json'; save_json(ir,compile_project(project_snapshot(path)))
        exe=ROOT/'build/node_view.exe'
        if exe.exists():
            run=subprocess.run([str(exe),'--project-root',str(path.parent),'--ir',str(ir),'--frames','3',
                                '--capture',str(tmp_path/'frame.bmp')],capture_output=True,encoding='utf-8',timeout=30,check=True)
            events=[json.loads(line) for line in run.stdout.splitlines() if line.startswith('{')]
            geometry=[e for e in events if e.get('event')=='asset_loaded' and 'procedural/' in e['path']]
            assert len(geometry)==4 and all(e['triangles']>0 for e in geometry)
            image=QImage(str(tmp_path/'frame.bmp'))
            assert not image.isNull()
    finally:
        window.dirty=False; window.close()
