from copy import deepcopy
import json
import shutil
import time

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QDialog

from editor.core.audio import new_asset
from editor.core.builder import GraphBuilder
from editor.core.camera import default_camera
from editor.core.compiler import compile_graph
from editor.core.document import create_project, default_scene, empty_graph, save_json
from editor.core.events import new_event
from editor.core.projects import compile_project
from editor.core.registry import ROOT
from editor.ui.cutscene import CutsceneDialog
from editor.ui.main_window import MainWindow
from tests.test_native import native
from tools.create_audio_demo import tone


def prepare_scene(root):
    scene = default_scene()
    mesh = 'assets/models/robot.glb'
    (root / 'assets/models').mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / 'examples/animation_assets/robot.glb', root / mesh)
    tone(root / 'assets/tone.wav')
    scene['entities'][0].update(mesh=mesh, camera=default_camera())
    scene['audio_assets'] = [dict(new_asset('assets/tone.wav'), id='bell')]
    return scene


def test_editor_menu_undo_save_and_static_view(app, tmp_path, monkeypatch):
    path = create_project(tmp_path / 'game', 'Timeline')
    scene = prepare_scene(path.parent)
    save_json(path.parent / 'scenes/main.json', scene)
    graph = empty_graph()
    graph['event_definitions'] = [new_event('Greet')]
    save_json(path.parent / 'graphs/gameplay.json', graph)
    window = MainWindow(path, QSettings(str(tmp_path / 'layout.ini'), QSettings.IniFormat))

    def edit(dialog):
        deadline = time.monotonic() + 5
        while dialog.timer.isActive() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        assert dialog.ok.isEnabled()
        for kind in ('camera', 'animation', 'sound', 'stop_sound', 'marker', 'event'):
            dialog.action.setCurrentIndex(dialog.action.findData(kind))
            dialog.add.click()
        table = dialog.table
        picker = table.cellWidget(1, 3)
        picker.setCurrentIndex(picker.findData('Wave'))
        table.cellWidget(1, 4).setChecked(True)
        table.item(2, 0).setText('0.1')
        dialog.accept()
        assert not dialog.result() and 'before stopping' in dialog.status.text()
        table.setCurrentCell(3, 0)
        dialog.timeline.setValue(1000)
        dialog.move.click()
        assert float(table.item(3, 0).text()) == 1
        table.item(4, 0).setText('nan')
        dialog.accept()
        assert not dialog.result() and 'finite' in dialog.status.text()
        table.item(4, 0).setText('0')
        table.item(4, 3).setText('Beat')
        table.setCurrentCell(5, 0)
        dialog.up.click()
        dialog.action.setCurrentIndex(dialog.action.findData('checkpoint'))
        dialog.add.click()
        table.item(6, 3).setText('Bến tàu')
        dialog.accept()
        assert dialog.result() == QDialog.Accepted, dialog.status.text()
        return dialog.result()

    try:
        monkeypatch.setattr(CutsceneDialog, 'exec', edit)
        window.actions['Cutscene Timeline…'].trigger()
        expected = deepcopy(window.scene)
        cues = expected['features']['3d']['cutscene']
        assert [c['kind'] for c in cues] == ['camera', 'animation', 'event', 'marker', 'sound', 'stop_sound', 'checkpoint']
        assert cues[6] == dict(kind='checkpoint', time=1, slot='Bến tàu')
        assert cues[1] == dict(time=0, kind='animation', entity='player', clip='Wave', loop=True)
        assert cues[2]['event'] == graph['event_definitions'][0]['id']
        assert cues[3]['name'] == 'Beat'
        assert not window.edit_scene_ir()['scenes']['main']['events'].get('scene_loaded')
        assert compile_project(window.snapshot_project())['scenes']['main']['events']['scene_loaded']
        window.actions['Undo'].trigger()
        assert window.scene == scene
        window.actions['Redo'].trigger()
        assert window.save_project() and window.open_project(path)
        assert window.scene == expected
        dialog = CutsceneDialog(window)
        assert dialog.table.item(6, 3).text() == 'Bến tàu'
        dialog.table.setCurrentCell(0, 0)
        dialog.remove.click()
        assert dialog.table.rowCount() == 6
        dialog.reject()
        assert window.scene == expected
    finally:
        window.deleteLater()


@pytest.mark.parametrize('cue', [
    dict(kind='marker', name='x', time=-1),
    dict(kind='marker', name='x', time=True),
    dict(kind='camera', camera='player', time=0),
    dict(kind='animation', entity='player', clip='Wave', loop=False, time=0),
    dict(kind='sound', sound='missing', loop=True, voice='v', time=0),
    dict(kind='event', event=100000, time=0),
])
def test_invalid_cue_rejected_by_compiler(cue):
    scene = default_scene()
    scene['features'] = {'3d': {'cutscene': [cue]}}
    with pytest.raises(ValueError, match='Cutscene row 1'):
        compile_graph(empty_graph(), scene)


def test_timed_cues_with_existing_graph(native, tmp_path):
    scene = prepare_scene(tmp_path)
    event = new_event('Greet')
    graph = GraphBuilder(event_definitions=[event])
    graph.add('cutscene_000', 'On Greet')
    graph.add('log', 'Print Log', Message='greeted')
    graph.connect('cutscene_000', 'Out', 'log', 'In')
    scene['features'] = {'3d': {'cutscene': [
        dict(kind='stop_sound', time=.05, voice='main'),
        dict(kind='camera', time=0, camera='player'),
        dict(kind='sound', time=.01, sound='bell', voice='main', loop=True),
        dict(kind='animation', time=.02, entity='player', clip='Wave', loop=True),
        dict(kind='event', time=.03, event=event['id']),
        dict(kind='marker', time=.02, name='first'),
        dict(kind='marker', time=.02, name='second'),
    ]}}
    before = deepcopy((graph.graph, scene))
    program = graph.compile(scene)
    assert (graph.graph, scene) == before
    assert len(program['events']['scene_loaded']) == 5
    assert 'cutscene' not in program['scene']['features']['3d']
    for frame in (1, 3):
        preview, game = native(program=program, frames=frame, extra=['--project-root', str(tmp_path)])
        assert preview.returncode == game.returncode == 0, preview.stderr + game.stderr
        state = json.loads(preview.stdout)
        assert state == json.loads(game.stdout)
        assert state['scene']['active_camera'] == 'player'
        assert state['audio']['voices']['main']['playing'] == (frame == 1)
        assert state['logs'] == ([] if frame == 1 else ['first', 'second', 'greeted'])
        if frame == 3:
            assert state['animation']['player']['clip'] == 'Wave'
