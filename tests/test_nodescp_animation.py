"""Exercise TRS editing through the registered Qt plugin and its CLI."""
import pytest
from PySide6.QtCore import QSettings

from editor.core.animation_keys import Track, read_tracks
from editor.core.assets import model_document
from editor.core.document import create_project, load_project
from editor.core.scene import entity
from editor.ui.main_window import MainWindow
from tests.test_nodescp import request
from tools.animation_fixture import rig, write


@pytest.fixture
def editor(app, tmp_path):
    project = create_project(tmp_path / 'game', 'Motion')
    window = MainWindow(project, QSettings(str(tmp_path / 'prefs.ini'), QSettings.IniFormat))
    try:
        window.plugins.enable('nodescp')
        yield window, window.plugins.plugins['nodescp'].instance
    finally:
        window.dirty = False
        window.close()


def place(window, service, mode='external', static=False):
    root = window.project_path.parent
    doc, binary = rig()
    if static:
        del doc['animations']
    source = write(root / 'assets/models', doc, binary, mode)
    mesh = source.relative_to(root).as_posix()
    edits = [dict(op='entity.put', id=name, properties=dict(mesh=mesh)) for name in ('actor', 'other')]
    service.dispatch('edit.apply', dict(revision=service.revision(), operations=edits))
    return source


@pytest.mark.parametrize('mode', ['glb', 'external'])
def test_animation_cli_preview_apply_undo_save(app, editor, mode):
    window, service = editor
    root = window.project_path.parent
    source = place(window, service, mode)
    original = {p: p.read_bytes() for p in source.parent.iterdir() if p.is_file()}

    def call(method, **params):
        reply = request(app, service.endpoint, method, **params)
        assert 'result' in reply, reply
        return reply['result']

    schema = call('describe')
    assert 'animation.read' in schema['methods'] and 'animation.set' in schema['operations']
    assert schema['animation']['max_keys'] == 16384
    current = call('animation.read', id='actor', clip='Linear')
    assert current['clips'][-1] == dict(name='Step (2)', duration=0)
    assert [node['node'] for node in current['nodes']] == [0, 1, 2]
    assert current['nodes'][1]['translation'] == [1, 0, 0]
    assert current['tracks'][0]['keys'][1] == [2, 5, 0, 0]
    track = dict(node=1, path='translation', interpolation='STEP', keys=[[4, 1, 5, 0], [0, 1, 0, 0]])
    op = dict(op='animation.set', id='actor', source=current['source'], clip='Linear', tracks=[track])
    params = dict(revision=current['revision'], operations=[op])
    stack = window.adapter.graph.undo_stack()
    count = stack.count()
    preview = call('edit.preview', **params)
    result = preview['elements']['0']
    assert result['duration'] == 4 and result['keys'] == 4
    assert preview['changes']['entities']['updated'] == ['actor']
    assert result['mesh'] in preview['changes']['files']['added']
    copy = root / result['mesh']
    assert not copy.parent.exists() and stack.count() == count
    assert service.revision() == current['revision']
    applied = call('edit.apply', **params)
    assert applied['elements'] == preview['elements'] and stack.count() == count + 1
    assert 'revision' in request(app, service.endpoint, 'edit.apply', **params)['error']
    assert copy.is_file() and all(path.read_bytes() == data for path, data in original.items())
    assert model_document(copy)['animations'][1:] == model_document(source)['animations'][1:]
    if mode == 'external':
        assert (copy.parent / 'animation data.bin').read_bytes() == original[source.parent / 'animation data.bin']
    after = call('animation.read', id='actor', clip='Linear')
    assert after['tracks'][0] == dict(track, keys=sorted(track['keys']))
    assert after['tracks'][1] == current['tracks'][1]
    assert after['source'] != current['source']
    stack.undo()
    assert service.revision() == current['revision'] and copy.exists()
    stack.redo()
    assert call('project.save', revision=applied['revision'])['saved']
    scene = load_project(window.project_path)[2]
    assert entity(scene, 'actor')['mesh'] == result['mesh']
    assert entity(scene, 'other')['mesh'] == current['mesh']
    assert read_tracks(copy, model_document(copy), 0)[1, 'translation'].keys[-1] == (4, 1, 5, 0)


def test_cubic_cli_roundtrip(app, editor):
    window, service = editor
    source = place(window, service, 'glb')
    schema = request(app, service.endpoint, 'describe')['result']['animation']
    assert 'CUBICSPLINE' in schema['interpolation'] and 'incoming' in schema['cubic_key']
    current = request(app, service.endpoint, 'animation.read', id='actor', clip='Cubic')['result']
    translation, = current['tracks']
    assert translation['keys'][0] == [0, 1, 0, 0, 0, 0, 0, 4, 0, 0]
    del translation['interpolation']  # Updating an existing track retains its mode.
    translation['keys'][1][4] = -3
    scale = dict(node=1, path='scale', interpolation='CUBICSPLINE',
                 keys=[[2, 2, 1, 1, 1, 0, 0, 0, 0, 0], [0, 1, 1, 1, 0, 0, 0, 3, 0, 0]])
    op = dict(op='animation.set', id='actor', source=current['source'], clip='Cubic', tracks=[translation, scale])
    params = dict(revision=current['revision'], operations=[op])
    preview = request(app, service.endpoint, 'edit.preview', **params)['result']
    output = window.project_path.parent / preview['elements']['0']['mesh']
    assert not output.exists()
    applied = request(app, service.endpoint, 'edit.apply', **params)['result']
    assert applied['elements'] == preview['elements']
    after = request(app, service.endpoint, 'animation.read', id='actor', clip='Cubic')['result']
    assert after['tracks'] == [dict(translation, interpolation='CUBICSPLINE'), dict(scale, keys=sorted(scale['keys']))]
    assert source.is_file() and output.is_file() and output != source
    window.adapter.graph.undo_stack().undo()
    assert service.revision() == current['revision']


def test_create_clip_and_edit_new_copy(editor):
    window, service = editor
    root = window.project_path.parent
    source = place(window, service, 'embedded', static=True)
    current = service.dispatch('animation.read', dict(id='actor'))
    assert current['clips'] == []
    rotate = dict(node=0, path='rotation', interpolation='STEP', keys=[[0, 0, 0, 0, 2]])
    scale = dict(node=1, path='scale', keys=[[0, 1, 1, 1]])
    op = dict(op='animation.set', id='actor', source=current['source'], create=True,
              clip='Turn', tracks=[rotate, scale])
    first = service.dispatch('edit.apply', dict(revision=current['revision'], operations=[op]))
    model = root / first['elements']['0']['mesh']
    assert 'animations' not in model_document(source)
    assert read_tracks(model, model_document(model), 0)[0, 'rotation'] == Track('STEP', [(0, 0, 0, 0, 1)])
    previous = model.read_bytes()
    current = service.dispatch('animation.read', dict(id='actor', clip='Turn'))
    edits = [dict(node=0, path='rotation', keys=[[1, 0, 0, 2, 0]]), dict(scale, keys=[])]
    edit = dict(op, create=False, source=current['source'], tracks=edits)
    second = service.dispatch('edit.apply', dict(revision=current['revision'], operations=[edit]))
    new = root / second['elements']['0']['mesh']
    assert new != model and model.read_bytes() == previous
    assert read_tracks(new, model_document(new), 0) == {(0, 'rotation'): Track('STEP', [(1, 0, 0, 1, 0)])}


def test_invalid_animation_and_failed_commit_leave_no_files(app, editor, monkeypatch):
    window, service = editor
    root = window.project_path.parent
    source = place(window, service)
    dependency = source.parent / 'animation data.bin'
    nested = source.parent / 'data/motion'
    nested.mkdir(parents=True)
    dependency = dependency.rename(nested / dependency.name)
    source.write_text(source.read_text().replace('animation%20data.bin', 'data/motion/animation%20data.bin'))
    current = service.dispatch('animation.read', dict(id='actor'))
    track = dict(node=1, path='translation', keys=[[0, 1, 2, 3]])
    op = dict(op='animation.set', id='actor', source=current['source'], clip='Step', tracks=[track])
    params = dict(revision=current['revision'], operations=[op])
    before = set((root / 'assets').rglob('*'))
    stack = window.adapter.graph.undo_stack()
    count = stack.count()
    for invalid in [
        dict(op, create=True), dict(op, clip='missing'), dict(op, clip='Cubic'),
        dict(op, tracks=[track, track]), dict(op, tracks=[dict(track, node=True)]),
        dict(op, tracks=[dict(track, node=3)]), dict(op, tracks=[dict(track, keys=[])]),
        dict(op, tracks=[dict(track, keys=[[0, False, 1, 2]])]),
        dict(op, tracks=[dict(track, interpolation='invalid')]),
        dict(op, tracks=[dict(track, keys=[[1, 0, 0, 0], [1.00000001, 1, 0, 0]])]),
    ]:
        with pytest.raises(ValueError, match='Operation 1'):
            service.dispatch('edit.apply', dict(params, operations=[invalid]))
    with pytest.raises(ValueError, match='Operation 2'):
        service.dispatch('edit.apply', dict(params, operations=[op, dict(op='unknown')]))
    original = dependency.read_bytes()
    dependency.write_bytes(original + b'changed')
    assert 'Model changed' in request(app, service.endpoint, 'edit.apply', **params)['error']
    dependency.write_bytes(original)
    assert set((root / 'assets').rglob('*')) == before

    def fail(*args):
        assert (root / 'assets/rig-animated/data/motion/animation data.bin').read_bytes() == original
        raise RuntimeError('late failure')

    monkeypatch.setattr(window, 'push_scene', fail)
    with pytest.raises(RuntimeError, match='late failure'):
        service.dispatch('edit.apply', params)
    assert service.revision() == current['revision'] and stack.count() == count
    assert set((root / 'assets').rglob('*')) == before


def test_animation_limits_and_project_paths(editor, monkeypatch):
    window, service = editor
    root = window.project_path.parent
    source = place(window, service, 'glb')
    current = service.dispatch('animation.read', dict(id='actor'))
    track = dict(node=1, path='translation', keys=[[0, 1, 2, 3]])
    op = dict(op='animation.set', id='actor', source=current['source'], clip='Linear', tracks=[track])
    params = dict(revision=current['revision'], operations=[op])
    with pytest.raises(ValueError, match='Combine track edits'):
        service.dispatch('edit.preview', dict(params, operations=[op, op]))
    with monkeypatch.context() as patch:
        patch.setattr('editor.plugins.animation.MAX_BATCH_BYTES', source.stat().st_size)
        with pytest.raises(ValueError, match='Split animation edits'):
            service.dispatch('edit.apply', params)
    (root / 'outside.glb').write_bytes(source.read_bytes())
    outside = dict(op='entity.put', id='actor', properties=dict(mesh='outside.glb'))
    with pytest.raises(ValueError, match='under assets'):
        service.dispatch('edit.apply', dict(params, operations=[outside, op]))
    assert service.revision() == current['revision'] and not (root / 'assets/rig-animated').exists()
