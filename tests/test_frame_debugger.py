import time
import pytest
from PySide6.QtCore import QSettings
from editor.core.app_starters import create_starter_project
from editor.core.registry import ROOT
from editor.ui.main_window import MainWindow


@pytest.mark.skipif(not (ROOT/'build/node_view.exe').is_file(), reason='Windows GPU preview required')
def test_gpu_pass_readback_at_half_resolution(app,tmp_path):
    path=create_starter_project(tmp_path/'Frame','Frame','sandbox')
    window=MainWindow(path,QSettings(str(tmp_path/'layout.ini'),QSettings.IniFormat))
    messages=[]
    window.runtime.message.connect(messages.append)
    def wait(check):
        deadline=time.monotonic()+12
        while time.monotonic()<deadline:
            app.processEvents()
            if check(): return
            time.sleep(.01)
        pytest.fail(str(messages[-7:])+window.console.toPlainText()[-400:])
    try:
        window.show()
        window.open_scene_view()
        wait(lambda:any(m.get('event')=='metrics' for m in messages))
        window.set_preview_scale(.5)
        window.docks['OutputDock'].show()
        window.output_tabs.setCurrentWidget(window.profiler)
        wait(lambda:any(m.get('gpu_pass_ms') for m in messages))
        timing=next(m['gpu_pass_ms'] for m in messages if m.get('gpu_pass_ms'))
        assert len(timing)==3 and timing[0]>0 and timing[1]>0 and timing[2]>=0
        assert 'GPU  Scene' in window.profiler.frame.text()
        window.actions['Capture Frame Passes'].trigger()
        wait(lambda:window.frame_debugger)
        dialog=window.frame_debugger
        scene,depth,final=dialog.images
        assert scene.size()==depth.size()
        assert abs(final.width()-2*scene.width())<=1
        assert abs(final.height()-2*scene.height())<=1
        dialog.stage.setCurrentIndex(1)
        assert 'device depth' in dialog.info.text()
        colors={depth.pixelColor(x,y).red() for x in range(0,depth.width(),3) for y in range(0,depth.height(),3)}
        assert 0 in colors and len(colors)>8
        assert len({scene.pixel(x,y) for x in range(0,scene.width(),4) for y in range(0,scene.height(),4)})>3
        dialog.stage.setCurrentIndex(2)
        assert 'Upscale' in dialog.info.text()
        dialog.close()
    finally:
        window.dirty=False
        window.close()
        wait(lambda:not window.runtime.active)
