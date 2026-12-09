import subprocess
import pytest

import numpy as np
from PySide6.QtCore import QSettings

from editor.core.app_starters import create_starter_project
from editor.core.codegen import export
from editor.core.compiler import compile_graph
from editor.core.document import load_project
from editor.core.registry import ROOT
from editor.ui.main_window import MainWindow
from editor.ui.post_processing import PostProcessDialog
from tests.test_environment import pixels


@pytest.mark.skipif(not (ROOT/'build/node_view.exe').is_file(), reason='Windows GPU preview required')
def test_hdr_pipeline_and_editor(app, tmp_path):
    path = create_starter_project(tmp_path / 'HDR', 'HDR', 'sandbox')
    window = MainWindow(path, QSettings(str(tmp_path/'editor.ini'), QSettings.IniFormat))
    try:
        dialog = PostProcessDialog(window)
        dialog.enabled.setChecked(True)
        window.push_scene('Edit post processing', dialog.result_scene())
        assert window.save_project()
    finally:
        window.dirty = False
        window.close()
    _, graph, scene = load_project(path)
    features = scene['features']['3d']
    features['pbr'] = {'emission': [3, .4, .02]}
    settings = features['post_process']
    assert settings['enabled']

    def frame(name, **options):
        settings.update(options)
        out = tmp_path / name
        export(compile_graph(graph, scene), out)
        image = out / 'frame.bmp'
        subprocess.run([ROOT/'build/node_view.exe', '--ir', out/'game.ir.json',
                        '--project-root', path.parent, '--frames', '3', '--capture', image],
                       check=True, capture_output=True, timeout=40)
        return pixels(image)
    linear = frame('bright', exposure=0, bloom=0, fxaa=False)
    dark = frame('dark', exposure=-3)
    glow = frame('glow', exposure=-3, bloom=3)
    mono = frame('mono', saturation=0)
    aa = frame('aa', saturation=1, fxaa=True)
    assert np.abs(dark - linear).max() > 40
    assert np.count_nonzero(np.abs(glow-dark).max(axis=2)>4)>200
    assert np.max(np.ptp(mono,axis=2)) <= 1
    assert np.count_nonzero(np.abs(aa-glow).max(axis=2)>1)>10


@pytest.mark.skipif(not (ROOT/'build/node_view.exe').is_file(), reason='Windows GPU preview required')
def test_hdr_debugger_preserves_radiance_above_one(app,tmp_path):
    import time
    path=create_starter_project(tmp_path/'Samples','Samples','sandbox')
    w=MainWindow(path,QSettings(str(tmp_path/'session.ini'),QSettings.IniFormat))
    events=[]
    w.runtime.message.connect(events.append)
    def wait(predicate):
        deadline=time.monotonic()+25
        while time.monotonic()<deadline:
            app.processEvents()
            if predicate(): return
            time.sleep(.015)
        pytest.fail(w.console.toPlainText()[-500:])
    try:
        dialog=PostProcessDialog(w)
        dialog.enabled.setChecked(True)
        scene=dialog.result_scene()
        scene['features']['3d']['pbr']={'emission':[3,.4,.02]}
        w.push_scene('HDR test',scene)
        w.open_scene_view()
        wait(lambda:any(m.get('event')=='metrics' for m in events))
        w.runtime.send('capture_passes',directory=str(tmp_path))
        wait(lambda:any(m.get('event')=='frame_passes' for m in events))
        frame=next(m for m in events if m.get('event')=='frame_passes')
        assert frame['hdr']
        hdr=np.fromfile(tmp_path/'scene.rgba16f','<f2').reshape(frame['scene_height'],frame['scene_width'],4)
        assert np.isfinite(hdr).all() and hdr[:,:,0].max()>=3
        assert pixels(tmp_path/'output.bmp').max()>100
    finally:
        w.dirty=False
        w.close()
        wait(lambda:not w.runtime.active)
