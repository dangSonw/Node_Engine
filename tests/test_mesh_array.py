import json
import time
import pytest
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QDialogButtonBox
from editor.core.app_starters import create_starter_project
from editor.core.document import save_json
from editor.core.mesh_array import array_offsets
from editor.core.registry import ROOT
from editor.ui.main_window import MainWindow


def test_patterns():
    assert array_offsets('Line',3,1,[2,1,-1],1)==[(2,1,-1),(4,2,-2)]
    assert array_offsets('Grid',2,2,[2,1,3],1)==[(2,0,0),(0,0,3),(2,0,3)]
    ring = array_offsets('Ring',4,1,[0,0,0],3)
    assert ring[0] == pytest.approx((-3,0,3))
    assert ring[1] == pytest.approx((-6,0,0))
    with pytest.raises(ValueError): array_offsets('Grid',100,100,[0,0,0],0)


@pytest.mark.skipif(not (ROOT/'build/node_view.exe').is_file(),reason='Windows GPU preview required')
def test_batched_draws_across_uniform_boundary(app,tmp_path):
    path=create_starter_project(tmp_path/'Array','Array','sandbox')
    scene_file=path.parent/'scenes/main.json'
    scene=json.loads(scene_file.read_text('utf-8'))
    scene['entities']=[e for e in scene['entities'] if e['id']!='ground']
    save_json(scene_file,scene)
    window=MainWindow(path,QSettings(str(tmp_path/'settings.ini'),QSettings.IniFormat))
    events=[]
    window.runtime.message.connect(events.append)

    def wait(check):
        end=time.monotonic()+12
        while time.monotonic()<end:
            app.processEvents()
            if check(): return
            time.sleep(.01)
        pytest.fail(str(events[-5:])+window.console.toPlainText()[-350:])

    try:
        window.refresh_hierarchy('cube')
        def accept():
            dialog=QApplication.activeModalWidget()
            dialog.pattern.setCurrentText('Grid')
            dialog.count.setValue(10)
            dialog.rows.setValue(7)
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
        QTimer.singleShot(0,accept)
        window.actions['Create Mesh Array…'].trigger()
        assert len(window.scene['entities'])==71
        window.actions['Undo'].trigger()
        assert len(window.scene['entities'])==2
        window.actions['Redo'].trigger()
        assert window.save_project()
        window.open_scene_view()
        wait(lambda:any(e.get('scene_triangles')==70*12 and e['scene_draws']==2 for e in events))
        frame=tmp_path/'array.bmp'
        window.runtime.send('capture',path=str(frame))
        wait(lambda:any(e.get('event')=='capture_done' for e in events))
        image=QImage(str(frame))
        # The rendered array must occupy multiple regions, including off-center cells.
        background=image.pixel(0,0)
        visible=[(x,y) for y in range(0,image.height(),3) for x in range(0,image.width(),3)
                 if image.pixel(x,y)!=background]
        assert len(visible)>100 and max(x for x,_ in visible)-min(x for x,_ in visible)>image.width()*.2
    finally:
        window.dirty=False
        window.close()
        wait(lambda:not window.runtime.active)
