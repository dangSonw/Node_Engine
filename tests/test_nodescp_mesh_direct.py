"""Static mesh component edits through NodeSCP, including its external CLI."""
from hashlib import sha256

import numpy as np
import pytest
from PySide6.QtCore import QSettings

from editor.core.app_starters import create_starter_project
from editor.core.mesh_direct import open_mesh
from editor.core.scene import entity
from editor.ui.main_window import MainWindow
from tests.test_nodescp import request


@pytest.fixture
def editor(app, tmp_path):
    project = create_starter_project(tmp_path / 'World', 'World', 'sandbox')
    window = MainWindow(project, QSettings(str(tmp_path / 'prefs.ini'), QSettings.IniFormat))
    try:
        window.plugins.enable('nodescp')
        yield window, window.plugins.plugins['nodescp'].instance
    finally:
        window.dirty = False
        window.close()


def test_mesh_cli_preview_apply_undo_reopen(app, editor):
    window, service = editor
    root = window.project_path.parent
    source = root / entity(window.scene, 'cube')['mesh']
    original = source.read_bytes()

    def call(method, **params):
        reply = request(app, service.endpoint, method, **params)
        assert 'result' in reply, reply
        return reply['result']

    schema = call('describe')
    assert 'mesh.move' in schema['operations'] and 'mesh.read' in schema['methods']
    assert schema['mesh']['kinds'] == ['Vertex', 'Edge', 'Face']
    clones = [dict(op='entity.put', id=kind, properties=dict(mesh=source.relative_to(root).as_posix()))
              for kind in schema['mesh']['kinds']]
    revision = call('edit.apply', revision=service.revision(), operations=clones)['revision']
    stack = window.adapter.graph.undo_stack()
    count = stack.count()
    edits, expected = [], {}
    for size, kind in enumerate(schema['mesh']['kinds'], 1):
        read = call('mesh.read', id=kind, kind=kind, number=1)
        assert read['revision'] == revision and read['source'] == sha256(original).hexdigest()
        assert read['counts'] == dict(Vertex=8, Edge=18, Face=12)
        assert len(read['points']) == len(read['vertices']) == size
        mesh = open_mesh(root, read['mesh'])
        indices = np.array(read['vertices']) - 1
        assert np.array_equal(read['points'], mesh.points[indices])
        offset = [.125, .25, .0625]
        mesh.points[indices] += offset
        expected[kind] = mesh.points[mesh.groups]
        edits.append(dict(op='mesh.move', id=kind, kind=kind, source=read['source'], number=1, offset=offset))

    params = dict(revision=revision, operations=edits)
    preview = call('edit.preview', **params)
    assert len(preview['changes']['files']['added']) == 3
    assert not (root / 'assets/procedural').exists()
    assert stack.count() == count and revision == service.revision()
    applied = call('edit.apply', **params)
    assert applied['elements'] == preview['elements'] and stack.count() == count + 1
    assert 'revision' in request(app, service.endpoint, 'edit.apply', **params)['error']
    stack.undo()
    assert service.revision() == revision
    assert 'files' not in call('edit.preview', **params)['changes']
    stack.redo()
    assert call('project.save', revision=applied['revision'])['saved']
    window.open_project(window.project_path)
    for result in applied['elements'].values():
        kind = result['id']
        current = call('mesh.read', id=kind, kind=kind, number=1)
        assert current['mesh'] == result['mesh'] and result['mesh'].endswith('.glb')
        assert current['source'] == sha256((root / result['mesh']).read_bytes()).hexdigest()
        reopened = open_mesh(root, result['mesh'])
        assert np.array_equal(reopened.vertices, expected[kind])
    assert root / entity(window.scene, 'cube')['mesh'] == source and source.read_bytes() == original


def test_mesh_invalid_source_and_late_failure_are_atomic(editor, monkeypatch):
    window, service = editor
    root = window.project_path.parent
    selection = dict(id='cube', kind='Vertex', number=1)
    read = service.dispatch('mesh.read', selection)
    edit = dict(op='mesh.move', **selection, source=read['source'], offset=[.125, 0, 0])
    params = dict(revision=read['revision'], operations=[edit])
    preview = service.dispatch('edit.preview', params)
    path = root / preview['elements']['0']['mesh']
    with pytest.raises(ValueError, match='mesh.read'):
        service.dispatch('edit.apply', dict(params, operations=[edit, edit]))
    for change in [dict(kind='Other'), dict(number=False), dict(number=0), dict(number=9),
                   dict(offset=[True, 0, 0]), dict(offset=[0, 0]), dict(offset=[0, 0, 0]),
                   dict(offset=[1e8, 0, 0]), dict(source='stale')]:
        for method in ('edit.preview', 'edit.apply'):
            with pytest.raises(ValueError):
                service.dispatch(method, dict(params, operations=[dict(edit, **change)]))
    source = root / read['mesh']
    original = source.read_bytes()
    source.write_bytes(original + b' ')
    with pytest.raises(ValueError, match='mesh.read'):
        service.dispatch('edit.apply', params)
    source.write_bytes(original)
    with monkeypatch.context() as patch:
        patch.setattr('editor.plugins.scene_assets.MESH_BATCH_BYTES', 1)
        with pytest.raises(ValueError, match='Split mesh moves'):
            service.dispatch('edit.preview', params)
    assert not path.parent.exists()

    def fail(*args):
        assert path.is_file()
        raise RuntimeError('late commit')

    monkeypatch.setattr(window, 'push_scene', fail)
    with pytest.raises(RuntimeError, match='late commit'):
        service.dispatch('edit.apply', params)
    assert not path.parent.exists()
    path.parent.mkdir()
    path.write_bytes(b'changed')
    with pytest.raises(ValueError, match='modified'):
        service.dispatch('edit.apply', params)
    assert path.read_bytes() == b'changed'
    assert service.revision() == read['revision'] and window.adapter.graph.undo_stack().count() == 0
