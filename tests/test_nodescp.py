import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from time import monotonic, sleep

import pytest
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from editor.core.document import create_project, load_project
from editor.core.app_starters import create_starter_project
from editor.core.primitives import SHAPES, primitive_asset, primitive_settings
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


def test_external_scene_assets_undo_and_reopen(app, tmp_path):
    path = create_starter_project(tmp_path/'World', 'World', 'sandbox')
    prefs = QSettings(str(tmp_path/'prefs.ini'), QSettings.IniFormat)
    window = MainWindow(path, prefs)

    def call(method, **params):
        endpoint = window.plugins.plugins['nodescp'].instance.endpoint
        reply = request(app, endpoint, method, **params)
        assert 'result' in reply, reply
        return reply['result']

    try:
        window.plugins.enable('nodescp')
        schema = call('describe')
        assert schema['methods']['edit.preview'] == schema['methods']['edit.apply']
        assert schema['primitives']['shapes'] == list(SHAPES)
        assert {'primitive.add', 'sprite.add'} <= schema['operations'].keys()
        initial = call('project.read', section='scene')
        material = initial['scene']['material_assets'][0]['id']
        texture = 'assets/models/grid.png'
        assert texture in call('project.read', section='textures')['textures']
        edits = [
            dict(op='primitive.add', id='post', shape='Cylinder', segments=17, material=material,
                 solid=True, position=[2, 1, 0], scale=[1, 2, 1]),
            dict(op='sprite.add', id='sign', name='Sign', texture=texture, asset='sign_atlas',
                 columns=2, rows=2, frame=3, width=2, height=1, filter='linear', flip_x=True,
                 pivot=[.5, 0], sorting_order=3, parent='post', position=[0, .5, 0]),
            *score_edits(),
        ]
        def project_files():
            return {p: p.read_bytes() if p.is_file() else None for p in path.parent.rglob('*')}

        files = project_files()
        preview = call('edit.preview', revision=initial['revision'], operations=edits)
        assert preview['valid'] and preview['revision'] == initial['revision']
        assert preview['changes'] == {
            'entities': dict(added=['post', 'sign'], updated=[], removed=[]),
            'sprite_assets': dict(added=['sign_atlas'], updated=[], removed=[]),
            'nodes': dict(added=['award'], updated=[], removed=[]),
            'variables': dict(added=['score'], updated=[], removed=[]),
            'wires': dict(added=[{'from': ['start', 'Out'], 'to': ['award', 'In']}], removed=[]),
            'files': dict(added=[preview['elements']['0']['mesh']]),
        }
        assert call('project.read', section='scene') == initial
        assert window.adapter.graph.undo_stack().count() == 0 and not window.dirty
        assert project_files() == files
        edited = call('edit.apply', revision=initial['revision'], operations=edits)
        assert edited['elements'] == preview['elements']
        mesh = edited['elements']['0']['mesh']
        assert primitive_settings(path.parent, mesh) == ('Cylinder', 17)
        assert edited['elements']['1'] == dict(id='sign', asset='sign_atlas')
        assert window.adapter.graph.undo_stack().count() == 1
        stale = request(app, window.plugins.plugins['nodescp'].instance.endpoint, 'edit.apply',
                        revision=initial['revision'], operations=[dict(op='primitive.add', id='late', shape='Cone')])
        assert 'revision' in stale['error']
        assert not list((path.parent/'assets/primitives').glob('cone-*.gltf'))
        window.actions['Undo'].trigger()
        assert call('project.read')['revision'] == initial['revision']
        assert not window.dirty
        retry = call('edit.preview', revision=initial['revision'], operations=edits)
        assert 'files' not in retry['changes']  # Undo retains reusable meshes.
        assert window.adapter.graph.undo_stack().canRedo()
        window.actions['Redo'].trigger()
        assert call('project.validate')['valid']
        assert call('project.save', revision=edited['revision'])['saved']
        window.close()
        window = MainWindow(path, prefs)
        window.plugins.enable('nodescp')
        saved = call('project.read', section='scene')['scene']
        assert call('project.validate')['valid']
        post, sign = saved['entities'][-2:]
        assert post['mesh'] == mesh and (path.parent/mesh).is_file()
        assert post['material']['asset'] == material and post['rigid_body']['motion'] == 'static'
        assert post['scale'] == [1, 2, 1] and post['position'] == [2, 1, 0]
        assert sign['sprite'] == dict(asset='sign_atlas', frame=3, flip_x=True, flip_y=False)
        assert sign['parent'] == 'post' and sign['sorting_order'] == 3
        atlas = saved['sprite_assets'][0]
        assert atlas['texture'] == texture and atlas['pivot'] == [.5, 0] and atlas['filter'] == 'linear'
        assert saved['variables']['score'] == 0
    finally:
        window.dirty = False
        window.close()


def test_scene_asset_batch_failures_are_atomic(app, tmp_path, monkeypatch):
    path = create_starter_project(tmp_path/'Game', 'Game', '2d')
    root = path.parent
    texture = 'assets/textures/sheet.png'
    image = QImage(16, 8, QImage.Format_RGB32)
    image.fill(0)
    assert image.save(str(root/texture))
    (root/'assets/broken.png').write_bytes(b'bad')
    original = primitive_asset(root, 'Box')
    modified = primitive_asset(root, 'Torus')
    (root/modified).write_bytes(b'custom')
    files = {p: p.read_bytes() for p in (root/'assets').rglob('*') if p.is_file()}
    window = MainWindow(path, QSettings(str(tmp_path/'prefs.ini'), QSettings.IniFormat))
    try:
        window.plugins.enable('nodescp')
        service = window.plugins.plugins['nodescp'].instance
        revision = service.revision()
        create = dict(op='primitive.add', id='new', shape='Sphere')
        sprite = dict(op='sprite.add', id='ship', texture=texture)
        edits = [dict(op='primitive.add', id='existing', shape='Box'), create, sprite]
        for invalid in [
            dict(create, id='extra', segments=True), dict(create, id='extra', segments=129),
            dict(create, id='extra', shape='Unknown'), dict(create, id='extra', solid=1),
            dict(create, id='extra', position=[1]), dict(create, id='player'),
            dict(create, id='extra', scale=[0, 1, 1]), dict(create, id='extra', material='missing'),
            dict(sprite, id='bad', texture='assets/../sheet.png'),
            dict(sprite, id='bad', texture='assets/missing.png'),
            dict(sprite, id='bad', texture='assets/broken.png'),
            dict(sprite, id='bad', frame=1), dict(sprite, id='bad', columns=3),
            dict(create, id='extra', shape='Torus'),
        ]:
            for method in ('edit.preview', 'edit.apply'):
                with pytest.raises(ValueError):
                    service.dispatch(method, dict(revision=revision, operations=[*edits, invalid]))
            assert service.revision() == revision and not window.dirty
            assert window.adapter.graph.undo_stack().count() == 0
            assert {p: p.read_bytes() for p in (root/'assets').rglob('*') if p.is_file()} == files

        bad_wire = {'op':'wire.connect', 'from':['start','wrong'], 'to':['award','In']}
        for method in ('edit.preview', 'edit.apply'):
            reply = request(app, service.endpoint, method, revision=revision,
                            operations=[*edits, *score_edits(), bad_wire])
            assert 'problems' in reply and service.revision() == revision

        def fail_commit(*args):
            raise RuntimeError('Simulated failure after mesh installation')

        with monkeypatch.context() as patch:
            patch.setattr(window, 'push_scene', fail_commit)
            with pytest.raises(RuntimeError, match='Simulated failure'):
                service.dispatch('edit.apply', dict(revision=revision, operations=[*edits, *score_edits()]))
        assert service.revision() == revision and not window.dirty
        assert window.adapter.graph.undo_stack().count() == 0
        assert {p: p.read_bytes() for p in (root/'assets').rglob('*') if p.is_file()} == files
        assert service.dispatch('project.read', dict(section='textures'))['textures'] == ['assets/broken.png', texture]
        repeated = [dict(create, id='second'), dict(sprite, id='other')]
        result = service.dispatch('edit.apply', dict(revision=revision, operations=[*edits, *repeated]))
        assert result['elements']['0']['mesh'] == original
        assert result['elements']['2']['asset'] == window.scene['sprite_assets'][0]['id']
        assert result['elements']['1']['mesh'] == result['elements']['3']['mesh']
        assert len(list((root/'assets/primitives').glob('sphere-*.gltf'))) == 1
        assert result['elements']['2']['asset'] != result['elements']['4']['asset']
    finally:
        window.dirty = False
        window.close()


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
        params = dict(revision=info['revision'], function=fid,
                      operations=[dict(op='node.set', id=node['id'], values={'Value':8.0})])
        assert service.dispatch('edit.preview', params)['changes']['nodes']['updated'] == [node['id']]
        assert service.revision() == info['revision']
        service.dispatch('edit.apply', params)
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
    remove = [dict(op='node.remove', id='award')]
    assert 'revision' in call('edit.preview', revision=before, operations=remove)['error']
    changes = call('edit.preview', revision=after, operations=remove)['result']['changes']
    assert changes['nodes']['removed'] == ['award']
    assert changes['wires']['removed'] == [{'from': ['start', 'Out'], 'to': ['award', 'In']}]
    cancel = [dict(op='variable.set', name='score', value=3), score_edits()[0]]
    assert call('edit.preview', revision=after, operations=cancel)['result']['changes'] == {}
    assert w.dirty and w.adapter.graph.undo_stack().count() == 1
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
    preview = call('edit.preview', revision=current['revision'], operations=edits)['result']
    assert preview['changes']['ui_assets']['updated'] == [layout]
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
