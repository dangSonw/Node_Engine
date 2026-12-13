import json
from copy import deepcopy

import pytest
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication, QDialog

from editor.core.app_starters import create_starter_project
from editor.core.document import load_project
from editor.core.primitives import store_mesh
from editor.core.profile_mesh import profile_mesh, profile_settings
from editor.core.scene import create_entity, duplicate_entity, entity
from editor.ui.main_window import MainWindow
from editor.ui.procedural_mesh import ProfileDialog


OUTLINE = [[0, 0], [0, 1], [1, 0], [0, 0]]
SECTION = [[0.45, -1], [0.7, 0], [0.3, 1]]


@pytest.mark.parametrize('mode,profile,path', [
    ('Extrude', OUTLINE, [[0, 0, 0], [1, 3, 0]]),
    ('Sweep', OUTLINE, [[0, 0, 0], [1, 3, 0], [2, 4, 2]]),
    ('Revolve', SECTION, []),
])
def test_profile_dialog_restores_original_inputs(app, tmp_path, mode, profile, path):
    inputs = mode, profile, path, 17
    original = store_mesh(tmp_path, 'procedural', mode.lower(), profile_mesh(*inputs))
    settings = profile_settings(tmp_path, original)
    assert settings == inputs
    dialog = ProfileDialog(tmp_path, None, settings=settings)
    try:
        assert dialog.mode.currentText() == mode
        assert dialog.detail.value() == 17
        assert dialog.path.isEnabled() == (mode != 'Revolve')
        assert dialog.detail.isEnabled() == (mode != 'Extrude')
        dialog.mode.setCurrentText('Sweep' if mode == 'Extrude' else 'Extrude')
        dialog.mode.setCurrentText(mode)
        assert json.loads(dialog.profile.toPlainText()) == profile
        assert json.loads(dialog.path.toPlainText()) == path
        dialog.bake()
        assert dialog.result() == QDialog.Accepted
        assert dialog.relative == original
    finally:
        dialog.deleteLater()


@pytest.mark.parametrize('invalid', [
    {'generator': 'Another tool'},
    {'extras': []},
    {'extras': {'operation': 'Terrain', 'detail': 8}},
    {'extras': {'operation': 'Revolve', 'profile': SECTION, 'path': [], 'detail': True}},
    {'extras': {'operation': 'Revolve', 'profile': SECTION, 'path': 'bad', 'detail': 8}},
    {'extras': {'operation': 'Revolve', 'profile': [[1, 0], [10**500, 1]], 'detail': 8}},
    {'extras': {'operation': 'Extrude', 'profile': OUTLINE, 'path': [[0, 0, 0]], 'detail': 8}},
])
def test_reject_invalid_profile_metadata(tmp_path, invalid):
    model = profile_mesh('Revolve', SECTION, [])
    model['asset'].update(invalid)
    relative = store_mesh(tmp_path, 'procedural', 'revolve', model)
    with pytest.raises(ValueError):
        profile_settings(tmp_path, relative)


def test_reject_profile_outside_project(tmp_path):
    relative = store_mesh(tmp_path, 'procedural', 'revolve', profile_mesh('Revolve', SECTION, []))
    with pytest.raises(ValueError):
        profile_settings(tmp_path / 'nested', 'assets/procedural/../../../' + relative)
    with pytest.raises(ValueError):
        profile_settings(tmp_path, str(tmp_path / relative))


def test_edit_refuses_to_overwrite_modified_destination(app, tmp_path):
    inputs = 'Revolve', SECTION, [], 20
    relative = store_mesh(tmp_path, 'procedural', 'revolve', profile_mesh(*inputs))
    destination = tmp_path / relative
    destination.write_text('Edited externally', encoding='utf-8')
    dialog = ProfileDialog(tmp_path, None, settings=('Revolve', SECTION, [], 12))
    try:
        dialog.detail.setValue(20)
        dialog.bake()
        assert dialog.relative is None and dialog.error.text()
        assert destination.read_text('utf-8') == 'Edited externally'
    finally:
        dialog.deleteLater()


def test_edit_one_shared_profile_undo_redo_and_reload(app, tmp_path):
    project = create_starter_project(tmp_path / 'Workshop', 'Workshop', 'sandbox')
    root = project.parent
    window = MainWindow(project, QSettings(str(tmp_path / 'user.ini'), QSettings.IniFormat))
    try:
        original = store_mesh(root, 'procedural', 'revolve', profile_mesh('Revolve', SECTION, [], 13))
        data = (root / original).read_bytes()
        scene, target = create_entity(window.scene, 'Vase', original)
        entity(scene, target).update(position=[1, 2, 3], rotation=[10, 20, 30], scale=[2, 1, 4])
        before, other = duplicate_entity(scene, target)
        window.push_scene('Add shared profiles', before, target)
        stack = window.adapter.graph.undo_stack()
        index = stack.index()

        QTimer.singleShot(0, lambda: QApplication.activeModalWidget().reject())
        assert window.actions['Edit Selected Profile…'].isEnabled()
        window.actions['Edit Selected Profile…'].trigger()
        assert stack.index() == index and window.scene == before

        def revise():
            dialog = QApplication.activeModalWidget()
            dialog.detail.setValue(25)
            dialog.bake()
            if dialog.isVisible():
                dialog.reject()

        QTimer.singleShot(0, revise)
        window.actions['Edit Selected Profile…'].trigger()
        updated = entity(window.scene, target)['mesh']
        assert updated != original and entity(window.scene, other)['mesh'] == original
        assert (root / original).read_bytes() == data
        assert profile_settings(root, updated) == ('Revolve', SECTION, [], 25)
        after = deepcopy(before)
        entity(after, target)['mesh'] = updated
        assert window.scene == after and stack.index() == index + 1
        window.actions['Undo'].trigger()
        assert window.scene == before and window.selected_entity_id() == target
        window.actions['Redo'].trigger()
        assert window.scene == after and window.selected_entity_id() == target
        assert window.save_project()
        persisted = load_project(project)[2]
        assert entity(persisted, target) == entity(after, target)
        assert entity(persisted, other) == entity(before, other)
    finally:
        window.dirty = False
        window.close()
