from copy import deepcopy
import base64
import json
import shutil
import struct
from threading import Event
import time

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QDialog, QWidget

from editor.core.animation_clips import project_clips
from editor.core.registry import ROOT
from editor.core.document import create_project, default_scene, save_json
from editor.ui.animation_notifies import AnimationNotifiesDialog
from editor.ui.main_window import MainWindow


def add_notify(dialog, clip, time, name):
    dialog.add.click()
    row = dialog.table.currentRow()
    for column, value in enumerate((clip, time, name)):
        dialog.table.item(row, column).setText(value)


def wait_for_clips(app, dialog):
    deadline = time.monotonic() + 5
    while dialog.timer.isActive() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.01)
    assert not dialog.timer.isActive() and dialog.ok.isEnabled()


@pytest.mark.parametrize('embedded', [False, True])
def test_clip_index_uses_referenced_channel_keys_and_native_names(tmp_path, embedded):
    samples = struct.pack('<6f', 0., 42., .5, 42., 1.25, 42.)
    uri = 'data:application/octet-stream;base64,' + base64.b64encode(samples).decode() if embedded else 'keys.bin'
    (tmp_path / 'keys.bin').write_bytes(samples)
    animation = {'samplers': [{'input': 0}, {'input': 1}], 'channels': [{'sampler': 0}]}
    doc = {
        'asset': {'version': '2.0'},
        'buffers': [{'uri': uri, 'byteLength': len(samples)}],
        'bufferViews': [{'buffer': 0, 'byteLength': len(samples), 'byteStride': 8}],
        'accessors': [{'type': 'SCALAR', 'componentType': 5126, 'count': 3, 'bufferView': 0, 'max': [99]}],
        'animations': [dict(animation, name='Wave'), dict(animation, name='Wave'), animation],
    }
    (tmp_path / 'clips.gltf').write_text(json.dumps(doc))
    (tmp_path / 'broken.glb').write_bytes(b'broken')
    clips, failures = project_clips(tmp_path, ['broken.glb', 'clips.gltf'], Event())
    assert len(failures) == 1 and 'broken.glb' in failures[0]
    assert [(c.name, c.duration) for c in clips] == [('Wave', 1.25), ('Wave (2)', 1.25), ('Animation 3', 1.25)]


def test_timeline_states_undo_and_duration_checks(app, tmp_path):
    path = create_project(tmp_path / 'game', 'Clip events')
    shutil.copyfile(ROOT / 'examples/animation_assets/robot.glb', path.parent / 'assets/models/robot.glb')
    scene = default_scene()
    scene['entities'][0]['mesh'] = 'assets/models/robot.glb'
    scene['features'] = {'3d': {'animation': {
        'states': {'idle': 'Idle'},
        'notifies': [dict(clip='Missing', time=55., name='legacy')],
    }}}
    save_json(path.parent / 'scenes/main.json', scene)
    window = MainWindow(path, QSettings(str(tmp_path / 'layout.ini'), QSettings.IniFormat))
    dialog = AnimationNotifiesDialog(window)
    try:
        dialog.show()
        wait_for_clips(app, dialog)
        assert 'Missing' in dialog.status.text()
        assert dialog.durations == {'Idle': 2., 'Wave': 2., 'Walk': 1.}
        assert dialog.clips.count() == 3
        dialog.clips.setCurrentIndex(1)
        dialog.timeline.setValue(2500)
        dialog.add.click()
        dialog.table.item(1, 2).setText('greet')
        assert dialog.table.item(1, 1).text() == '0.5'
        assert dialog.timeline.markers == [2500]
        app.processEvents()
        dialog.table.item(1, 0).setText('wave')
        dialog.accept()
        assert not dialog.result() and 'Unknown clip' in dialog.error.text()
        dialog.table.item(1, 0).setText('Wave')
        dialog.table.item(1, 1).setText('2.01')
        dialog.accept()
        assert not dialog.result() and 'duration' in dialog.error.text()
        dialog.timeline.setValue(7500)
        dialog.move_notify.click()
        assert dialog.table.item(1, 1).text() == '1.5'
        dialog.tabs.setCurrentIndex(1)
        dialog.add_state.click()
        dialog.states.item(1, 0).setText('idle')
        dialog.accept()
        assert not dialog.result() and 'unique' in dialog.error.text()
        dialog.states.item(1, 0).setText('run')
        dialog.clips.setCurrentIndex(2)
        dialog.assign_state.click()
        dialog.states.item(1, 2).setCheckState(Qt.Unchecked)
        dialog.states.item(1, 3).setText('101')
        dialog.accept()
        assert not dialog.result() and 'speed' in dialog.error.text()
        dialog.states.item(1, 3).setText('1.25')
        dialog.accept()
        assert dialog.result() == QDialog.Accepted, dialog.error.text()
        expected = deepcopy(scene)
        animation = expected['features']['3d']['animation']
        animation['states']['run'] = dict(clip='Walk', loop=False, speed=1.25)
        animation['notifies'].append(dict(clip='Wave', time=1.5, name='greet'))
        assert window.scene == scene
        window.push_scene('Edit animation notifies', dialog.result_scene())
        assert window.scene == expected
        window.actions['Undo'].trigger()
        assert window.scene == scene
        window.actions['Redo'].trigger()
        assert window.save_project() and window.open_project(path)
        assert window.scene == expected
    finally:
        dialog.close()
        window.deleteLater()


def test_old_scene_stays_identical_when_empty_or_cancelled(app):
    window = QWidget()
    window.scene = default_scene()
    dialog = AnimationNotifiesDialog(window)
    assert not dialog.remove.isEnabled()
    add_notify(dialog, 'Walk', '0.2', 'step')
    dialog.remove.click()
    assert dialog.table.rowCount() == 0
    dialog.accept()
    assert dialog.result_scene() == default_scene()

    dialog = AnimationNotifiesDialog(window)
    add_notify(dialog, 'Idle', '0', 'start')
    dialog.reject()
    assert window.scene == default_scene()


def test_empty_project_requires_intent_for_missing_clip(app, tmp_path):
    window = QWidget()
    window.project_path = create_project(tmp_path / 'empty', 'No clip yet')
    window.scene = default_scene()
    dialog = AnimationNotifiesDialog(window)
    add_notify(dialog, 'Absent', '9999', 'late')
    dialog.accept()
    assert not dialog.result() and 'Unknown clip' in dialog.error.text()
    dialog.unresolved.setChecked(True)
    dialog.accept()
    assert dialog.result() == QDialog.Accepted
    assert dialog.result_scene()['features']['3d']['animation']['notifies'][0]['clip'] == 'Absent'


@pytest.mark.parametrize('column,invalid', [
    (0, '   '), (0, 'a\tb'), (2, ''), (2, 'é' * 257),
    (1, ''), (1, '-1'), (1, 'nan'), (1, '1e999'), (1, 'abc'),
])
def test_invalid_row_can_be_fixed_without_losing_edits(app, column, invalid):
    window = QWidget()
    window.scene = default_scene()
    dialog = AnimationNotifiesDialog(window)
    add_notify(dialog, 'Walk', '.25', 'step')
    add_notify(dialog, 'Walk', '.75', 'step')
    cell = dialog.table.item(1, column)
    cell.setText(invalid)
    dialog.accept()
    assert not dialog.result() and 'Row 2' in dialog.error.text()
    assert dialog.table.currentItem() == cell
    assert window.scene == default_scene()
    cell.setText(('Walk', '.75', 'step')[column])
    dialog.accept()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.result_scene()['features']['3d']['animation']['notifies'] == [
        {'clip': 'Walk', 'time': .25, 'name': 'step'},
        {'clip': 'Walk', 'time': .75, 'name': 'step'},
    ]


def test_remove_all_at_scene_limit_keeps_states(app):
    window = QWidget()
    window.scene = default_scene()
    entry = {'clip': 'Walk', 'time': 0, 'name': 'step'}
    window.scene['features'] = {'3d': {'animation': {
        'states': {'move': 'Walk'}, 'notifies': [entry] * 4096,
    }}}
    dialog = AnimationNotifiesDialog(window)
    assert not dialog.add.isEnabled()
    dialog.table.selectRow(0)
    dialog.remove.click()
    assert dialog.add.isEnabled()
    assert dialog.table.rowCount() == 4095
    dialog.table.selectAll()
    dialog.remove.click()
    dialog.accept()
    assert dialog.result_scene()['features']['3d']['animation'] == {
        'states': {'move': 'Walk'}, 'notifies': [],
    }


def test_notify_edit_one_undo_and_project_round_trip(app, tmp_path):
    path = create_project(tmp_path / 'game', 'Notifies')
    scene = default_scene()
    scene['features'] = {'3d': {'lights': [], 'animation': {
        'states': {'move': {'clip': 'Walk', 'loop': True, 'speed': 1.25}},
        'notifies': [
            {'clip': ' Walk ', 'time': 0.123456789123456, 'name': 'first'},
            {'clip': 'Walk', 'time': .75, 'name': 'second'},
        ],
    }}}
    save_json(path.parent / 'scenes/main.json', scene)
    window = MainWindow(path, QSettings(str(tmp_path / 'layout.ini'), QSettings.IniFormat))
    try:
        before = deepcopy(window.scene)
        dialog = AnimationNotifiesDialog(window)
        dialog.table.item(0, 2).setText('bước')
        dialog.table.selectRow(1)
        dialog.remove.click()
        add_notify(dialog, 'Wave', '0.25', 'wave')
        dialog.accept()
        assert window.scene == before
        window.push_scene('Edit animation notifies', dialog.result_scene(), window.selected_entity_id())
        expected = deepcopy(before)
        expected['features']['3d']['animation']['notifies'] = [
            {'clip': ' Walk ', 'time': 0.123456789123456, 'name': 'bước'},
            {'clip': 'Wave', 'time': .25, 'name': 'wave'},
        ]
        assert window.scene == expected
        window.actions['Undo'].trigger()
        assert window.scene == before
        window.actions['Redo'].trigger()
        assert window.scene == expected
        assert window.save_project() and window.open_project(path)
        assert window.scene == expected
    finally:
        window.deleteLater()
