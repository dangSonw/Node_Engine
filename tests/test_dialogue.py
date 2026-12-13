from copy import deepcopy
import json
import subprocess

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QInputDialog

from editor.core.builder import GraphBuilder
from editor.core.codegen import CppEmitter
from editor.core.compiler import compile_graph
from editor.core.dialogue import starter, with_dialogue
from editor.core.document import create_project, default_scene, empty_graph, load_project, save_json
from editor.core.registry import ROOT
from editor.ui.dialogue import DialogueDialog
from editor.ui.main_window import MainWindow


def test_dialogue_undo_save_and_reopen(app, tmp_path, monkeypatch):
    path = create_project(tmp_path / 'game', 'Ferry')
    window = MainWindow(path, QSettings(str(tmp_path / 'layout.ini'), QSettings.IniFormat))
    try:
        before = deepcopy(window.scene)
        graph = window.adapter.document()
        draft = DialogueDialog(window)
        draft.text.setText('Discard')
        draft.reject()
        assert window.scene == before

        def edit(dialog):
            dialog.show()
            dialog.text.clear()
            dialog.accept()
            assert not dialog.result() and 'text' in dialog.error.text()
            dialog.text.setText('All aboard?')
            dialog.listing.setCurrentRow(1)
            dialog.rename.click()
            dialog.listing.setCurrentRow(0)
            assert dialog.choices.cellWidget(0, 2).currentData() == 'port'
            dialog.add_choice.click()
            dialog.remove_choice.click()
            dialog.accept()
            return dialog.result()

        monkeypatch.setattr(QInputDialog, 'getText', lambda *args, **kwargs: ('port', True))
        monkeypatch.setattr(DialogueDialog, 'exec', edit)
        window.actions['Dialogue…'].trigger()
        after = deepcopy(window.scene)
        story = after['features']['gameplay']['dialogue']
        assert story['lines'][0]['text'] == 'All aboard?'
        assert story['lines'][0]['choices'][0]['target'] == 'port'
        assert after['variables']['dialogue_line'] == {'type': 'string', 'value': ''}
        stack = window.adapter.graph.undo_stack()
        stack.undo()
        assert window.scene == before
        stack.redo()
        assert window.scene == after
        assert window.save_project()
        _, saved_graph, saved_scene = load_project(path)
        assert saved_scene['features']['gameplay']['dialogue'] == story
        assert saved_graph == graph
        preview = window.edit_scene_ir()['scenes'][window.scene_id]
        assert not preview['events'].get('ui')
        dialog = DialogueDialog(window)
        dialog.delete.setChecked(True)
        removed = dialog.result_scene()
        assert 'dialogue' not in removed['features']['gameplay']
        assert 'dialogue_line' in removed['variables']
    finally:
        window.dirty = False
        window.close()


def test_dialogue_rejects_incomplete_routes():
    scene = default_scene()
    story = starter(scene)
    first = story['lines'][0]['choices'][0]
    first['target'] = 'lost'
    with pytest.raises(ValueError, match='missing line'):
        with_dialogue(scene, story)
    first['target'] = 'village'
    with pytest.raises(ValueError, match='Unreachable lines: island'):
        with_dialogue(scene, story)
    first['target'] = 'island'
    story['lines'][1]['choices'].append(dict(label='Again', target='island'))
    with pytest.raises(ValueError, match='No route to an ending from: island'):
        with_dialogue(scene, story)
    story['lines'][1]['choices'].append(dict(label='Leave', target='arrival'))
    first.update(condition='ticket', otherwise='village')
    with pytest.raises(ValueError, match='Boolean'):
        with_dialogue(scene, story)
    assert scene == default_scene()


def test_dialogue_escapes_user_text_and_compiles_without_mutating_source():
    scene = default_scene()
    story = starter(scene)
    story['lines'][0]['speaker'] = '<input />'
    story['lines'][0]['choices'][0]['label'] = '"yes" & go'
    scene = with_dialogue(scene, story)
    before = deepcopy(scene)
    graph = empty_graph()
    ir = compile_graph(graph, scene)
    assert graph == empty_graph()
    assert before == scene
    assert 'dialogue' not in ir['scene']['features']['gameplay']
    markup = ir['scene']['ui_assets'][0]['rml']
    assert '&lt;input /&gt;' in markup and '&quot;yes&quot; &amp; go' in markup
    assert 'ne_dialogue' in CppEmitter().generate(ir)


@pytest.mark.parametrize('ticket, y, expected, close', [
    (True, 540, 'island', False),
    (False, 540, 'village', False),
    (True, 585, 'village', True),
])
def test_native_choices(tmp_path, ticket, y, expected, close):
    scene = default_scene()
    scene['variables']['ticket'] = dict(type='bool', value=not ticket)
    if close:
        scene['variable_scopes'] = {'ticket': 'global'}
    story = starter(scene)
    story['lines'][0]['choices'][0].update(condition='ticket', otherwise='village')
    graph = GraphBuilder()
    graph.add('ne_story_load', 'On Game Start')
    graph.add('set_ticket', 'Set Boolean Variable', Name='ticket', Value=ticket)
    graph.connect('ne_story_load', 'Out', 'set_ticket', 'In')
    ir = graph.compile(with_dialogue(scene, story))
    save_json(tmp_path / 'game.json', ir)
    events = []
    for frame, height in enumerate([y, 585] if close else [y]):
        events.extend([
            dict(frame=frame, type='move', x=180, y=height),
            dict(frame=frame, type='button', button=0, down=True),
            dict(frame=frame, type='button', button=0, down=False),
        ])
    save_json(tmp_path / 'input.json', dict(version=1, events=events))
    result = subprocess.run([
        str(ROOT / 'build/node_preview.exe'), '--ir', str(tmp_path / 'game.json'),
        '--project-root', str(tmp_path), '--frames', '2' if close else '1',
        '--ui-replay', str(tmp_path / 'input.json'),
    ], capture_output=True, timeout=15)
    assert result.returncode == 0, result.stderr
    state = json.loads(result.stdout)
    assert state['variables']['dialogue_line']['value'] == expected
    assert state['ui']['instances'] == ({} if close else {'ne_dialogue': 'dialogue_' + expected})
