"""NodeSCP profile edits exercise the external CLI, Qt undo and staged glTF assets."""
from copy import deepcopy

import pytest
from PySide6.QtCore import QSettings

from editor.core.app_starters import create_starter_project
from editor.core.document import load_project
from editor.core.primitives import store_mesh
from editor.core.profile_mesh import profile_mesh, profile_settings
from editor.core.scene import entity
from editor.ui.main_window import MainWindow
from tests.test_nodescp import request


OUTLINE = [[-.25, -.25], [.25, -.25], [.25, .25], [-.25, .25]]
PATH = [[0, 0, 0], [0, 2, 0]]
SECTION = [[.3, 0], [.5, .4], [.2, 1]]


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


def test_profiles_cli_preview_apply_edit_and_reopen(app, editor):
    window, service = editor
    project = window.project_path
    root = project.parent

    def call(method, **params):
        result = request(app, service.endpoint, method, **params)
        assert 'result' in result, result
        return result['result']

    schema = call('describe')
    assert {'profile.add', 'profile.set', 'weather.set'} <= schema['operations'].keys()
    assert schema['profiles']['modes'] == ['Extrude', 'Sweep', 'Revolve']
    assert 'storm' in schema['weather']['kinds']
    assert 'zones' in schema['weather']['optional']
    assert schema['weather']['zones']['max_items'] == 8
    assert schema['weather']['zones']['axes'] == ['x', 'z']
    initial = call('project.read', section='scene')
    material = initial['scene']['material_assets'][0]['id']
    pole = dict(op='profile.add', id='pole', mode='Extrude', profile=OUTLINE, path=PATH)
    weather = dict(kind='storm', intensity_variable='rain', particles=256,
                   zones=[dict(min=[0, -1], max=[5, 2], dry_seconds=12, surface=.4)])
    edits = [
        pole, dict(pole, id='other', position=[2, 0, 0], material=material),
        dict(op='profile.add', id='pipe', mode='Sweep', profile=OUTLINE, path=[*PATH, [1, 3, 0]], detail=5),
        dict(op='profile.add', id='vase', mode='Revolve', profile=SECTION, parent='pole'),
        dict(op='variable.set', name='rain', value=.7), dict(op='weather.set', weather=weather),
    ]
    stack = window.adapter.graph.undo_stack()
    preview = call('edit.preview', revision=initial['revision'], operations=edits)
    assert preview['changes']['weather'] == dict(before=None, after=weather)
    assert len(preview['changes']['files']['added']) == 3
    pole_result = preview['elements']['0']
    assert pole_result['mesh'] == preview['elements']['1']['mesh']
    assert pole_result['bounds'] == dict(min=[-.25, 0, -.25], max=[.25, 2, .25])
    assert pole_result['triangles'] == 12 and pole_result['vertices'] == 16
    assert not (root / 'assets/procedural').exists()
    assert stack.count() == 0 and call('project.read', section='scene') == initial
    applied = call('edit.apply', revision=initial['revision'], operations=edits)
    assert call('project.read', section='scene')['scene']['features']['3d']['weather'] == weather
    assert applied['elements'] == preview['elements']
    assert len(list((root / 'assets/procedural').glob('*.gltf'))) == 3
    assert profile_settings(root, applied['elements']['2']['mesh']) == ('Sweep', OUTLINE, edits[2]['path'], 5)
    assert profile_settings(root, applied['elements']['3']['mesh']) == ('Revolve', SECTION, [], 16)
    settings = call('profile.read', id='other')
    assert settings['mode'] == 'Extrude' and settings['path'] == PATH
    assert settings['revision'] == applied['revision']
    updated_path = [[0, 0, 0], [0, 4, 0]]
    change = [dict(op='profile.set', id='other', path=updated_path), dict(op='weather.set', weather=None)]
    preview = call('edit.preview', revision=applied['revision'], operations=change)
    assert preview['changes']['entities']['updated'] == ['other']
    assert preview['changes']['weather'] == dict(before=weather, after=None)
    result = call('edit.apply', revision=applied['revision'], operations=change)
    replacement = result['elements']['0']['mesh']
    assert replacement != pole_result['mesh'] and stack.count() == 2
    assert profile_settings(root, replacement) == ('Extrude', OUTLINE, updated_path, 16)
    stale = request(app, service.endpoint, 'edit.apply', revision=applied['revision'], operations=change)
    assert 'revision' in stale['error']
    stack.undo()
    assert service.revision() == applied['revision']
    assert 'files' not in call('edit.preview', revision=applied['revision'], operations=change)['changes']
    stack.redo()
    assert call('project.save', revision=result['revision'])['saved']
    scene = load_project(project)[2]
    assert 'weather' not in scene['features']['3d']
    assert entity(scene, 'pole')['mesh'] == pole_result['mesh']
    other = entity(scene, 'other')
    assert other['mesh'] == replacement and other['material']['asset'] == material
    assert other['position'] == [2, 0, 0]


def test_batch_reuse_intermediate_and_editor_generated_files(editor, monkeypatch):
    from editor.plugins import authoring
    window, service = editor
    root = window.project_path.parent
    expected = store_mesh(root, 'procedural', 'revolve', profile_mesh('Revolve', SECTION, [], 12))
    before = (root / expected).stat().st_mtime_ns
    calls = []
    bake = authoring.profile_file

    def count(*recipe):
        calls.append(recipe)
        return bake(*recipe)

    monkeypatch.setattr(authoring, 'profile_file', count)
    original = dict(op='profile.add', id='first', mode='Revolve', profile=SECTION)
    edits = [original, dict(op='profile.set', id='first', detail=12), dict(original, id='second', detail=12)]
    result = service.dispatch('edit.apply', dict(revision=service.revision(), operations=edits))
    assert len(calls) == 2
    assert result['elements']['1']['mesh'] == result['elements']['2']['mesh'] == expected
    assert not (root / result['elements']['0']['mesh']).exists()
    assert (root / expected).stat().st_mtime_ns == before
    again = dict(revision=service.revision(), operations=[edits[1]])
    assert service.dispatch('edit.preview', again)['changes'] == {}
    service.dispatch('edit.apply', again)
    assert window.adapter.graph.undo_stack().count() == 1


def test_bad_profile_batch_and_late_commit_roll_back(editor, monkeypatch):
    window, service = editor
    root = window.project_path.parent
    before = deepcopy(window.scene)
    create = dict(op='profile.add', id='shape', mode='Extrude', profile=OUTLINE, path=PATH)
    edit = dict(op='profile.set', id='shape')
    for invalid in [
        create, dict(edit, id='missing'), dict(edit, id='cube'), dict(edit, mode='bogus'),
        dict(create, id='extra', scale=[1, 0, 1]),
        dict(edit, path=[PATH[0]]), dict(edit, profile=[[0, 0], [1, 0], [2, 0]]),
        dict(edit, detail=True), dict(edit, detail=65), dict(edit, path=[PATH[0], PATH[0]]),
        dict(edit, mode='Revolve', profile=[[-1, 0], [1, 2]]),
        dict(edit, mode='Revolve', profile=SECTION, path=PATH),
        dict(op='weather.set', weather={'kind': 'rain', 'invalid': 1}),
        dict(op='weather.set', weather={'kind': 'rain', 'particles': -1}),
        dict(op='weather.set', weather=dict(kind='rain', zones=[dict(min=[1, 1], max=[1, 3], dry_seconds=4)])),
    ]:
        params = dict(revision=service.revision(), operations=[create, invalid])
        for method in ['edit.preview', 'edit.apply']:
            with pytest.raises(ValueError):
                service.dispatch(method, params)
        assert window.scene == before and not (root / 'assets/procedural').exists()

    with monkeypatch.context() as patch:
        patch.setattr('editor.plugins.authoring.PROFILE_BATCH_BYTES', 128)
        with pytest.raises(ValueError, match='Split profile edits'):
            service.dispatch('edit.apply', dict(revision=service.revision(), operations=[create]))
    assert window.scene == before and not (root / 'assets/procedural').exists()

    def fail(*args):
        assert list((root / 'assets/procedural').glob('*.gltf'))
        raise RuntimeError('late commit failure')

    monkeypatch.setattr(window, 'push_scene', fail)
    with pytest.raises(RuntimeError, match='late commit failure'):
        service.dispatch('edit.apply', dict(revision=service.revision(), operations=[create]))
    assert window.scene == before and window.adapter.graph.undo_stack().count() == 0
    assert not (root / 'assets/procedural').exists()
