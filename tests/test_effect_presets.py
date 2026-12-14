from copy import deepcopy
import shutil

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QDialog, QWidget

from editor.core.compiler import compile_graph
from editor.core.document import load_project
from editor.core.registry import ROOT
from editor.ui.effects import EffectsDialog, EmitterProfileDialog, EMITTER_PRESETS
from editor.ui.main_window import MainWindow


@pytest.fixture
def host(app):
    widget = QWidget()
    widget.scene = {'entities': [{'id': 'source'}]}
    yield widget
    widget.deleteLater()


@pytest.mark.parametrize('name', EMITTER_PRESETS)
def test_emitter_preset_edit_and_switch(host, name):
    dialog = EffectsDialog(host)
    assert not dialog.preset.isEnabled()
    dialog.add_effect()
    assert dialog.seed.value() == 42
    assert (dialog.seed.minimum(), dialog.seed.maximum()) == (0, 1_000_000)
    dialog.seed.setValue(0)
    dialog.preset.setCurrentText(name)
    effect = dialog.result_scene()['features']['3d']['effects'][0]
    assert effect['seed'] == 0
    assert effect['entity'] == 'source'
    assert all(effect[key] == value for key, value in EMITTER_PRESETS[name].items())
    dialog.add_effect()
    assert dialog.seed.value() == 42
    dialog.kind.setCurrentIndex(dialog.kind.findData('trail'))
    assert not dialog.preset.isEnabled() and not dialog.seed.isEnabled()
    dialog.index.setCurrentIndex(0)
    assert dialog.preset.currentText() == name
    assert dialog.seed.value() == 0
    dialog.fields['rate'][0].setValue(23)
    assert dialog.preset.currentText() == 'Custom'
    assert dialog.result_scene()['features']['3d']['effects'][0]['rate'] == 23
    dialog.reject()
    assert 'features' not in host.scene


def test_legacy_effects_keep_unedited_data(host):
    emitter = dict(id='first', entity='source', kind='emitter', radius=.123456,
                   color=[.13333, .5, .812345], density=.1753, extra='keep')
    fog = dict(id='second', entity='removed', kind='fog', density=.683456)
    host.scene['features'] = {'3d': {'effects': [emitter, fog]}}
    dialog = EffectsDialog(host)
    dialog.index.setCurrentIndex(1)
    dialog.index.setCurrentIndex(0)
    assert dialog.result_scene() == host.scene
    dialog.rgb[1].setValue(.9)
    updated = dialog.result_scene()['features']['3d']['effects']
    assert updated == [dict(emitter, color=[.13333, .9, .812345]), fog]
    dialog.preset.setCurrentText('Smoke')
    updated = dialog.result_scene()['features']['3d']['effects']
    assert updated == [{**emitter, **EMITTER_PRESETS['Smoke']}, fog]


def test_emitter_profile_updates_only_on_valid_input(host):
    dialog = EffectsDialog(host)
    dialog.add_effect()
    profile = EmitterProfileDialog(dialog, dialog.entries[0])
    profile.burst.setValue(64)
    profile.inputs['acceleration'].setText('1, 0, -2')
    profile.inputs['bounce'].setText('.35')
    profile.inputs['opacity_curve'].setText('0, 1, 0.1, 0')
    profile.accept()
    assert 'floor_y' in profile.error.text()
    assert 'burst' not in dialog.entries[0]
    profile.inputs['floor_y'].setText('-1')
    profile.accept()
    assert profile.result() == QDialog.Accepted
    effect = dialog.result_scene()['features']['3d']['effects'][0]
    assert effect['burst'] == 64 and effect['bounce'] == .35
    assert effect['acceleration'] == [1, 0, -2]
    assert effect['opacity_curve'] == [0, 1, .1, 0]
    assert 'size_curve' not in effect
    again = EmitterProfileDialog(dialog, dialog.entries[0])
    again.inputs['floor_y'].clear()
    again.accept()
    assert 'floor_y' not in dialog.entries[0] and 'bounce' not in dialog.entries[0]
    dialog.kind.setCurrentIndex(dialog.kind.findData('trail'))
    assert not dialog.profile.isEnabled()
    dialog.reject()
    assert 'features' not in host.scene


def test_scene_effects_menu_undo_save_and_reopen(app, tmp_path, monkeypatch):
    folder = tmp_path / 'FX'
    shutil.copytree(ROOT / 'examples/AndroidPhysicsCube', folder,
                    ignore=shutil.ignore_patterns('dist', 'build', 'generated'))
    path = folder / 'AndroidPhysicsCube.nen'
    window = MainWindow(path, QSettings(str(tmp_path / 'settings.ini'), QSettings.IniFormat))

    def edit(dialog):
        dialog.add_effect()
        dialog.anchor.setCurrentIndex(dialog.anchor.findData('cube'))
        dialog.preset.setCurrentText('Sparks')
        dialog.seed.setValue(1_000_000)
        return QDialog.Accepted

    monkeypatch.setattr(EffectsDialog, 'exec', edit)
    try:
        before = deepcopy(window.scene)
        window.edit_effects()
        stack = window.adapter.graph.undo_stack()
        stack.undo()
        assert window.scene == before
        stack.redo()
        assert window.save_project()
    finally:
        window.dirty = False
        window.close()

    _, graph, scene = load_project(path)
    effect = scene['features']['3d']['effects'][0]
    assert effect['entity'] == 'cube'
    assert effect['seed'] == 1_000_000 and type(effect['seed']) is int
    assert 'preset' not in effect
    assert compile_graph(graph, scene)['scene']['features']['3d']['effects'] == [effect]
    reopened = QWidget()
    reopened.scene = scene
    dialog = EffectsDialog(reopened)
    assert dialog.preset.currentText() == 'Sparks'
    assert dialog.seed.value() == 1_000_000
    assert dialog.result_scene() == scene
    reopened.deleteLater()
