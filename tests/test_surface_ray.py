import os
import time
import pytest
from PySide6.QtCore import QSettings
from editor.core.registry import ROOT
from editor.core.app_starters import create_starter_project
from editor.ui.main_window import MainWindow
from editor.ui.surface_ray import SurfaceRayDialog


@pytest.mark.skipif(not (ROOT/'build/node_view.exe').is_file(), reason='Windows GPU preview required')
def test_ray_hit_miss_and_moving_instance(app,tmp_path):
    path=create_starter_project(tmp_path/'Ray','Ray','sandbox')
    w=MainWindow(path,QSettings(str(tmp_path/'settings.ini'),QSettings.IniFormat))
    events=[]
    w.runtime.message.connect(events.append)
    def wait(test):
        deadline=time.monotonic()+40
        while time.monotonic()<deadline:
            app.processEvents()
            if test():return
            time.sleep(.01)
        pytest.fail(str(events[-3:])+w.console.toPlainText()[-500:])
    try:
        w.open_scene_view()
        wait(lambda:any(e.get('event')=='metrics' for e in events))
        dialog=SurfaceRayDialog(w)
        def trace():
            dialog.trace()
            wait(lambda:any(e.get('event')=='surface_ray' and e['request']==dialog.request for e in events))
            return next(e for e in events if e.get('event')=='surface_ray' and e['request']==dialog.request)
        first=trace()
        print(first)
        assert first['entity']=='cube' and first['normal']==pytest.approx([0,1,0])
        assert 'Hit cube' in dialog.result.text()
        w.runtime.send('set_property',entity='cube',property='position',value=[2,.5,0])
        wait(lambda:any(e.get('event')=='property_changed' for e in events))
        moved=trace()
        assert moved['entity']=='ground'
        dialog.coordinates[0][0].setValue(2)
        assert trace()['entity']=='cube'
        dialog.coordinates[0][0].setValue(200)
        assert trace()['entity']==''
        if os.environ.get('NODE_ENGINE_EXPECT_RAY') or first['backend']=='Vulkan ray query':
            assert first['backend']=='Vulkan ray query',first
            assert first['blas_builds']>=1 and first['tlas_builds']==1
            assert moved['blas_builds']==first['blas_builds'] and moved['tlas_updates']==1
    finally:
        w.dirty=False;w.close()
        wait(lambda:not w.runtime.active)
