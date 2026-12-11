import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from time import monotonic, sleep

import pytest
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication

from editor.core.document import create_project, load_project
from editor.core.registry import ROOT
from editor.ui.main_window import MainWindow
from editor.ui.settings import EditorSettings


def until(app, predicate, timeout=30):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        app.processEvents()
        if predicate():
            return
        sleep(.008)
    raise AssertionError('Timed out waiting for the editor')


def request(app, endpoint, method, **params):
    proc = subprocess.Popen([sys.executable, str(ROOT/'editor/nodescp.py'), endpoint, method, '--params', '-'],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    proc.stdin.write(json.dumps(params).encode())
    proc.stdin.close()
    # Drain output alongside the Qt event loop (large runtime snapshots exceed a pipe buffer).
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(2) as pool:
        stdout, stderr = pool.submit(proc.stdout.read), pool.submit(proc.stderr.read)
        try:
            until(app, lambda: proc.poll() is not None, 65)
        finally:
            if proc.poll() is None:
                proc.kill()
        return json.loads(stdout.result() or stderr.result())


def score_edits():
    return [
        dict(op='variable.set', name='score', value=0.0),
        dict(op='node.add', id='award', type='Set Variable', values={'Name':'score','Value':7.0}),
        {'op':'wire.connect', 'from':['start','Out'], 'to':['award','In']},
    ]


def test_edit_existing_flappy_function(app, tmp_path):
    sample = ROOT / 'templates/games/flappy_bird'
    path = tmp_path / 'Flappy' / 'flappy_bird.nen'
    shutil.copytree(sample, path.parent, ignore=shutil.ignore_patterns('build', 'generated', 'dist'))
    w = MainWindow(path, QSettings(str(tmp_path/'prefs.ini'), QSettings.IniFormat))
    try:
        w.plugins.enable('nodescp')
        service = w.plugins.plugins['nodescp'].instance
        info = service.dispatch('project.read', {})
        fid = next(f['id'] for f in info['functions'] if f['name'] == 'Flap')
        graph = service.dispatch('project.read', dict(section='graph', function=fid))['graph']
        node = next(n for n in graph['nodes'] if n['values'].get('Name') == 'velocity')
        service.dispatch('edit.apply', dict(revision=info['revision'], function=fid,
                         operations=[dict(op='node.set', id=node['id'], values={'Value':8.0})]))
        changed = service.dispatch('project.read', dict(section='graph', function=fid))['graph']
        assert next(n for n in changed['nodes'] if n['id'] == node['id'])['values']['Value'] == 8.0
        w.actions['Undo'].trigger()
        assert service.revision() == info['revision']
    finally:
        w.dirty = False
        w.close()


def test_settings_and_external_authoring(app, tmp_path):
    path = create_project(tmp_path/'Game', 'Game')
    settings = QSettings(str(tmp_path/'prefs.ini'), QSettings.IniFormat)
    w = MainWindow(path, settings)
    assert w.plugins.plugins['nodescp'].instance is None
    def configure():
        dialog = QApplication.activeModalWidget()
        assert isinstance(dialog, EditorSettings)
        dialog.tabs.setCurrentIndex(1)
        dialog.enabled.setChecked(True)
        dialog.mute.setChecked(True)
        dialog.scale.setCurrentIndex(2)
        dialog.budgets['mesh'][0].setValue(42000)
        dialog.accept()
    QTimer.singleShot(0, configure)
    w.actions['Settings…'].trigger()
    endpoint = w.plugins.plugins['nodescp'].instance.endpoint
    assert w.preview_muted and w.preview_scale == .5
    assert settings.value('budget/mesh', type=int) == 42000
    def call(method, **args):
        return request(app, endpoint, method, **args)
    assert 'edit.apply' in call('describe')['result']['methods']
    listing = subprocess.Popen([sys.executable, str(ROOT/'editor/nodescp.py'), '--list'], stdout=subprocess.PIPE)
    until(app, lambda: listing.poll() is not None)
    assert {'session':endpoint, 'project':str(path)} in json.load(listing.stdout)
    assert call('nodes.search', query='Set Variable')['result']['nodes']
    before = call('project.read')['result']['revision']
    invalid = [*score_edits(), {'op':'wire.connect','from':['start','wrong'],'to':['award','In']}]
    assert 'problems' in call('edit.apply', revision=before, operations=invalid)
    assert not w.dirty and w.adapter.graph.undo_stack().count() == 0
    after = call('edit.apply', revision=before, operations=score_edits())['result']['revision']
    assert w.dirty
    assert 'error' in call('project.save', revision=before)
    w.actions['Undo'].trigger()
    assert not w.dirty
    assert call('project.read')['result']['revision'] == before
    w.actions['Redo'].trigger()
    assert call('project.save', revision=after)['result']['saved']
    assert load_project(path)[2]['variables']['score'] == 0
    assert call('project.create', folder='MyApp', template='app2d', revision=after)['result']['created']
    current = call('project.read')['result']
    layout = current['layouts'][0]['id']
    edits = [dict(op='widget.add', template=layout, widget='Button')]
    result = call('edit.apply', revision=current['revision'], operations=edits)['result']
    assert result['elements']['0'] in w.scene['ui_assets'][0]['rml']
    assert call('project.validate')['result']['valid']
    call('project.save', revision=result['revision'])
    w.close()
    w = MainWindow(path, settings)
    assert w.plugins.plugins['nodescp'].instance and w.preview_muted and w.preview_scale == .5
    dialog = EditorSettings(w)
    dialog.defaults()
    dialog.reject()
    assert w.plugins.plugins['nodescp'].instance and w.preview_scale == .5
    dialog = EditorSettings(w)
    endpoint = w.plugins.plugins['nodescp'].instance.endpoint
    dialog.defaults()
    assert dialog.apply()
    assert not w.preview_muted and w.preview_scale == 1 and w.plugins.plugins['nodescp'].instance is None
    assert 'error' in request(app, endpoint, 'describe')
    w.close()


def test_installed_plugin_lifecycle_and_failed_apply(app, tmp_path, monkeypatch):
    from types import SimpleNamespace
    import editor.plugins as plugins
    events = []
    class Installed:
        def start(self, window):
            events.append('start')
        def stop(self):
            events.append('stop')
    class Broken(Installed):
        def start(self, window):
            raise RuntimeError('Unavailable dependency')
    dist = SimpleNamespace(version='2.0', metadata={'Summary':'Test plugin'})
    entries = [SimpleNamespace(name='installed', dist=dist, load=lambda:Installed),
               SimpleNamespace(name='broken', dist=dist, load=lambda:Broken)]
    monkeypatch.setattr(plugins, 'entry_points', lambda **kwargs:entries)
    prefs = QSettings(str(tmp_path/'editor.ini'), QSettings.IniFormat)
    w = MainWindow(settings=prefs)
    dialog = EditorSettings(w)
    dialog.desired.update(installed=True, broken=True)
    assert not dialog.apply()
    assert 'Unavailable dependency' in dialog.error.text()
    assert w.plugins.plugins['installed'].instance is None and not prefs.contains('plugins/installed')
    dialog.desired['broken'] = False
    assert dialog.apply() and isinstance(w.plugins.plugins['installed'].instance, Installed)
    assert prefs.value('plugins/installed', type=bool)
    w.close()
    assert events == ['start','stop','stop','start','stop']


@pytest.mark.skipif(os.environ.get('NODESCP_TEST_NATIVE') != '1', reason='requires graphical native preview')
def test_external_client_runs_game(app, tmp_path):
    path = create_project(tmp_path/'Game', 'Game')
    w = MainWindow(path, QSettings(str(tmp_path/'prefs.ini'), QSettings.IniFormat))
    w.show()
    w.plugins.enable('nodescp')
    endpoint = w.plugins.plugins['nodescp'].instance.endpoint
    def call(method, **args):
        response = request(app, endpoint, method, **args)
        assert 'result' in response, response
        return response['result']
    try:
        initial = call('project.read')
        edited = call('edit.apply', revision=initial['revision'], operations=score_edits())
        call('preview.play', revision=edited['revision'])
        until(app, lambda: w.runtime.ready and w.runtime.state == 'running', 90)
        state = call('preview.snapshot')
        assert state['variables']['score'] == 7.0
        frame = call('preview.capture')
        assert Path(frame['path']).read_bytes()[:2] == b'BM' and frame['width'] > 0
        replay = call('preview.replay', revision=edited['revision'], frames=15, input=[])
        assert replay['variables']['score'] == 7.0 and replay['frame'] == 15
        call('preview.pause')
        until(app, lambda: w.runtime.state == 'paused')
        paused=call('preview.snapshot')['frame']
        patches=[]
        w.runtime.message.connect(lambda m:patches.append(m) if m.get('event')=='preview_patched' else None)
        edited = call('edit.apply', revision=edited['revision'], operations=[
            dict(op='node.set', id='award', values={'Value':11.0})])
        until(app,lambda:any(m.get('applied') for m in patches))
        assert call('preview.snapshot')['frame']==paused
        assert call('preview.snapshot')['variables']['score']==7.0
        patches.clear()
        first_revision=edited['revision']
        edited=call('edit.apply',revision=first_revision,operations=[
            dict(op='node.add',id='tick',type='On Update'),
            dict(op='node.add',id='mark',type='Set Variable',values={'Name':'score','Value':12.0}),
            {'op':'wire.connect','from':['tick','Out'],'to':['mark','In']}])
        until(app,lambda:any(m.get('applied') for m in patches))
        assert call('preview.snapshot')['frame']==paused
        w.runtime.send('step')
        until(app,lambda:call('preview.snapshot')['variables']['score']==12.0)
        patches.clear()
        w.actions['Undo'].trigger()
        until(app,lambda:any(m.get('applied') for m in patches))
        edited={'revision':first_revision}
        w.actions['Inspect running scene'].trigger()
        assert w.inspect_play
        w.transform_tools.commit(dict(entity='player',property='position',value=[1.,2.,3.]))
        assert w.scene['entities'][0]['position']==[0.,0.,0.]
        w.actions['Apply inspected transforms to scene'].trigger()
        assert w.scene['entities'][0]['position']==[1.,2.,3.]
        w.adapter.graph.undo_stack().undo()
        w.actions['Inspect running scene'].trigger()
        call('preview.play', revision=edited['revision'])
        until(app, lambda: w.runtime.state == 'running')
        assert call('preview.snapshot')['variables']['score'] == 11.0
        call('preview.stop')
        until(app, lambda: w.runtime.state == 'stopped')
        saved = call('project.save', revision=edited['revision'])
        created = call('project.create', revision=saved['revision'], folder='TestApp', template='app2d')
        until(app, lambda: str(w.project_path) == created['created'])
        app_doc = call('project.read')
        layout = app_doc['layouts'][0]['id']
        markup = ('<rml><head><style>body {font-family:node-ui;font-size:16px;}'
                  '#apply {position:absolute;left:10px;top:10px;width:100px;height:30px;}'
                  '</style></head><body><input id="apply" type="button" value="Apply"/>'
                  '<input type="text" id="name" value="Ready"/><p id="status">Idle</p></body></rml>')
        app_edit = call('edit.apply', revision=app_doc['revision'], operations=[
            dict(op='ui.put', id=layout, name='Controls', rml=markup),
            dict(op='variable.set', name='clicks', value=0.0),
            dict(op='node.add', id='clicked', type='Set Variable', values={'Name':'clicks','Value':1.0}),
            {'op':'wire.connect','from':['status','Out'],'to':['clicked','In']},
        ])
        clicked = call('preview.replay', revision=app_edit['revision'], frames=3, ui=[
            dict(frame=0,type='move',x=40,y=20),
            dict(frame=0,type='button',button=0,down=True),
            dict(frame=0,type='button',button=0,down=False),
        ])
        assert clicked['variables']['clicks'] == 1
        call('preview.play',revision=app_edit['revision'])
        until(app,lambda:w.runtime.ready and w.runtime.state=='running')
        frame=call('preview.capture')
        call('scene.pick',revision=app_edit['revision'],x=40/frame['width'],y=20/frame['height'])
        until(app,lambda:w.play_selection.get('element')=='apply')
        held=call('preview.snapshot')
        widget=w.play_selection['widget']
        patches.clear()
        call('scene.hud.edit',revision=app_edit['revision'],layout=layout,element='apply',property='text',value='Done')
        until(app,lambda:any(m.get('applied') for m in patches))
        state=call('preview.snapshot')
        assert state['frame']==held['frame']
        assert state['ui']['widgets'][widget]['elements']['apply']['text']=='Done'
        patches.clear()
        w.actions['Undo'].trigger()
        until(app,lambda:any(m.get('applied') for m in patches))
        restored=call('preview.snapshot')
        assert restored['frame']==held['frame']
        assert restored['ui']['widgets'][widget]['elements']['apply']['text']=='Apply'
    finally:
        if w.runtime.active:
            w.runtime.shutdown()
            until(app, lambda: not w.runtime.active)
        w.dirty = False
        w.close()
