from copy import deepcopy

import pytest
from PySide6.QtCore import QPersistentModelIndex, QSettings, Qt

from editor.core.document import create_project, save_json
from editor.core.scene import entity, set_entity_property
from editor.ui.main_window import MainWindow
from tests.test_entities import make_scene


@pytest.fixture
def window(app, tmp_path):
    path = create_project(tmp_path / 'History', 'History')
    save_json(path.parent / 'scenes/main.json', make_scene())
    editor = MainWindow(path, QSettings(str(tmp_path / 'settings.ini'), QSettings.IniFormat))
    editor.editing_scene = True
    try:
        yield editor
    finally:
        editor.editing_scene = False
        editor.dirty = False
        editor.close()
        editor.deleteLater()


def test_viewport_pick_move_and_undo_reuse_rows(window):
    tree = window.hierarchy
    player = tree.topLevelItem(0).child(0)
    index = QPersistentModelIndex(tree.indexFromItem(player))
    assert index.data(Qt.UserRole) == 'player'
    player.setExpanded(False)
    window.runtime_message(dict(event='entity_picked', entity='player'))
    assert window.selected_entity_ids() == ['player']
    assert index.isValid() and not player.isExpanded()
    window.runtime_message(dict(event='gizmo_changed', entity='player', property='position', value=[5, 4, 3]))
    assert window.dirty and entity(window.scene, 'player')['position'] == [5, 4, 3]
    window.actions['Undo'].trigger()
    assert not window.dirty and index.isValid() and not player.isExpanded()
    window.actions['Redo'].trigger()
    assert window.dirty and index.isValid() and not player.isExpanded()
    window.runtime_message(dict(event='entity_picked', entity='grandchild'))
    assert window.selected_entity_ids() == ['grandchild']
    assert player.isExpanded()
    window.runtime_message(dict(event='entity_picked', entity='removed'))
    assert window.selected_entity_ids() == [] and tree.currentItem() is None


def test_snapshots_are_independent_and_undo_branch_tracks_current_document(window):
    initial = deepcopy(window.scene)
    stack = window.adapter.graph.undo_stack()
    window.refresh_hierarchy(('child', 'grandchild'))
    changed = set_entity_property(initial, 'child', 'name', 'Đèn')
    window.push_scene('Rename', changed, 'child')
    changed['entities'].clear()
    assert entity(window.scene, 'child')['name'] == 'Đèn'
    window.commit_entity_property('child', 'layer', 5)
    assert stack.command(1).before is stack.command(0).after
    stack.undo()
    assert 'Layer: 0' in window.hierarchy.currentItem().toolTip(0)
    # Editing the live document must not mutate either stored snapshot.
    entity(window.scene, 'child')['position'][0] = 21
    window.commit_entity_property('child', 'layer', 7)
    assert not stack.canRedo()
    stack.undo()
    assert entity(window.scene, 'child')['position'][0] == 21
    stack.undo()
    assert window.scene == initial and not window.dirty
    assert set(window.selected_entity_ids()) == {'child', 'grandchild'}
    stack.redo()
    assert entity(window.scene, 'child')['name'] == 'Đèn'
    assert entity(window.scene, 'child')['position'] == entity(initial, 'child')['position']


def test_metrics_update_the_display_without_recomputing_actions(window, monkeypatch):
    calls = []
    monkeypatch.setattr(window, 'refresh_actions', lambda: calls.append(True))
    window.runtime_message(dict(event='metrics', frame=23, frame_ms=16.67, entities=3))
    assert 'Frame 23' in window.metrics.text() and not calls
    window.runtime_message(dict(event='state', state='paused'))
    assert len(calls) == 1
