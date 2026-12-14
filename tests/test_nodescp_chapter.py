"""Edit a scene-entry timeline and branching dialogue through NodeSCP."""
from copy import deepcopy
import json
import os
import subprocess

import pytest
from PySide6.QtCore import QSettings

from editor.core.dialogue import starter
from editor.core.document import create_project, empty_graph, load_project, save_json
from editor.core.events import new_event
from editor.core.projects import compile_project
from editor.core.registry import ROOT
from editor.plugins.nodescp import replay_runs
from editor.ui.cutscene import CutsceneDialog
from editor.ui.main_window import MainWindow
from tests.test_cutscene import prepare_scene
from tests.test_nodescp import request


@pytest.mark.parametrize('restart', [
    None, [], {}, {'frames': True}, {'frames': 0}, {'frames': 10000},
    {'frames': 2, 'input': {}}, {'frames': 2, 'ui': None},
    {'frames': 2, 'restart': {}}, {'frames': 2, 'save_root': 'elsewhere'},
])
def test_invalid_replay_restart_rejected_before_launch(restart):
    with pytest.raises(ValueError):
        replay_runs(dict(frames=1, restart=restart))


def test_replay_restart_persists_only_within_request(app, chapter_editor, monkeypatch):
    host = ROOT / 'build' / ('node_preview.exe' if os.name == 'nt' else 'node_preview')
    if not host.is_file():
        pytest.skip('Requires a built node_preview')
    window, service = chapter_editor
    monkeypatch.setattr(window, 'preview_executable', lambda ir: host)
    slot = dict(Names=['coins'], Slot='chapter')
    edits = [
        dict(op='variable.set', name='coins', value=0.0),
        dict(op='node.add', id='start', type='On Game Start'),
        dict(op='node.add', id='open', type='Open Save Storage', values={'Game ID': 'harbor'}),
        dict(op='node.add', id='exists', type='Save Slot Exists', values=dict(Slot='chapter')),
        dict(op='node.add', id='check', type='Branch'),
        dict(op='node.add', id='load', type='Load Progress', values=slot),
        dict(op='node.add', id='award', type='Set Variable', values=dict(Name='coins', Value=10.0)),
        dict(op='node.add', id='save', type='Save Progress', values=slot),
        dict(op='node.add', id='log', type='Print Log', values=dict(Message='reward')),
    ]
    for source, port, target, pin in [
        ('start', 'Out', 'open', 'In'), ('open', 'Out', 'exists', 'In'),
        ('exists', 'Out', 'check', 'In'), ('exists', 'Value', 'check', 'Condition'),
        ('check', 'True', 'load', 'In'), ('check', 'False', 'award', 'In'),
        ('award', 'Out', 'save', 'In'), ('save', 'Out', 'log', 'In'),
    ]:
        edits.append({'op': 'wire.connect', 'from': [source, port], 'to': [target, pin]})
    revision = service.dispatch('edit.apply', dict(revision=service.revision(), operations=edits))['revision']

    def replay(**args):
        return request(app, service.endpoint, 'preview.replay', revision=revision, frames=2, **args)

    paired = replay(restart=dict(frames=3))['result']
    assert paired['first']['logs'] == ['reward'] and paired['first']['frame'] == 2
    assert paired['restart']['logs'] == [] and paired['restart']['frame'] == 3
    for state in paired.values():
        assert state['variables']['coins'] == 10 and state['persistence']['success']
    failed = replay(restart=dict(frames=2, input=[{'bad': True}]))
    assert failed['error'].startswith('restart: ') and service.replay is None
    assert replay()['result']['logs'] == ['reward']


@pytest.fixture
def chapter_editor(app, tmp_path):
    path = create_project(tmp_path / 'game', 'Harbor')
    scene = prepare_scene(path.parent)
    graph = empty_graph()
    graph['event_definitions'] = [new_event('Greet')]
    save_json(path.parent / 'graphs/gameplay.json', graph)
    save_json(path.parent / 'scenes/main.json', scene)
    window = MainWindow(path, QSettings(str(tmp_path / 'prefs.ini'), QSettings.IniFormat))
    try:
        window.plugins.enable('nodescp')
        yield window, window.plugins.plugins['nodescp'].instance
    finally:
        window.dirty = False
        window.close()


def test_chapter_cli_preview_undo_save_and_clear(app, chapter_editor):
    window, service = chapter_editor

    def call(method, **params):
        response = request(app, service.endpoint, method, **params)
        assert 'result' in response, response
        return response['result']

    schema = call('describe')
    assert 'chapter.read' in schema['methods']
    assert {'cutscene.set', 'dialogue.set'} <= schema['operations'].keys()
    assert schema['chapter']['dialogue']['max_choices'] == 4
    initial = call('chapter.read')
    assert initial['scene_id'] == 'main' and not initial['cues'] and initial['dialogue'] is None
    assert initial['cameras'] == ['player']
    assert initial['actors'] == [dict(id='player', mesh='assets/models/robot.glb')]
    assert initial['sounds'][0]['id'] == 'bell' and initial['events'][0]['name'] == 'Greet'
    cues = [
        dict(time=0, kind='camera', camera='player'),
        dict(time=0, kind='animation', entity='player', clip='Wave', loop=True),
        dict(time=0, kind='sound', sound='bell', voice='intro', loop=True),
        dict(time=.04, kind='stop_sound', voice='intro'),
        dict(time=.02, kind='event', event=initial['events'][0]['id']),
        dict(time=.02, kind='marker', name='Tàu đến'),
        dict(time=.04, kind='checkpoint', slot='Bến tàu'),
    ]
    assert {cue['kind'] for cue in cues} == schema['chapter']['cutscene']['fields'].keys()
    story = starter(window.scene)
    story['lines'][0]['choices'][0].update(condition='ticket', otherwise='village')
    edits = [dict(op='variable.set', name='ticket', value=dict(type='bool', value=True)),
             dict(op='dialogue.set', dialogue=story), dict(op='cutscene.set', cues=cues)]
    args = dict(revision=initial['revision'], operations=edits)
    stack = window.adapter.graph.undo_stack()
    preview = call('edit.preview', **args)
    assert preview['changes']['dialogue'] == dict(before=None, after=story)
    assert preview['changes']['cutscene'] == dict(before=None, after=cues)
    assert preview['changes']['variables']['added'] == ['dialogue_line', 'ticket']
    assert call('chapter.read') == initial and stack.count() == 0 and not window.dirty
    applied = call('edit.apply', **args)
    assert stack.count() == 1
    assert 'revision' in request(app, service.endpoint, 'edit.apply', **args)['error']
    current = call('chapter.read')
    assert current['revision'] == applied['revision'] and current['conditions'] == {'ticket': True}
    assert current['dialogue'] == story and current['cues'] == cues
    assert call('edit.preview', revision=current['revision'], operations=edits)['changes'] == {}
    assert call('project.validate')['valid']
    program = compile_project(window.snapshot_project())['scenes']['main']
    assert len(program['events']['scene_loaded']) == 4
    assert len(program['scene']['ui_assets']) == 3
    stack.undo()
    assert call('chapter.read') == initial
    stack.redo()
    assert call('project.save', revision=current['revision'])['saved']
    saved = load_project(window.project_path)[2]
    assert saved['features']['3d']['cutscene'] == cues
    assert saved['features']['gameplay']['dialogue'] == story
    clear = [dict(op='dialogue.set', dialogue=None), dict(op='cutscene.set', cues=[])]
    call('edit.apply', revision=service.revision(), operations=clear)
    cleared = call('chapter.read')
    assert cleared['dialogue'] is None and cleared['cues'] == []
    assert window.scene['variables']['dialogue_line'] == dict(type='string', value='')


def test_chapter_invalid_operations_are_atomic(chapter_editor):
    window, service = chapter_editor
    story = starter(window.scene)
    invalid = deepcopy(story)
    invalid['lines'][0]['choices'][0]['target'] = 'missing'
    trapped = deepcopy(story)
    trapped['lines'][1]['choices'] = [dict(label='Again', target='island')]
    unknown = deepcopy(story)
    unknown['lines'][0]['choices'][0]['when'] = 'mistyped'
    rev = service.revision()
    for operation, error in [
        (dict(op='dialogue.set', dialogue=invalid), 'missing line'),
        (dict(op='dialogue.set', dialogue=trapped), 'No route'),
        (dict(op='dialogue.set', dialogue=unknown), 'Unknown choice'),
        (dict(op='cutscene.set', cues=[dict(time=0, kind='camera', camera='missing')]), 'camera'),
        (dict(op='cutscene.set', cues=[dict(time=0, kind='stop_sound', voice='v')]), 'before stopping'),
        (dict(op='cutscene.set', cues=[dict(time=True, kind='marker', name='x')]), 'nonnegative'),
        (dict(op='cutscene.set', cues=[dict(time=1, kind='checkpoint', slot='à'*33)]), '64 UTF-8'),
        (dict(op='cutscene.set', cues=[dict(time=1, kind='checkpoint', slot='save')]*2), 'only one checkpoint'),
        (dict(op='cutscene.set', cues=[dict(time=0, kind='animation', entity='player',
                                           clip='Missing', loop=False)]), 'unknown clip'),
    ]:
        args = dict(revision=rev, operations=[dict(op='weather.set', weather=dict(kind='rain')), operation])
        for method in ('edit.preview', 'edit.apply'):
            with pytest.raises(ValueError, match=error):
                service.dispatch(method, args)
            assert service.revision() == rev and not window.dirty
            assert window.adapter.graph.undo_stack().count() == 0
    # Removing a provisional timeline must preserve an originally absent features section.
    clear = [dict(op='cutscene.set', cues=[dict(time=0, kind='marker', name='hello')]),
             dict(op='cutscene.set', cues=[])]
    assert service.dispatch('edit.apply', dict(revision=rev, operations=clear))['revision'] == rev


@pytest.mark.parametrize('checkpoint_frame', [1, 3])
def test_timeline_checkpoint_and_resume(app, chapter_editor, monkeypatch, checkpoint_frame, tmp_path):
    host = ROOT / 'build' / ('node_preview.exe' if os.name == 'nt' else 'node_preview')
    if not host.is_file():
        pytest.skip('Requires a built node_preview')
    window, service = chapter_editor
    monkeypatch.setattr(window, 'preview_executable', lambda ir: host)
    event = service.dispatch('chapter.read', {})['events'][0]['id']
    seconds = 0 if checkpoint_frame == 1 else .05
    cues = [
        dict(time=0, kind='camera', camera='player'),
        dict(time=0, kind='animation', entity='player', clip='Wave', loop=True),
        dict(time=0, kind='sound', sound='bell', voice='intro', loop=True),
        dict(time=0, kind='marker', name='start'),
        dict(time=seconds, kind='checkpoint', slot='Bến tàu'),
        dict(time=seconds, kind='event', event=event),
        dict(time=.1, kind='stop_sound', voice='intro'),
        dict(time=.1, kind='marker', name='arrival'),
        dict(time=.1, kind='marker', name='end'),
    ]
    code = """
opened=ongamestart()>>opensavestorage('harbor')>>saveslotexists('Bến tàu')
resume=opened>>branch(opened.value)
resume.true>>loadgame('Bến tàu')
onloadfailed()>>pauseworld()
ongreet()>>set('coins',get('coins')+1)>>printlog('reward')
"""
    edits = [dict(op='variable.set', name='coins', value=0.),
             dict(op='cutscene.set', cues=cues), dict(op='graph', code=code)]
    revision = service.dispatch('edit.apply', dict(revision=service.revision(), operations=edits))['revision']

    def replay(frames, **args):
        reply = request(app, service.endpoint, 'preview.replay', revision=revision, frames=frames, **args)
        assert 'result' in reply, reply
        return reply['result']

    uninterrupted = replay(8)
    pair = replay(checkpoint_frame, restart=dict(frames=8-checkpoint_frame))
    before, after = pair['first'], pair['restart']
    assert before['persistence']['success'] and after['persistence']['success']
    assert before['logs'] == ['start', 'reward']
    assert after['logs'] == ['arrival', 'end']
    assert before['logs'] + after['logs'] == uninterrupted['logs']
    assert before['variables']['coins'] == after['variables']['coins'] == 1
    assert before['audio']['voices']['intro']['playing']
    assert not after['audio']['voices']['intro']['playing']
    for field in ('frame', 'time', 'scene', 'animation', 'audio'):
        assert after[field] == uninterrupted[field]

    # The example's failure handler must keep a stale save intact, even with
    # a checkpoint at t=0. Exercise two independent host processes here.
    project = window.project_path.parent
    ir = tmp_path / 'timeline.json'
    save_json(ir, compile_project(window.snapshot_project()))
    store = tmp_path / 'saves'
    def run(frames):
        process = subprocess.run([host, '--project-root', project, '--ir', ir, '--frames', str(frames),
                                  '--save-root', store], capture_output=True, timeout=20)
        assert process.returncode == 0, process.stderr
        return json.loads(process.stdout)

    assert run(checkpoint_frame)['persistence']['success']
    slot = next(store.rglob('slot-*.json'))
    raw = slot.read_bytes()
    assert run(8 - checkpoint_frame) == after
    (project / 'assets/new.bin').write_bytes(b'new scene resource')
    failed = run(8)
    assert 'identity' in failed['persistence']['error']
    assert failed['variables']['coins'] == 0 and failed['logs'] == []
    assert slot.read_bytes() == raw


def test_timeline_uses_final_staged_clip_bindings(chapter_editor):
    window, service = chapter_editor
    current = service.dispatch('animation.read', dict(id='player'))
    cue = dict(time=0, kind='animation', entity='player', clip='Welcome', loop=False)
    track = dict(node=current['nodes'][0]['node'], path='translation', keys=[[0, 0, 0, 0], [1, 0, 1, 0]])
    create = dict(op='animation.set', id='player', source=current['source'],
                  clip='Welcome', create=True, tracks=[track])
    args = dict(revision=current['revision'], operations=[dict(op='cutscene.set', cues=[cue]), create])
    preview = service.dispatch('edit.preview', args)
    mesh = window.project_path.parent / preview['elements']['1']['mesh']
    assert not mesh.exists()
    bad = deepcopy(args)
    bad['operations'][0]['cues'][0]['clip'] = 'Typo'
    with pytest.raises(ValueError, match='unknown clip'):
        service.dispatch('edit.apply', bad)
    assert not mesh.exists() and service.revision() == current['revision']
    applied = service.dispatch('edit.apply', args)
    assert mesh.is_file()
    assert service.dispatch('animation.read', dict(id='player', clip='Welcome'))['tracks']
    rebind = dict(op='entity.put', id='player', properties=dict(mesh=current['mesh']))
    with pytest.raises(ValueError, match='unknown clip'):
        service.dispatch('edit.apply', dict(revision=applied['revision'], operations=[rebind]))
    assert service.revision() == applied['revision']


def test_define_event_and_author_chapter_from_blank_project(app, tmp_path, monkeypatch):
    path = create_project(tmp_path / 'blank', 'Harbor')
    window = MainWindow(path, QSettings(str(tmp_path / 'prefs.ini'), QSettings.IniFormat))
    try:
        window.plugins.enable('nodescp')
        service = window.plugins.plugins['nodescp'].instance
        initial = service.dispatch('chapter.read', {})
        assert initial['events'] == []
        definition = dict(id=100120, name='Dock', parameters=[
            dict(name='Greeting', type='string', default='Welcome aboard'),
        ])
        cues = [dict(kind='event', event=definition['id'], time=.05)]
        edits = [
            dict(op='event.add', **definition),
            dict(op='node.add', id='dock', type='On Dock'),
            dict(op='node.add', id='log', type='Print Log'),
            {'op': 'wire.connect', 'from': ['dock', 'Out'], 'to': ['log', 'In']},
            {'op': 'wire.connect', 'from': ['dock', 'Greeting'], 'to': ['log', 'Message']},
            dict(op='cutscene.set', cues=cues),
            dict(op='dialogue.set', dialogue=starter(window.scene)),
        ]
        args = dict(revision=initial['revision'], operations=edits)
        stack = window.adapter.graph.undo_stack()
        preview = service.dispatch('edit.preview', args)
        assert preview['changes']['events']['added'] == [100120]
        assert service.dispatch('chapter.read', {}) == initial
        assert 100120 not in window.adapter.registry.nodes and stack.count() == 0
        applied = service.dispatch('edit.apply', args)
        assert stack.count() == 1
        assert window.adapter.document()['event_definitions'] == [definition]
        stack.undo()
        assert service.dispatch('chapter.read', {}) == initial
        assert 100120 not in window.adapter.registry.nodes
        stack.redo()
        assert service.revision() == applied['revision']

        def retime(dialog):
            assert dialog.table.cellWidget(0, 2).currentData() == 100120
            dialog.table.item(0, 0).setText('0.1')
            dialog.accept()
            return dialog.result()

        monkeypatch.setattr(CutsceneDialog, 'exec', retime)
        window.actions['Cutscene Timeline…'].trigger()
        saved = service.dispatch('chapter.read', {})
        assert saved['cues'] == [dict(cues[0], time=.1)]
        assert saved['dialogue'] == edits[-1]['dialogue']
        assert service.dispatch('project.save', dict(revision=saved['revision']))['saved']
        assert window.open_project(path)
        assert window.adapter.document()['event_definitions'] == [definition]
        assert service.dispatch('chapter.read', {}) == saved
        assert service.dispatch('project.validate', {})['valid']
    finally:
        window.dirty = False
        window.close()


def test_event_batch_rejects_conflicts_and_checks_staged_timeline(chapter_editor):
    window, service = chapter_editor
    before = service.dispatch('chapter.read', {})
    existing = before['events'][0]
    eid = existing['id'] + 1 if existing['id'] < 199999 else 100000
    add = dict(op='event.add', id=eid, name='Dock')
    animation = dict(kind='animation', entity='player', clip='Wave', time=0, loop=True)
    event = dict(kind='event', event=eid, time=.5)
    for error, bad in [
        ('unique integers', dict(add, id=existing['id'])),
        ('unique', dict(add, name='greet')),
        ('reserved', dict(add, parameters=[dict(name='Sender', type='string')])),
        ('invalid default', dict(add, parameters=[dict(name='Coins', type='bool', default='yes')])),
        ('project event', dict(op='cutscene.set', cues=[dict(event, event=1)])),
    ]:
        operations = [add, bad] if bad['op'] == 'cutscene.set' else [bad]
        for method in ('edit.preview', 'edit.apply'):
            with pytest.raises(ValueError, match=error):
                service.dispatch(method, dict(revision=before['revision'], operations=operations))
            assert service.dispatch('chapter.read', {}) == before
            assert eid not in window.adapter.registry.nodes and not window.dirty
    service.dispatch('edit.apply', dict(revision=before['revision'], operations=[
        add, dict(op='cutscene.set', cues=[animation, event])]))
    assert window.adapter.registry.by_name('On Dock').id == eid
