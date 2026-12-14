"""Exercise compact scene commands via the normal editor service."""
from pathlib import Path

import pytest

from editor.core.registry import ROOT
from editor.plugins.graph_text import ALIASES
from editor.plugins.inspect_scene import capture_plan
from editor.nodescp import stream_request
from tests.test_nodescp import request, until
from tests.test_nodescp_graph_text import editor


def test_draft_staging_uses_links_only_for_read_only_host(tmp_path, monkeypatch):
    import os
    from editor.plugins.nodescp import stage_draft_assets

    project = tmp_path / 'project'
    source = project / 'assets/old.mesh'
    source.parent.mkdir(parents=True)
    source.write_bytes(b'original')
    additions = {'assets/new.mesh': b'draft'}
    private = stage_draft_assets(project, tmp_path/'private', additions)
    assert not source.samefile(private/'assets/old.mesh')
    shared = stage_draft_assets(project, tmp_path/'shared', additions, read_only_host=True)
    assert (shared/'assets/new.mesh').read_bytes() == b'draft'
    assert (shared/'assets/old.mesh').read_bytes() == source.read_bytes()
    with pytest.raises(FileExistsError):
        stage_draft_assets(project, tmp_path/'collision', {'assets/old.mesh': b'draft'}, read_only_host=True)
    assert source.read_bytes() == b'original'

    def unsupported(*args):
        raise OSError('No hardlinks on this volume')

    monkeypatch.setattr(os, 'link', unsupported)
    fallback = stage_draft_assets(project, tmp_path/'fallback', additions, read_only_host=True)
    copied = fallback/'assets/old.mesh'
    assert not source.samefile(copied) and copied.read_bytes() == source.read_bytes()


def test_patch_hud_partial_edit_remove_and_undo(editor):
    from xml.etree import ElementTree as ET
    import json
    window, service = editor

    def apply(code):
        return service.dispatch('edit.apply', dict(revision=service.revision(), operations=code))

    def markup():
        return ET.fromstring(window.scene['ui_assets'][0]['rml'])

    apply("vars(life=2); hud.bar('hp','life',5,segments=5,x=12); hud.button('go','Vào chơi')")
    before = service.revision()
    apply("hud.patch('hp',color='#feb300',x=null); hud.patch('go',text='  Đi  ')")
    changed = service.revision()
    root = markup()
    args = json.loads(root.find(".//*[@id='ne-hud-hp']").get('data-ne-hud'))
    assert args == dict(op='hud.bar',id='hp',value='life',max=5,segments=5,color='#feb300')
    assert root.find(".//*[@id='go']").get('value') == '  Đi  '
    for code in ("hud.patch('hp',text='bad')", "hud.patch('go',enabled=2)",
                 "hud.patch('typo',x=2)", "hud.remove('typo')"):
        with pytest.raises(ValueError):
            apply(code)
        assert service.revision() == changed
    apply("hud.remove('go')")
    assert markup().find(".//*[@id='go']") is None
    assert markup().find(".//style[@data-ne-for='go']") is None
    window.actions['Undo'].trigger()
    assert service.revision() == changed
    window.actions['Undo'].trigger()
    assert service.revision() == before


def test_family_index_and_reference_search(editor):
    window, service = editor
    for workflow in ('all', '2d', '3d'):
        index = service.dispatch('nodes.catalog', dict(variants=True, workflow=workflow))
        ids = [s['id'] for family in index['families'] for s in family['variants']]
        expected = [s.id for s in window.adapter.available_specs() if workflow == 'all'
                    or s.workflow in ('shared', workflow)]
        assert len(ids) == len(set(ids)) == index['signatures']
        assert set(ids) == set(expected)
        assert index['total'] < len(ids) / 2
    assert service.dispatch('nodes.catalog', dict(query='get variable'))['families'][0]['count'] > 100
    create = service.dispatch('nodes.catalog', dict(query='create array', variants=True))
    assert create['families'][0]['name'] == 'Create Collection'
    assert create['signatures'] == 10
    assert all('Array' in v['name'] for v in create['families'][0]['variants'])
    for key, value in ALIASES.items():
        assert service.dispatch('nodes.search', dict(query=key))['nodes'][0]['id'] == value
    assert service.dispatch('nodes.search', dict(query='RAPIER.castRay'))['nodes'][0]['id'] == 11031
    assert service.dispatch('nodes.search', dict(query='RAPIER.World.castRay'))['nodes'][0]['id'] == 11031
    assert service.dispatch('nodes.search', dict(query='RAPIER.RigidBody.setAngvel'))['nodes'][0]['id'] == 11012
    sphere = service.dispatch('nodes.search', dict(query='THREE.SphereGeometry'))['commands'][0]
    assert sphere['call'] == 'mesh.sphere' and sphere['fixed'] == dict(shape='Sphere')
    assert 'shape' not in sphere['positional'] and 'body?' in sphere['fields']
    assert service.dispatch('nodes.search', dict(query='hud.patch'))['commands'][0]['positional'] == ['id']
    assert service.dispatch('nodes.search', dict(query='Blender.look'))['commands'][0]['method'] == 'preview.views'
    assert 'JointData.spring' in service.dispatch('nodes.search', dict(query='RAPIER.JointData.spring'))['limits']
    assert 'metallic' in service.dispatch('nodes.search', dict(query='THREE.MeshStandardMaterial'))['references'][0]['example']
    for term, command in [('THREE.PositionalAudio','audio.spatial'), ('RAPIER.JointData.revolute','joint.hinge'),
                          ('RAPIER.JointData.prismatic','joint.slider'), ('RAPIER.removeImpulseJoint','joint.remove')]:
        guide = service.dispatch('nodes.search', dict(query=term))['references'][0]
        assert guide['example'].startswith(command + '(')


SCENE = """vars(lives=3,score=0)
material.put('gold','#ffc347',metallic=.8,roughness=.25)
mesh.box('prop',[2,1,0],[2,2,2],'gold')
body.dynamic('prop','box')
collider.add('prop','sphere',position=[0,.5,0])
light.point('warm','#ffcc77',2)
camera.iso('lens')
hud.bar('hp','lives',3,segments=3)
hud.counter('points','score')
loaded()>>mount()
start>>impulse('prop',[0,1,0])"""


def test_single_call_scene_physics_hud_inspection_and_undo(editor):
    window, service = editor
    revision = service.revision()
    params = dict(revision=revision, operations=SCENE)
    preview = service.dispatch('edit.preview', params)
    assert 'gold' in preview['changes']['material_assets']['added']
    assert service.revision() == revision
    result = service.dispatch('edit.apply', params)
    assert result['elements'] == preview['elements']
    info = service.dispatch('scene.inspect', dict(id='prop', select=True))
    assert info['entity']['rigid_body']['shape'] == 'compound'
    assert info['bounds']['min'] == pytest.approx([1,0,-1])
    assert info['bounds']['max'] == pytest.approx([3,2,1])
    assert window.selected_entity_ids() == ['prop']
    window.actions['Undo'].trigger()
    assert service.revision() == revision
    window.actions['Redo'].trigger()
    assert service.revision() == result['revision']
    for code in ("body.put('prop',character={'step_height':-1})", "light.sun('a',color=float('nan'))",
                 "mesh.box('x');body.dynamic('x','sphere',radius=-1)", "hud.bar('x',**vars())",
                 "collider.add('prop','invalid')", "vars(x=1,x=2)", "graph.prune(merge=1)"):
        with pytest.raises(ValueError):
            service.dispatch('edit.apply', dict(revision=result['revision'], operations=code))
        assert service.revision() == result['revision']


def test_clean_up_undo_protected_nodes_and_typed_access(editor):
    window, service = editor
    code = """vars(a={'type':'int','value':1},score=0)
v=get('a')
start>>set('a',v)
update>>set('score',(1+2)*(1+2))
time()
time()
kept=wave()"""
    result = service.dispatch('edit.apply', dict(revision=service.revision(), operations=code))
    doc = window.adapter.document()
    assert next(n for n in doc['nodes'] if n['id']=='v')['type'] == 3101
    window.graph_debugger.entries()[window.scene_id, 'n5002_1']='Get Game Time'
    params = dict(revision=result['revision'], operations='graph.prune()')
    changes = service.dispatch('edit.preview', params)['changes']
    assert set(changes['nodes']['removed']) == {'n4001_2','n5002_2'}
    applied = service.dispatch('edit.apply', params)
    assert applied['elements']['0']['merged'] == {'n4001_2':'n4001_1'}
    assert service.dispatch('edit.preview', dict(params,revision=applied['revision']))['changes'] == {}
    window.actions['Undo'].trigger()
    assert window.adapter.document() == doc
    assert service.revision() == result['revision']


def test_cleanup_shares_clocks_and_readers_across_a_write(app, editor):
    window, service = editor
    code = """vars(score=3,first=0,last=0)
start>>sets(first=get('score'),score=7,last=get('score'))
update>>pos('player',[time(),time(),0])
graph.prune()"""
    revision = service.revision()
    plan = service.dispatch('edit.preview', dict(revision=revision, operations=code))
    assert plan['elements']['4']['merged'] == {'n3004_2': 'n3004_1', 'n5002_2': 'n5002_1'}
    if (ROOT/'build/node_preview.exe').exists():
        result = request(app, service.endpoint, 'preview.replay', revision=revision, draft=code,
                         frames=1, only=['variables.first', 'variables.last'])
        assert result['result'] == {'variables.first': 3, 'variables.last': 7}
    service.dispatch('edit.apply', dict(revision=revision, operations=code))
    window.actions['Undo'].trigger()
    assert service.revision() == revision


def test_inline_literals_keep_dynamic_inputs_named_nodes_breakpoints_and_undo(editor):
    window, service = editor
    code = """amount=n3001(4)
start>>pos('player',v3(n3001(2),3,9))>>sets(score=amount+n3001(7))
update>>pos('player',v3(time(),n3001(5),1))"""
    result = service.dispatch('edit.apply', dict(revision=service.revision(), operations=code))
    before = window.adapter.document()
    window.graph_debugger.entries()[window.scene_id, 'n3001_2'] = 'Float'
    params = dict(revision=result['revision'], operations='graph.prune(inline=true)')
    plan = service.dispatch('edit.preview', params)
    assert window.adapter.document() == before
    assert set(plan['elements']['0']['inlined']) == {'n3001_1', 'n3001_3', 'n4020_1'}
    changed = service.dispatch('edit.apply', params)
    nodes = {n['id']:n for n in window.adapter.document()['nodes']}
    assert 'amount' in nodes and 'n3001_2' in nodes
    assert [2,3,9] in nodes['n9002_1']['values'].values()
    assert nodes['n4020_2']['values']['Y'] == 5
    assert not service.dispatch('edit.preview', dict(params,revision=changed['revision']))['changes']
    window.actions['Undo'].trigger()
    assert window.adapter.document() == before


def test_short_function_calls_stay_editable_after_undo_and_reopen(editor):
    from editor.core.document import load_project
    from editor.core.projects import compile_project, project_snapshot

    window, service = editor
    revision = service.revision()
    code = """vars(score=0,alive={'type':'bool','value':False})
def earn(v,k=2):
    bonus=v*2
    return bonus+k
def celebrate(v):
    set('score',earn(v))
    set('alive',True)
start>>celebrate(5)"""
    params = dict(revision=revision, operations=code)
    staged = service.dispatch('edit.preview', params)
    assert service.revision() == revision
    assert len(staged['changes']['functions']['added']) == 2
    assert len(staged['changes']['nodes']['added']) == 1
    result = service.dispatch('edit.apply', params)
    assert result['elements'] == staged['elements']
    expected = compile_project(window.snapshot_project())
    window.actions['Undo'].trigger()
    assert service.revision() == revision and not window.adapter.functions
    window.actions['Redo'].trigger()
    assert service.revision() == result['revision']
    service.dispatch('project.save', dict(revision=result['revision']))
    doc = load_project(window.project_path)[1]
    assert compile_project(project_snapshot(window.project_path)) == expected
    assert any(n['id'] == 'bonus' for n in doc['functions'][0]['graph']['nodes'])
    for invalid in ('def earn(v): return v', 'def add(v): return v', 'def bad(x): return time()',
                    'def bad(x): return bad(x)', 'def bad(x): return x + missing',
                    'def bad(a): a=wave(2); return a', 'def bad(*args): return 1',
                    "def bad(v): set('score',v); return v"):
        with pytest.raises(ValueError):
            service.dispatch('edit.apply', dict(revision=result['revision'], operations=invalid))
        assert service.revision() == result['revision']


def test_stream_revision_and_capture_arguments(tmp_path):
    assert stream_request('read',None,None) == ('project.read',{})
    assert stream_request('validate','x',None) == ('project.validate',{})
    assert stream_request('save','x',None) == ('project.save',dict(revision='x'))
    with pytest.raises(ValueError):
        stream_request('save',None,None)
    for views in ([], ['iso']*7, [dict(path='a')], [dict(pitch=90)], [dict(distance=-2)]):
        with pytest.raises(ValueError):
            capture_plan(tmp_path,views)


def test_node_mode_preserves_wires_labels_and_debugger(editor):
    window, service = editor
    def edit(code):
        return service.dispatch('edit.apply', dict(revision=service.revision(), operations=code))

    edit("vars(score=0); calc=time()+2; update>>set('score',calc)")
    window.graph_debugger.entries()[window.scene_id, 'calc'] = 'calc'
    obj = next(n for n in window.adapter.graph.all_nodes() if n.get_property('stable_id')=='calc')
    obj.set_property('name','Speed factor')
    before = window.adapter.document()
    edit("node.mode('calc','Multiply')")
    after = window.adapter.document()
    assert after['links'] == before['links']
    result = next(n for n in after['nodes'] if n['id']=='calc')
    assert result['type'] == 4003 and result['values']['B'] == 2
    assert result['label'] == 'Speed factor'
    assert (window.scene_id,'calc') in window.graph_debugger.entries()
    with pytest.raises(ValueError):
        edit("node.mode('calc','Integer Add')")
    assert window.adapter.document() == after
    window.actions['Undo'].trigger()
    assert window.adapter.document() == before
    window.actions['Redo'].trigger()
    assert window.adapter.document() == after


@pytest.mark.skipif(not (ROOT/'build/node_preview.exe').is_file(), reason='Native replay required')
def test_replay_preview_phone_viewport_inherits_and_resets(app, editor):
    window, service = editor
    revision = service.revision()
    draft = "hud.button('go','Xác nhận'); loaded()>>mount()"
    path = 'ui.widgets.hud.elements.go.bounds'
    def replay(size, **extra):
        method, params = stream_request(dict(replay=2, draft=draft, only=[path],
                                             viewport=size, **extra), revision, None)
        return request(app, service.endpoint, method, **params)
    for bad in (None, [], [True, 3], [960,0], [1,16385]):
        assert 'error' in replay(bad)
    result = replay([390,780],restart=dict(frames=1))['result']
    assert result['first'][path] == pytest.approx([238,716,136,48], abs=1)
    assert result['first'] == result['restart']
    result = replay([960,540],restart=dict(frames=1, viewport=[720,540]))['result']
    assert result['first'][path] == pytest.approx([808,476,136,48], abs=1)
    assert result['restart'][path] == pytest.approx([568,476,136,48], abs=1)
    assert service.revision() == revision and not window.dirty


@pytest.mark.skipif(not (ROOT/'build/node_preview.exe').is_file(), reason='Native replay required')
def test_native_tap_tracks_layout_and_checks_hit_target(app, editor):
    window, service = editor
    revision = service.revision()
    code = """vars(clicked=false)
hud.button('go','Vào chơi')>>sets(clicked=true)
loaded()>>mount()"""

    def replay(extra='', **event):
        return request(app, service.endpoint, 'preview.replay', revision=revision, frames=2,
                       draft=code+extra, viewport=[390,780], ui=[dict(frame=0,tap='go',**event)],
                       restart=dict(frames=2,viewport=[960,540],ui=[dict(frame=1,tap='go',widget='hud')]),
                       only=['variables.clicked.value'])

    result = replay()['result']
    assert result['first'] == result['restart'] == {'variables.clicked.value': True}
    assert 'obscured' in replay("\nhud.button('over','Other',y=0)")['error']
    assert 'disabled' in replay("\nhud.button('go','Wait',enabled='clicked')")['error']
    assert 'error' in replay(type='move')
    assert service.revision() == revision and not window.dirty


@pytest.mark.skipif(not (ROOT/'build/node_preview.exe').is_file(), reason='Native replay required')
def test_native_draft_scene_and_graph_are_private(app, editor):
    window, service = editor
    root = window.project_path.parent
    revision = service.revision()
    files = {p.relative_to(root) for p in root.rglob('*')}
    reply = request(app, service.endpoint, 'preview.replay', revision=revision, frames=3, draft=SCENE)
    assert 'result' in reply, reply
    assert reply['result']['ui']['widgets']['hud']['elements']['hp']['value'] == 1
    assert service.revision() == revision
    assert not window.dirty and files == {p.relative_to(root) for p in root.rglob('*')}
    method, args = stream_request(dict(replay=2, only=['frame', 'variables.points'],
                                      draft="vars(points=3); update>>sets(points=var.points+var.points)"),
                                  revision, None)
    trial = request(app, service.endpoint, method, **args)
    assert trial['result'] == {'frame': 2, 'variables.points': 12}
    service.dispatch('edit.apply', dict(revision=revision, operations=SCENE))
    after = request(app, service.endpoint, 'preview.replay', revision=service.revision(), frames=3)['result']
    for key in ('variables','entities','ui'):
        assert after[key] == reply['result'][key]


@pytest.mark.skipif(not (ROOT/'build/node_view.exe').is_file(), reason='Windows GPU preview required')
def test_native_views_pause_and_hit_bounds(app,editor):
    window, service = editor
    window.show()
    service.dispatch('edit.apply',dict(revision=service.revision(),operations=SCENE))
    assert window.preview_executable(), 'Rebuild the native preview for this checkout'
    window.play()
    try:
        until(app,lambda:window.runtime.ready and window.runtime.state=='running')
        window.runtime.send('pause')
        until(app,lambda:window.runtime.state=='paused')
        def call(method,**params):
            reply=request(app,service.endpoint,method,**params)
            assert 'result' in reply,reply
            return reply['result']
        before=call('preview.snapshot')
        views=call('preview.views',views=['game',dict(preset='layers',focus='prop'),'top'])
        files=[Path(v['path']).read_bytes() for v in views['views']]
        assert len(set(files)) == 3 and all(data.startswith(b'BM') for data in files)
        assert views['widgets']['hud']['elements']['hp']['bounds'][2] > 0
        after=call('preview.snapshot')
        assert before['frame'] == after['frame'] == views['frame']
        assert before['variables'] == after['variables']
    finally:
        if window.runtime.ready:
            window.runtime.send('stop')
            until(app,lambda:window.runtime.state=='stopped')
