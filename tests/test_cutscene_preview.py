"""Visual-only timeline compilation and native editor IPC."""
from copy import deepcopy
import os
from pathlib import Path
import shutil
import time

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtGui import QImage

from editor.core.camera import default_camera
from editor.core.cutscene import preview_ir
from editor.core.document import create_project, default_scene, empty_graph, save_json
from editor.core.registry import ROOT
from editor.ui.cutscene import CutsceneDialog
from editor.ui.main_window import MainWindow


def scene_with_cameras():
    scene = default_scene()
    actor = scene['entities'][0]
    for name, distance in [('wide', 7), ('close', 3)]:
        scene['entities'].append(dict(actor, id=name, name=name, position=[0, .8, distance],
                                      camera=default_camera()))
    actor['mesh'] = 'robot.glb'
    scene['active_camera'] = 'wide'
    return scene


def test_visual_tracks_seek_independently_and_ignore_gameplay():
    scene = scene_with_cameras()
    scene['entities'].append(dict(scene['entities'][0], id='second'))
    scene['features'] = {'3d': {'cutscene': [dict(kind='marker', time=0, name='saved')]}}
    cues = [
        dict(kind='animation', time=1, entity='second', clip='Wave', loop=False),
        dict(kind='camera', time=9, camera='wide'),
        dict(kind='camera', time=2, camera='wide'),
        dict(kind='camera', time=2, camera='close'),
        dict(kind='animation', time=1, entity='player', clip='Idle', loop=False),
        dict(kind='animation', time=2, entity='player', clip='Wave', loop=True),
        dict(kind='event', time=0, event=100000),
        dict(kind='sound', time=0, sound='bell', voice='cue', loop=False),
        dict(kind='marker', time=0, name='draft'),
        dict(kind='checkpoint', time=0, slot='draft'),
    ]
    graph = empty_graph()
    graph['nodes'] = [dict(id='unrelated', type=999999)]
    before = deepcopy((scene, graph, cues))
    ir = preview_ir(scene, graph, cues, 6.25, {'robot.glb': {'Wave': 2., 'Idle': 1.}})
    assert (scene, graph, cues) == before
    assert 'cutscene' not in ir['scene']['features']['3d']
    instructions = ir['continuations']['instructions']
    seeks = [item for item in instructions if item['type'] == 13008]
    assert {action['args'][0]['value']: action['args'][1]['value'] for action in seeks} == {
        'player': .25, 'second': 2.,
    }
    cameras = [item['args'][0]['value'] for item in instructions if item['type'] == 15003]
    assert cameras == ['close', 'wide']
    assert [item['args'][1]['value'] for item in instructions if item['op'] == 'latent'] == [2.75]
    assert len(instructions) == 7  # Two plays, two seeks, two cuts and one delay.


def test_cutscene_dialog_unavailable_preview_and_invalid_time(app, tmp_path, monkeypatch):
    project = create_project(tmp_path / 'game', 'Timeline')
    window = MainWindow(project, QSettings(str(tmp_path / 'layout.ini'), QSettings.IniFormat))
    monkeypatch.setattr(window, 'preview_executable', lambda: None)
    dialog = CutsceneDialog(window)
    try:
        assert not dialog.play_selected.isEnabled()
        dialog.play.click()
        assert 'Build Game' in dialog.status.text()
        assert dialog.play.text() == 'Play'
        dialog.add.click()
        dialog.table.item(0, 0).setText('invalid')
        dialog.play_selected.click()
        assert 'row 1' in dialog.status.text()
        assert not dialog.preview.client.active
    finally:
        dialog.reject()
        window.deleteLater()


def test_native_cutscene_preview_before_apply(app, tmp_path, monkeypatch):
    executable = Path(os.environ.get('NE_CUT_PREVIEW', ROOT / 'build/node_view.exe'))
    if not executable.is_file():
        pytest.skip('Native GPU preview required')
    project = create_project(tmp_path / 'game', 'Timeline')
    shutil.copyfile(ROOT / 'examples/animation_assets/robot.glb', project.parent / 'robot.glb')
    scene = scene_with_cameras()
    save_json(project.parent / 'scenes/main.json', scene)
    window = MainWindow(project, QSettings(str(tmp_path / 'layout.ini'), QSettings.IniFormat))
    monkeypatch.setattr(window, 'preview_executable', lambda: executable)
    dialog = CutsceneDialog(window)
    preview = dialog.preview
    client = preview.client
    messages = []
    client.message.connect(messages.append)
    before = {p: p.read_bytes() for p in project.parent.rglob('*') if p.is_file()}

    def wait(predicate):
        deadline = time.monotonic() + 15
        while not predicate():
            app.processEvents()
            assert time.monotonic() < deadline, (dialog.status.text(), preview.last_log, messages[-3:])
            time.sleep(.005)

    def snapshot():
        wait(lambda: not dialog.seek_timer.isActive() and preview.waiting is None and client.state == 'paused')
        messages.clear()
        client.send('snapshot')
        wait(lambda: any(m['event'] == 'snapshot' for m in messages))
        return next(m['state'] for m in messages if m['event'] == 'snapshot')

    def capture(name):
        path = tmp_path / f'{name}.bmp'
        messages.clear()
        client.send('capture', path=str(path))
        wait(lambda: any(m['event'] == 'capture_done' for m in messages))
        image = QImage(str(path))
        assert not image.isNull()
        return image

    try:
        wait(lambda: dialog.frame.isEnabled())
        dialog.action.setCurrentIndex(dialog.action.findData('animation'))
        dialog.add.click()
        picker = dialog.table.cellWidget(0, 3)
        picker.setCurrentIndex(picker.findData('Wave'))
        dialog.table.cellWidget(0, 4).setChecked(True)
        dialog.table.item(0, 0).setText('1')
        dialog.action.setCurrentIndex(dialog.action.findData('camera'))
        dialog.add.click()
        target = dialog.table.cellWidget(1, 2)
        target.setCurrentIndex(target.findData('close'))
        dialog.table.item(1, 0).setText('1.25')
        dialog.timeline.setValue(3500)
        dialog.frame.click()
        folder = Path(preview.folder.name)
        state = snapshot()
        assert state['scene']['active_camera'] == 'close'
        assert state['animation']['player']['time'] == pytest.approx(.5)
        close = capture('close')
        target.setCurrentIndex(target.findData('wide'))
        assert snapshot()['scene']['active_camera'] == 'wide'
        assert close != capture('same-pose-wide')
        target.setCurrentIndex(target.findData('close'))
        dialog.timeline.setValue(3000)
        assert snapshot()['animation']['player']['time'] == pytest.approx(0.)
        assert close != capture('another-pose')
        dialog.timeline.setValue(500)
        rewound = snapshot()
        assert rewound['scene']['active_camera'] == 'wide'
        assert not rewound.get('animation')
        assert close != capture('wide')
        dialog.table.setCurrentCell(0, 0)
        dialog.play_selected.click()
        wait(lambda: dialog.seconds >= 1.4)
        dialog.play.click()
        paused = snapshot()
        assert paused['scene']['active_camera'] == 'close'
        assert paused['animation']['player']['clip'] == 'Wave'
        assert paused['animation']['player']['time'] == pytest.approx(dialog.seconds - 1, abs=.034)
        assert not preview.timer.isActive()
        assert not window.runtime.active
        assert not any(m['event'] == 'node_error' for m in messages)
        dialog.reject()
        assert not client.active and not folder.exists()
        assert window.scene == scene
        assert before == {p: p.read_bytes() for p in project.parent.rglob('*') if p.is_file()}
    finally:
        if client.active:
            dialog.reject()
        window.deleteLater()
