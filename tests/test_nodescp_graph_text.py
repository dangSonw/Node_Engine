"""Compact edits must create the same editable, typed graph as explicit operations."""
import json
import subprocess
import sys

import pytest
from PySide6.QtCore import QSettings

from editor.core.document import create_project, load_project
from editor.core.projects import compile_project
from editor.core.registry import ROOT
from editor.ui.main_window import MainWindow
from tests.test_nodescp import request, until


@pytest.fixture
def editor(app, tmp_path):
    window = MainWindow(create_project(tmp_path/'Editor', 'Editor'),
                        QSettings(str(tmp_path/'prefs.ini'), QSettings.IniFormat))
    try:
        window.plugins.enable('nodescp')
        yield window, window.plugins.plugins['nodescp'].instance
    finally:
        window.dirty = False
        window.close()


def test_graph_text_external_client_preview_apply_save_and_reopen(app, editor):
    window, service = editor
    def call(method, **params):
        reply = request(app, service.endpoint, method, **params)
        assert 'result' in reply, reply
        return reply['result']

    guide = call('describe')['graph_text']
    assert guide['aliases']['wave'] == 4140
    assert call('nodes.search', query='n4140')['nodes'][0]['call'] == 'n4140'
    assert call('nodes.search', query='wave', limit=1)['nodes'][0]['id'] == 4140
    args = dict(revision=service.revision(), operations=guide['example'])
    with subprocess.Popen([sys.executable, '-m', 'editor.nodescp', service.endpoint, 'edit.preview',
                           '--graph', args['revision'], guide['example']], stdout=subprocess.PIPE) as client:
        until(app, lambda: client.poll() is not None)
        preview = json.load(client.stdout)['result']
    assert preview['elements']['0']['operations'] == 8
    assert len(preview['changes']['wires']['added']) == 4
    assert 'rise' in preview['changes']['nodes']['added']
    assert not window.dirty and service.revision() == args['revision']
    result = call('edit.apply', **args)
    assert preview['elements'] == result['elements']
    assert window.adapter.graph.undo_stack().count() == 1
    assert 'revision' in request(app, service.endpoint, 'edit.apply', **args)['error']
    window.actions['Undo'].trigger()
    assert service.revision() == args['revision']
    window.actions['Redo'].trigger()
    edited = call('edit.apply', revision=result['revision'], operations=guide['edit'])
    assert call('project.validate')['valid']
    assert call('project.save', revision=edited['revision'])['saved']
    _, graph, _ = load_project(window.project_path)
    wave = next(n for n in graph['nodes'] if n['id'] == 'rise')
    assert wave['type'] == 4140 and wave['values']['Amplitude'] == .5
    assert all('code' not in n for n in graph['nodes'])
    positions = {n['id']: n['position'] for n in graph['nodes']}
    assert all(positions[e['from'][0]][0] < positions[e['to'][0]][0] for e in graph['links'])


def test_graph_text_matches_explicit_ops_with_branches_and_named_outputs(editor):
    window, service = editor
    revision = service.revision()
    code = "press=click('hud','more'); gate=press>>branch(press.checked); gate.true>>text('hud','msg','More')"
    expanded = [
        dict(op='node.add', id='press', type=18101, values={'Widget Filter':'hud','Element Filter':'more'}),
        dict(op='node.add', id='gate', type='Branch'),
        dict(op='node.add', id='n18005_1', type='Set Widget Text', values={'Widget':'hud','Element':'msg','Text':'More'}),
    ]
    for source, out, target, inp in [('press','Checked','gate','Condition'), ('press','Out','gate','In'),
                                     ('gate','True','n18005_1','In')]:
        expanded.append({'op':'wire.connect','from':[source,out],'to':[target,inp]})
    assert len(code)*4 < len(json.dumps(expanded, separators=(',',':')))
    expected = service.dispatch('edit.preview', dict(revision=revision, operations=expanded))
    actual = service.dispatch('edit.preview', dict(revision=revision, operations=code))
    assert actual['changes'] == expected['changes']
    service.dispatch('edit.apply', dict(revision=revision, operations=code))
    ir = compile_project(window.snapshot_project())
    assert 'gate' in json.dumps(ir['scenes']['main']['events']['ui'])


def test_graph_text_mix_with_scene_ops_and_replace_one_input(editor):
    window, service = editor
    operations = [
        dict(op='variable.set', name='lives', value=3.),
        dict(op='node.add', id='award-1', type='Set Variable', values={'Name':'lives'}),
        dict(op='graph', code="start>>ref('award-1'); ref('award-1').value=get('lives')*2+1"),
    ]
    result = service.dispatch('edit.apply', dict(revision=service.revision(), operations=operations))
    assert len(result['elements']['2']['nodes']) == 3
    old = window.adapter.document()
    params = dict(revision=result['revision'], operations="ref('award-1').value=8")
    changes = service.dispatch('edit.preview', params)['changes']
    assert changes['nodes']['updated'] == ['award-1']
    assert len(changes['wires']['removed']) == 1
    service.dispatch('edit.apply', params)
    assert len(window.adapter.document()['links']) == len(old['links']) - 1
    window.actions['Undo'].trigger()
    assert window.adapter.document() == old


def test_compact_tween_drives_editable_widget_and_position(editor):
    window, service = editor
    code = "t=phase(time(),0,.4,'once','out-quad'); intro=update>>tween('hud','panel',t)>>pos('player',mix3([0,0,0],[2,1,0],t))"
    result = service.dispatch('edit.apply', dict(revision=service.revision(), operations=code))
    graph = window.adapter.document()
    assert {n['type'] for n in graph['nodes']} >= {4144, 18018, 4028, 9002}
    assert len([link for link in graph['links'] if link['from'][0] == 't']) == 2
    service.dispatch('edit.apply', dict(revision=result['revision'], operations='t.duration=.75'))
    assert next(n for n in window.adapter.document()['nodes'] if n['id']=='t')['values']['Duration'] == .75


def test_atmosphere_preview_and_undo(editor):
    window, service = editor
    revision = service.revision()
    settings = dict(preset='Day', fog=.45)
    args = dict(revision=revision, operations=[dict(op='atmosphere.set', atmosphere=settings)])
    preview = service.dispatch('edit.preview', args)
    assert preview['changes']['atmosphere'] == dict(before=None, after=settings)
    assert service.revision()==revision
    service.dispatch('edit.apply', args)
    assert window.scene['features']['3d']['atmosphere']==settings
    window.actions['Undo'].trigger()
    assert service.revision()==revision
    settings['invalid'] = True
    with pytest.raises(ValueError, match='atmosphere'):
        service.dispatch('edit.apply', args)


def test_combined_controls_and_variable_writes_are_editable(editor):
    window, service = editor
    window.scene['input'] = dict(version=1, actions={'retry': ['R']}, axes={})
    initial = service.revision()
    code = ("ready=not (get('score')>10 or get('lives')<1) and True and True;"
            "gate=(press('retry'),click('hud','retry'))>>branch(ready);"
            "last=gate.true>>sets(score=0,lives=3)")
    service.dispatch('edit.apply', dict(revision=initial, operations=code))
    graph = window.adapter.document()
    assert len([e for e in graph['links'] if e['to']==['gate','In']]) == 2
    writes = [n for n in graph['nodes'] if n['type']==3005]
    assert len(writes)==2
    assert next(n for n in writes if n['id']=='last')['values']['Name']=='lives'
    assert service.dispatch('project.validate', {})['valid']
    window.actions['Undo'].trigger()
    assert service.revision() == initial
    for bad in ['()>>sets(score=1)', 'start>>sets()', 'start>>sets(x=1,x=2)', 'start>>sets(**x)']:
        with pytest.raises(ValueError):
            service.dispatch('edit.apply', dict(revision=initial, operations=bad))
    assert service.revision()==initial


@pytest.mark.skipif(not (ROOT/'build/node_preview.exe').is_file(), reason='Native preview required')
def test_stream_draft_replay_and_revision_conflict(app, editor):
    from concurrent.futures import ThreadPoolExecutor
    window, service = editor
    initial = service.revision()
    command = [sys.executable, '-m', 'editor.nodescp', service.endpoint, '--stream']
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as client, ThreadPoolExecutor(1) as pool:
        def send(message):
            client.stdin.write(json.dumps(message).encode() + b'\n')
            client.stdin.flush()
            line = pool.submit(client.stdout.readline)
            until(app, line.done)
            return json.loads(line.result())

        try:
            assert 'error' in send(dict(apply='start>>sets(score=99)'))
            assert send(dict(method='project.read'))['result']['revision'] == initial
            draft = dict(replay=2, graph='start>>sets(score=9,lives=3)', restart=dict(frames=2))
            result = send(draft)['result']
            assert result['first']['variables']['score']==9
            assert result['restart']['variables']['lives']==3
            assert service.revision()==initial and not window.dirty
            edited = send(dict(apply=True))['result']['revision']
            assert edited==service.revision() and edited!=initial
            assert send(dict(preview="t=time()"))['result']['valid']
            window.actions['Undo'].trigger()
            assert 'revision' in send(dict(apply=True))['error']
            assert 'error' in send(dict(apply=True))
            assert service.revision()==initial
        finally:
            client.stdin.close()
            client.wait(timeout=5)
        assert client.returncode==1


@pytest.mark.skipif(not (ROOT/'build/node_view.exe').is_file(), reason='Windows GPU preview required')
def test_breakpoint_visits_each_iteration_of_a_batchable_loop(app, editor):
    window, service = editor
    window.show()
    code = "loop=start>>forloop(12); add=get('score')+1; loop.body>>set('score',add)"
    service.dispatch('edit.apply', dict(revision=service.revision(), operations=[
        dict(op='variable.set', name='score', value=0.), dict(op='graph', code=code)]))
    window.adapter.focus('add')
    window.actions['Toggle Node Breakpoint'].trigger()
    panel = window.graph_debugger
    panel.watch.setText('score')
    hits = []

    def record(message):
        if message.get('event') == 'debug_break':
            hits.append((message['node'], message['watches']['score']))

    window.runtime.message.connect(record)
    window.play()
    try:
        for index in range(12):
            until(app, lambda: len(hits) > index)
            assert hits[index] == ('add', index)
            panel.debug_continue.click()
        until(app, lambda: window.runtime.state == 'running' and not panel.halted)
    finally:
        window.runtime.send('stop')
        until(app, lambda: window.runtime.state == 'stopped')


def test_graph_text_uses_the_current_batch_registry(editor):
    window, service = editor
    operations = [
        dict(op='event.add', id=100120, name='Dock',
             parameters=[dict(name='Greeting', type='string', default='Welcome')]),
        dict(op='graph', code="incoming=onDock(); incoming>>printLog(incoming.Greeting)"),
    ]
    params = dict(revision=service.revision(), operations=operations)
    assert service.dispatch('edit.preview', params)['valid']
    service.dispatch('edit.apply', params)
    assert service.dispatch('project.validate', {})['valid']
    window.actions['Undo'].trigger()
    assert service.revision() == params['revision']


def test_graph_text_types_id_conflicts_limits_and_bad_syntax_are_atomic(editor):
    window, service = editor
    initial = service.revision()
    for code in ['import os', '__import__("os").system("echo")', 'start=n4140()', 'start>>pos(value=3)',
                 'start>>pos("player",[0,unknown,0])', 'wave(**x)', 'wave(0,time=1)',
                 'update>>pos(value=time())', 'f=wave();f.time=f', 'start>>branch()>>show()',
                 'start>>set();start>>show()', 'foo = 5', 't=time();t.bad=5',
                 'time();'*512, ' ' * 16385,
                 'a0=time();' + ''.join(f'a{i}=a{i-1}+a{i-1};' for i in range(1, 24))]:
        operations = [dict(op='variable.set', name='limit', value=9.), dict(op='graph', code=code)]
        with pytest.raises(ValueError):
            service.dispatch('edit.apply', dict(revision=initial, operations=operations))
        assert initial == service.revision()
    assert not window.dirty and not window.adapter.graph.undo_stack().canUndo()
