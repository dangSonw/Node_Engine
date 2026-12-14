"""Project-wide model moves, stale inspection and recovery."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox

from editor.core import assets, model_move, projects
from editor.core.app_starters import create_starter_project
from editor.core.asset_report import asset_report
from editor.core.assets import model_digests, model_dependencies
from editor.core.document import load_project, save_json
from editor.core.functions import new_function
from editor.core.landscape import mesh_signature
from editor.core.model_move import move_model
from editor.core.prefabs import capture_prefab
from editor.core.primitives import store_mesh
from editor.core.profile_mesh import profile_mesh, profile_settings
from editor.core.projects import add_scene, compile_project, project_snapshot, scene_entries
from editor.ui.asset_browser import AssetInspector
from editor.ui.main_window import MainWindow
from tests.test_core import node, link
from tests.test_model_relink import inventory, wait_for_inspector
from tools.create_animated_robot import create as create_robot
from tools.create_texture_demo import create


def snapshot(path, old):
    manifest, _, _ = load_project(path)
    files = [path.parent / entry[key] for entry in scene_entries(manifest) for key in ('graph', 'scene')]
    state = project_snapshot(path)
    records = asset_report(path.parent, manifest, state.get('scenes', {'main': state}))
    return dict(expected={p: p.read_bytes() for p in [path, *files]}, digest=model_digests(path.parent, records)[old])


def test_inspector_moves_project_reopens_and_reverses(app, tmp_path, monkeypatch):
    root = tmp_path / 'game'
    project = create_starter_project(root, 'Viewer', 'viewer')
    old = 'assets/models/cube.gltf'
    new = 'assets/converted/cube & xanh.gltf'
    add_scene(project, 'extra')
    manifest, _, scene = load_project(project)
    prefab = capture_prefab(scene, 'player', 'Sample')
    scene['ui_assets'][0]['rml'] = scene['ui_assets'][0]['rml'].replace(
        '<body>', f'<body><!-- old ne-model="{old}" -->')
    scene['entities'][0]['collider_source'] = mesh_signature(root, old)
    scene['prefab_assets'] = [prefab]
    standalone = root / 'assets/prefabs/test.prefab.json'
    save_json(standalone, prefab)
    scene['features'] = {'3d': {'lod': dict(models={old: 'assets/models/low.gltf'}, screen_pixels={old: 20})}}
    (root / 'assets/models/low.gltf').write_bytes((root / old).read_bytes())
    save_json(root / 'scenes/main.json', scene)
    _, extra, second = load_project(project, 'extra')
    spawn = new_function('Make', [], [])
    spawn['graph']['nodes'].append(node('make', 8010, Mesh=old, Name=old))
    spawn['graph']['links'] = [link('entry', 'Out', 'make', 'In'), link('make', 'Out', 'return', 'In')]
    extra['functions'] = [spawn]
    extra['nodes'].append(node('spawn', 8010, Mesh=old, Name=old))
    extra['links'] = [link('loaded', 'Out', 'spawn', 'In')]
    second['entities'][0]['mesh'] = old
    second['features'] = {'3d': {'lod': dict(models={'assets/models/low.gltf': old})}}
    save_json(root / 'graphs/extra.json', extra)
    save_json(root / 'scenes/extra.json', second)
    original = project_snapshot(project)
    compile_project(original)
    settings = QSettings(str(tmp_path / 'settings.ini'), QSettings.IniFormat)
    window = MainWindow(project, settings)
    assert window.open_project(project, 'extra')
    dialog = AssetInspector(root, window.project, window.project_documents, old, settings, window)
    try:
        dialog.show()
        wait_for_inspector(app, dialog)
        assert dialog.move_model.isVisible()
        monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a, **kw: (str(root / new), ''))
        monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.Yes)
        dialog.move_model.click()
        wait_for_inspector(app, dialog)
        assert dialog.result() == QDialog.Accepted, dialog.details.text()
        assert not window.dirty and window.scene_id == 'extra'
        assert window.scene['entities'][0]['mesh'] == new
        assert new in [window.assets.item(i).data(Qt.UserRole) for i in range(window.assets.count())]
        state = project_snapshot(project)
        compile_project(state)
        first = state['scenes']['main']['scene']
        assert first['entities'][0]['collider_source'] == mesh_signature(root, new)
        assert first['prefab_assets'][0]['entities'][0]['mesh'] == new
        assert json.loads(standalone.read_bytes())['entities'][0]['mesh'] == new
        assert 'ne-model="assets/converted/cube &amp; xanh.gltf"' in first['ui_assets'][0]['rml']
        assert f'<!-- old ne-model="{old}" -->' in first['ui_assets'][0]['rml']
        assert first['features']['3d']['lod']['screen_pixels'] == {new: 20}
        assert first['features']['3d']['lod']['models'] == {new: 'assets/models/low.gltf'}
        assert state['scenes']['extra']['scene']['features']['3d']['lod']['models']['assets/models/low.gltf'] == new
        updated = state['scenes']['extra']['graph']
        for graph in (updated, updated['functions'][0]['graph']):
            values = graph['nodes'][-1]['values']
            assert values['Mesh'] == new and values['Name'] == old
        assert window.project['assets'] == [new]
        assert not (root / old).exists()
        assert window.adapter.graph.undo_stack().count() == 0
        assert window.last_model_move.original == old
        reverse = AssetInspector(root, window.project, window.project_documents, new, settings, window)
        try:
            reverse.show()
            wait_for_inspector(app, reverse)
            assert reverse.reverse_move.isVisible()
            monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a, **kw: pytest.fail('no path needed'))
            reverse.reverse_move.click()
            wait_for_inspector(app, reverse)
            assert reverse.result() == QDialog.Accepted, reverse.details.text()
            assert window.last_model_move is None
            assert window.scene_id == 'extra' and window.scene['entities'][0]['mesh'] == old
            assert window.adapter.graph.undo_stack().count() == 0
            assert not (root / new).exists()
        finally:
            reverse.close()
    finally:
        dialog.close()
        window.close()

    assert project_snapshot(project) == original
    assert load_project(project)[0] == manifest
    assert json.loads(standalone.read_bytes()) == prefab


@pytest.mark.parametrize('kind', ['string', 'concat', 'shared'])
def test_move_follows_strings_wired_to_spawn_mesh(tmp_path, kind):
    root = tmp_path / 'game'
    project = create_starter_project(root, 'Sandbox', 'sandbox')
    old, new = 'assets/models/ground.gltf', 'assets/moved/địa hình.gltf'
    manifest, _, scene = load_project(project)
    path_node = (node('path', 3003, Value=old) if kind == 'string'
                 else node('path', 3052, A='assets/models/', B='ground.gltf'))
    graph = dict(version=1, nodes=[node('start', 1001), path_node, node('spawn', 8010)],
                 links=[link('start', 'Out', 'spawn', 'In'), link('path', 'Value', 'spawn', 'Mesh')])
    if kind == 'shared':
        graph['links'].append(link('path', 'Value', 'spawn', 'Name'))
    save_json(root / scene_entries(manifest)[0]['graph'], graph)
    compile_project(project_snapshot(project))
    records = asset_report(root, manifest, {'main': dict(graph=graph, scene=scene)})
    assert 'main / Spawn Entity / spawn' in records[old].users
    if kind == 'shared':
        before = inventory(root)
        with pytest.raises(ValueError, match='shared string'):
            move_model(project, old, new, **snapshot(project, old))
        assert inventory(root) == before
        return
    assert not move_model(project, old, new, **snapshot(project, old))
    _, updated, _ = load_project(project)
    values = next(item['values'] for item in updated['nodes'] if item['id'] == 'path')
    assert (values['Value'] if kind == 'string' else values['A'] + values['B']) == new
    assert updated['links'] == graph['links']
    compile_project(project_snapshot(project))


def test_move_nested_choice_updates_both_spawns_and_nodescp_binding(tmp_path):
    root = tmp_path / 'game'
    project = create_starter_project(root, 'Sandbox', 'sandbox')
    old, new = 'assets/models/ground.gltf', 'assets/moved/địa hình.gltf'
    manifest, _, scene = load_project(project)
    scene['library_assets'] = {'sample': dict(id='sample', path=old, kind='3D', source='demo/ground')}
    alternate = 'assets/models/other.gltf'
    (root / alternate).write_bytes((root / old).read_bytes())
    graph = dict(version=1, nodes=[
        node('start', 1001), node('prefix', 3003, Value='assets/models/'),
        node('path', 3052, B='ground.gltf'),
        node('choice', 2103, **{'False': alternate}), node('condition', 3002, Value=True),
        node('first', 8010), node('second', 8010)], links=[
            link('start', 'Out', 'first', 'In'), link('first', 'Out', 'second', 'In'),
            link('prefix', 'Value', 'path', 'A'), link('path', 'Value', 'choice', 'True'),
            link('condition', 'Value', 'choice', 'Condition'),
            link('choice', 'Value', 'first', 'Mesh'), link('choice', 'Value', 'second', 'Mesh')])
    entry = scene_entries(manifest)[0]
    save_json(root / entry['graph'], graph)
    save_json(root / entry['scene'], scene)
    original = compile_project(project_snapshot(project))
    records = asset_report(root, manifest, {'main': dict(graph=graph, scene=scene)})
    for path in (old, alternate):
        assert {'main / Spawn Entity / first', 'main / Spawn Entity / second'} <= records[path].users
    assert not move_model(project, old, new, **snapshot(project, old))
    _, result, latest = load_project(project)
    assert result['links'] == graph['links']
    assert latest['library_assets']['sample']['path'] == new
    assert latest['library_assets']['sample']['source'] == 'demo/ground'
    assert {p for _, p, _, _ in model_move.spawn_mesh_inputs(result)} == {new, alternate}
    assert model_dependencies(root / alternate)[1].is_file()
    assert not move_model(project, new, old, **snapshot(project, new))
    assert compile_project(project_snapshot(project)) == original


def test_ambiguous_mesh_paths_are_listed_before_any_file_is_published(tmp_path, monkeypatch):
    root = tmp_path / 'game'
    project = create_starter_project(root, 'Sandbox', 'sandbox')
    old, new = 'assets/models/ground.gltf', 'assets/moved/new.gltf'
    manifest, _, scene = load_project(project)
    scene['variables'] = {'dynamic': {'type': 'string', 'value': old}}
    graph = dict(version=1, nodes=[node('start', 1001), node('source', 3103, Name='dynamic'),
        node('first', 8010), node('second', 8010)], links=[
            link('start', 'Out', 'first', 'In'), link('first', 'Out', 'second', 'In'),
            link('source', 'Value', 'first', 'Mesh'), link('source', 'Value', 'second', 'Mesh')])
    entry = scene_entries(manifest)[0]
    save_json(root / entry['graph'], graph)
    save_json(root / entry['scene'], scene)
    compile_project(project_snapshot(project))
    before = inventory(root)
    monkeypatch.setattr(model_move, '_commit_replacement', lambda *a, **kw: pytest.fail('published'))
    with pytest.raises(ValueError, match='main / source .*first, second.*runtime-dependent'):
        move_model(project, old, new, **snapshot(project, old))
    assert inventory(root) == before


@pytest.mark.parametrize('extension', ['glb', 'gltf'])
def test_shared_dependencies_and_destination_conflicts(tmp_path, extension):
    root = create(tmp_path / 'game')
    project = root / 'project.json'
    old = f'assets/board.{extension}'
    new = f'assets/next/panel.{extension}'
    manifest, _, scene = load_project(project)
    scene['entities'][0]['mesh'] = old
    manifest['assets'] = [old]
    save_json(project, manifest)
    save_json(root / manifest['scene'], scene)
    args = snapshot(project, old)
    conflict = root / 'assets/next/images/solid color.jpg'
    conflict.parent.mkdir(parents=True)
    conflict.write_bytes(b'different')
    before = inventory(root)
    with pytest.raises(ValueError, match='Different dependency'):
        move_model(project, old, new, **args)
    assert inventory(root) == before
    conflict.unlink()
    data = [file.read_bytes() for file in model_dependencies(root / old)]
    assert not move_model(project, old, new, **args)
    assert not (root / old).exists()
    assert [file.read_bytes() for file in model_dependencies(root / new)] == data
    assert conflict.read_bytes() == (root / 'assets/images/solid color.jpg').read_bytes()
    assert load_project(project)[2]['entities'][0]['mesh'] == new


def test_stale_document_and_save_rollback(tmp_path, monkeypatch):
    root = tmp_path / 'sandbox'
    project = create_starter_project(root, 'Sandbox', 'sandbox')
    old, new = 'assets/models/ground.gltf', 'assets/moved/grid.gltf'
    args = snapshot(project, old)
    before = inventory(root)
    real = projects._replace_document

    def fail(staged, destination, backup):
        if destination == project:
            raise OSError('manifest in use')
        real(staged, destination, backup)

    with monkeypatch.context() as patch:
        patch.setattr(projects, '_replace_document', fail)
        with pytest.raises(OSError, match='in use'):
            move_model(project, old, new, **args)
    assert inventory(root) == before
    scene = root / 'scenes/main.json'
    scene.write_bytes(scene.read_bytes() + b' ')
    with pytest.raises(ValueError, match='changed on disk'):
        move_model(project, old, new, **args)
    assert not (root / new).exists()


@pytest.mark.parametrize('rollback', [False, True])
@pytest.mark.parametrize('timing', ['model', 'texture', 'two_edits'])
def test_move_cleanup_keeps_concurrent_model_and_texture(tmp_path, monkeypatch, rollback, timing):
    root = tmp_path / 'sandbox'
    project = create_starter_project(root, 'Sandbox', 'sandbox')
    old, new = 'assets/models/ground.gltf', 'assets/moved/grid.gltf'
    model = root / (new if rollback else old)
    original = (root / old).read_bytes()
    pixels = (root / 'assets/models/grid.png').read_bytes()
    args = snapshot(project, old)
    save = model_move._save_json_documents
    compare = model_move._same_content

    def publish(*args, **kwargs):
        if timing == 'two_edits':
            model.write_bytes(original + b' ')
        if rollback:
            raise OSError('manifest locked')
        save(*args, **kwargs)

    def concurrent_write(first, second):
        same = compare(first, second)
        if first.suffix == ('.png' if timing == 'texture' else '.gltf'):
            model.write_bytes(original + b'  ')
        return same

    monkeypatch.setattr(model_move, '_save_json_documents', publish)
    monkeypatch.setattr(model_move, '_same_content', concurrent_write)
    if rollback:
        with pytest.raises(OSError, match='manifest locked') as failure:
            move_model(project, old, new, **args)
        report = str(failure.value)
    else:
        report = move_model(project, old, new, **args)
    assert model.read_bytes() == original + b'  '
    assert model.relative_to(root).as_posix() in report
    assert load_project(project)[2]['entities'][1]['mesh'] == (old if rollback else new)
    for name in (old, new):
        assert model_dependencies(root / name)[1].read_bytes() == pixels
    if timing == 'two_edits':
        recovered, = [path for path, data in inventory(root).items() if data == original + b' ']
        assert recovered.as_posix() in report


@pytest.mark.parametrize('uri', ['ground.gltf', 'GROUND.gltf'])
def test_move_preserves_other_model_buffer(tmp_path, uri):
    root = tmp_path / 'sandbox'
    project = create_starter_project(root, 'Sandbox', 'sandbox')
    old, new = 'assets/models/ground.gltf', 'assets/moved/grid.gltf'
    consumer = root / 'assets/models/other.gltf'
    if not (consumer.parent / uri).exists():
        pytest.skip('Case-sensitive filesystem')
    save_json(consumer, dict(asset={'version': '2.0'}, buffers=[
        dict(uri=uri, byteLength=(root / old).stat().st_size)]))
    before = inventory(root)
    with pytest.raises(ValueError, match='Another model uses'):
        move_model(project, old, new, **snapshot(project, old))
    assert inventory(root) == before
    assert model_dependencies(consumer)[1].samefile(root / old)


@pytest.mark.parametrize('first', [True, False])
def test_move_reuses_manifest_sidecar_once(tmp_path, first):
    root = tmp_path / 'sandbox'
    project = create_starter_project(root, 'Sandbox', 'sandbox')
    old, new = 'assets/models/ground.gltf', 'assets/moved/grid.gltf'
    image = 'assets/moved/grid.png'
    (root / image).parent.mkdir()
    pixels = (root / 'assets/models/grid.png').read_bytes()
    (root / image).write_bytes(pixels)
    manifest = load_project(project)[0]
    manifest['assets'].insert(0 if first else len(manifest['assets']), image)
    save_json(project, manifest)
    before = inventory(root)
    retained, history = model_move.move_model_with_history(project, old, new, **snapshot(project, old))
    assert not retained and history
    assets = load_project(project)[0]['assets']
    assert assets.count(image) == 1
    assert 'assets/models/grid.png' not in assets
    assert (root / image).read_bytes() == pixels
    assert model_dependencies(root / new)[1] == root / image
    result = model_move.move_model_with_history(project, new, old, reverse=history, **snapshot(project, new))
    assert result == ([], None)
    assert inventory(root) == before


def test_reverse_move_recovers_original_concat_pin_split(tmp_path):
    root = tmp_path / 'game'
    project = create_starter_project(root, 'Sandbox', 'sandbox')
    old, new = 'assets/models/ground.gltf', 'assets/moved/grid.gltf'
    graph = dict(version=1, nodes=[node('start', 1001), node('path', 3052, A='assets/model', B='s/ground.gltf'),
                                  node('spawn', 8010)],
                 links=[link('start', 'Out', 'spawn', 'In'), link('path', 'Value', 'spawn', 'Mesh')])
    graph_path = root / scene_entries(load_project(project)[0])[0]['graph']
    save_json(graph_path, graph)
    retained, history = model_move.move_model_with_history(project, old, new, **snapshot(project, old))
    assert not retained and history
    assert json.loads(graph_path.read_bytes()) != graph
    result = model_move.move_model_with_history(project, new, old, reverse=history, **snapshot(project, new))
    assert result == ([], None)
    assert json.loads(graph_path.read_bytes()) == graph
    compile_project(project_snapshot(project))


@pytest.mark.parametrize('changed', ['manifest', 'prefab', 'source', 'texture', 'old', 'old texture'])
def test_reverse_move_rejects_stale_history_and_occupied_paths(tmp_path, changed):
    root = tmp_path / 'game'
    project = create_starter_project(root, 'Sandbox', 'sandbox')
    old, new = 'assets/models/ground.gltf', 'assets/moved/grid.gltf'
    _, _, scene = load_project(project)
    prefab = root / 'assets/ground.prefab.json'
    save_json(prefab, capture_prefab(scene, scene['entities'][1]['id'], 'Ground'))
    _, history = model_move.move_model_with_history(project, old, new, **snapshot(project, old))
    assert history
    if changed == 'old':
        (root / old).write_bytes((root / new).read_bytes())
    elif changed == 'old texture':
        (root / 'assets/models/grid.png').write_bytes((root / 'assets/moved/grid.png').read_bytes())
    else:
        path = {'manifest': project, 'prefab': prefab, 'source': root/new,
                'texture': root/'assets/moved/grid.png'}[changed]
        path.write_bytes(path.read_bytes() + b' ')
    before = inventory(root)
    args = snapshot(project, new)
    with pytest.raises(ValueError):
        model_move.move_model_with_history(project, new, old, reverse=history, **args)
    assert inventory(root) == before


def test_reverse_move_detects_concurrent_source_edit_and_restores_documents(tmp_path, monkeypatch):
    root = tmp_path / 'game'
    project = create_starter_project(root, 'Sandbox', 'sandbox')
    old, new = 'assets/models/ground.gltf', 'assets/moved/grid.gltf'
    _, history = model_move.move_model_with_history(project, old, new, **snapshot(project, old))
    before = inventory(root)
    replace = projects._replace_document

    def change_source(staged, target, backup):
        replace(staged, target, backup)
        if target == project:
            (root/new).write_bytes(before[Path(new)] + b' ')

    monkeypatch.setattr(projects, '_replace_document', change_source)
    with pytest.raises(OSError, match='changed during reversal.*cleanup retained'):
        model_move.move_model_with_history(project, new, old, reverse=history, **snapshot(project, new))
    assert (root/new).read_bytes() == before[Path(new)] + b' '
    assert (root/old).read_bytes() == before[Path(new)]
    assert project.read_bytes() == before[project.relative_to(root)]
    assert load_project(project)[2]['entities'][1]['mesh'] == new
    assert model_dependencies(root/new)[1].read_bytes() == before[Path('assets/moved/grid.png')]


@pytest.mark.parametrize('timing', ['after_scene', 'replacing_manifest'])
def test_move_preserves_concurrent_manifest_edit(tmp_path, monkeypatch, timing):
    root = tmp_path / 'sandbox'
    project = create_starter_project(root, 'Sandbox', 'sandbox')
    old, new = 'assets/models/ground.gltf', 'assets/moved/grid.gltf'
    scene = root / 'scenes/main.json'
    if os.name != 'nt' and timing == 'replacing_manifest':
        try:
            os.link(project, tmp_path / 'probe')
        except OSError:
            pytest.skip('Requires hard links for detecting writes inside replace')
    args = snapshot(project, old)
    edited = json.loads(args['expected'][project])
    edited['name'] = 'External edit'
    real = projects._replace_document
    injected = False

    def edit(staged, destination, backup):
        nonlocal injected
        trigger = scene if timing == 'after_scene' else project
        if destination == trigger and not injected:
            injected = True
            project.write_text(json.dumps(edited), encoding='utf-8')
        real(staged, destination, backup)

    monkeypatch.setattr(projects, '_replace_document', edit)
    with pytest.raises(ValueError, match='changed on disk'):
        move_model(project, old, new, **args)
    assert injected and load_project(project)[0] == edited
    assert scene.read_bytes() == args['expected'][scene]
    assert model_dependencies(root / old)


@pytest.mark.skipif(os.name != 'nt', reason='Windows publication without hard links')
@pytest.mark.parametrize('method', ['in_place', 'rename'])
def test_move_rejects_edit_during_replacement_without_hardlinks(tmp_path, monkeypatch, method):
    root = tmp_path / 'sandbox'
    project = create_starter_project(root, 'Sandbox', 'sandbox')
    old, new = 'assets/models/ground.gltf', 'assets/moved/grid.gltf'
    args = snapshot(project, old)
    edited = dict(json.loads(args['expected'][project]), name='Edited elsewhere')
    replace = projects._replace_document

    def mutate(staged, target, backup):
        if target == project:
            if method == 'rename':
                replacement = tmp_path / 'external.nen'
                replacement.write_text(json.dumps(edited), encoding='utf8')
                os.replace(replacement, project)
            else:
                project.write_text(json.dumps(edited), encoding='utf8')
        replace(staged, target, backup)

    def no_link(*args):
        raise OSError('Hard links not supported')

    monkeypatch.setattr(os, 'link', no_link)
    monkeypatch.setattr(projects, '_replace_document', mutate)
    with pytest.raises(ValueError, match='changed on disk'):
        move_model(project, old, new, **args)
    assert json.loads(project.read_bytes()) == edited
    assert load_project(project)[2]['entities'][1]['mesh'] == old
    assert model_dependencies(root / old)
    assert not list(root.rglob('*.tmp'))


@pytest.mark.skipif(os.name != 'nt', reason='Windows file sharing and backup behavior')
def test_move_fails_cleanly_on_a_locked_manifest_then_retries_without_hardlinks(tmp_path, monkeypatch):
    root = tmp_path / 'sandbox'
    project = create_starter_project(root, 'Sandbox', 'sandbox')
    old, new = 'assets/models/ground.gltf', 'assets/địa hình/grid.gltf'
    args = snapshot(project, old)
    before = inventory(root)

    def no_link(*args):
        raise OSError('Hard links not supported')

    monkeypatch.setattr(os, 'link', no_link)
    with project.open('rb'), pytest.raises(OSError) as error:
        move_model(project, old, new, **args)
    assert error.value.winerror == 32  # ERROR_SHARING_VIOLATION
    assert inventory(root) == before
    assert not move_model(project, old, new, **args)
    assert load_project(project)[2]['entities'][1]['mesh'] == new
    assert model_dependencies(root / new)[1].read_bytes() == before[Path('assets/models/grid.png')]
    assert not list(root.rglob('*.tmp'))


@pytest.mark.skipif(os.name != 'nt', reason='ReplaceFileW may have already moved the original')
@pytest.mark.parametrize('occupied', [False, True])
def test_move_restores_interrupted_windows_replacement(tmp_path, monkeypatch, occupied):
    root = tmp_path / 'sandbox'
    project = create_starter_project(root, 'Sandbox', 'sandbox')
    old, new = 'assets/models/ground.gltf', 'assets/moved/grid.gltf'
    args = snapshot(project, old)
    before = inventory(root)
    replace = projects._replace_document
    edited = dict(json.loads(args['expected'][project]), name='External edit')

    def interrupt(staged, target, backup):
        if target == project:
            os.rename(target, backup)
            if occupied:
                target.write_text(json.dumps(edited), encoding='utf8')
            raise OSError('Replacement failed after displacing manifest')
        replace(staged, target, backup)

    monkeypatch.setattr(projects, '_replace_document', interrupt)
    with pytest.raises(OSError, match='needs recovery' if occupied else 'Replacement failed') as error:
        move_model(project, old, new, **args)
    if occupied:
        assert load_project(project)[0] == edited
        backup, = root.glob(project.name + '.*.backup.tmp')
        assert backup.read_bytes() == args['expected'][project] and str(backup) in str(error.value)
        assert load_project(project)[2]['entities'][1]['mesh'] == old
        assert all(model_dependencies(root / name) for name in (old, new))
    else:
        assert inventory(root) == before


def test_move_rechecks_unmodified_graph_after_publication_without_hardlinks(tmp_path, monkeypatch):
    root = tmp_path / 'sandbox'
    project = create_starter_project(root, 'Sandbox', 'sandbox')
    old, new = 'assets/models/ground.gltf', 'assets/moved/grid.gltf'
    graph = root / 'graphs/gameplay.json'
    args = snapshot(project, old)
    edited = json.loads(args['expected'][graph])
    edited['nodes'].append(node('external', 8010, Mesh=old))
    real = projects._replace_document

    def no_link(*args):
        raise OSError('Hard links not supported')

    def edit(staged, destination, backup):
        real(staged, destination, backup)
        if destination == project:
            graph.write_text(json.dumps(edited), encoding='utf-8')

    if os.name == 'nt':
        # On POSIX, installing the new model itself requires link support.
        monkeypatch.setattr(os, 'link', no_link)
    monkeypatch.setattr(projects, '_replace_document', edit)
    with pytest.raises(ValueError, match='changed on disk'):
        move_model(project, old, new, **args)
    assert json.loads(graph.read_bytes()) == edited
    assert project.read_bytes() == args['expected'][project]
    assert load_project(project)[2]['entities'][1]['mesh'] == old
    assert model_dependencies(root / old)


def test_move_retains_concurrently_edited_scene_on_rollback(tmp_path, monkeypatch):
    root = tmp_path / 'sandbox'
    project = create_starter_project(root, 'Sandbox', 'sandbox')
    old, new = 'assets/models/ground.gltf', 'assets/moved/grid.gltf'
    scene = root / 'scenes/main.json'
    args = snapshot(project, old)
    real = projects._replace_document

    def fail(staged, destination, backup):
        if destination == project:
            edited = json.loads(scene.read_bytes())
            edited['entities'][1]['name'] = 'External edit'
            scene.write_text(json.dumps(edited), encoding='utf-8')
            raise OSError('manifest in use')
        real(staged, destination, backup)

    monkeypatch.setattr(projects, '_replace_document', fail)
    with pytest.raises(OSError, match='rollback needs recovery'):
        move_model(project, old, new, **args)
    entity = load_project(project)[2]['entities'][1]
    assert entity['name'] == 'External edit' and entity['mesh'] == new
    assert project.read_bytes() == args['expected'][project]
    assert [p.read_bytes() for p in scene.parent.glob('main.json.*.tmp')] == [args['expected'][scene]]
    assert all(model_dependencies(root / name) for name in (old, new))


def test_move_preserves_second_editor_after_rollback_check(tmp_path, monkeypatch):
    root = tmp_path / 'sandbox'
    project = create_starter_project(root, 'Sandbox', 'sandbox')
    old, new = 'assets/models/ground.gltf', 'assets/moved/grid.gltf'
    scene = root / 'scenes/main.json'
    args = snapshot(project, old)
    edited = json.loads(args['expected'][scene])
    edited['entities'][1]['name'] = 'Another editor'
    raw = json.dumps(edited).encode()
    replace = projects._replace_document
    digest = assets._file_digest

    def edit_after_digest(path):
        data = digest(path)
        scene.write_bytes(raw)
        return data

    def fail(staged, target, backup):
        if target == project:
            patch.setattr(assets, '_file_digest', edit_after_digest)
            raise OSError('Manifest in use')
        replace(staged, target, backup)

    with monkeypatch.context() as patch:
        patch.setattr(projects, '_replace_document', fail)
        with pytest.raises(OSError, match='rollback needs recovery'):
            move_model(project, old, new, **args)
    assert scene.read_bytes() == raw
    assert [p.read_bytes() for p in scene.parent.glob('main.json.*.tmp')] == [args['expected'][scene]]
    assert all(model_dependencies(root / name) for name in (old, new))


def test_failed_resume_keeps_repaired_texture_for_existing_model(tmp_path, monkeypatch):
    root = tmp_path / 'sandbox'
    project = create_starter_project(root, 'Sandbox', 'sandbox')
    old, new = 'assets/models/ground.gltf', 'assets/moved/grid.gltf'
    (root / new).parent.mkdir()
    (root / new).write_bytes((root / old).read_bytes())
    pixels = (root / 'assets/models/grid.png').read_bytes()
    args = snapshot(project, old)

    def fail(changes, expected, **kwargs):
        raise OSError('manifest locked')

    with monkeypatch.context() as patch:
        patch.setattr(model_move, '_save_json_documents', fail)
        with pytest.raises(OSError, match='manifest locked'):
            move_model(project, old, new, resume=True, **args)
    for name in (old, new):
        assert model_dependencies(root / name)[1].read_bytes() == pixels
    assert not move_model(project, old, new, resume=True, **args)
    assert load_project(project)[2]['entities'][1]['mesh'] == new
    assert model_dependencies(root / new)[1].read_bytes() == pixels


def test_move_rechecks_destination_texture_after_last_document_write(tmp_path, monkeypatch):
    root = tmp_path / 'game'
    project = create_starter_project(root, 'Sandbox', 'sandbox')
    old, new = 'assets/models/ground.gltf', 'assets/moved/ground.gltf'
    source, target = root / 'assets/models/grid.png', root / 'assets/moved/grid.png'
    baseline = source.read_bytes()
    edited = baseline[:-1] + bytes([baseline[-1] ^ 1])
    args = snapshot(project, old)
    replace = projects._replace_document

    def external_change(staged, destination, backup):
        replace(staged, destination, backup)
        if destination == project:
            stamp = target.stat()
            target.write_bytes(edited)
            os.utime(target, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))

    monkeypatch.setattr(projects, '_replace_document', external_change)
    with pytest.raises(OSError, match='Model or dependency changed'):
        move_model(project, old, new, **args)
    for path, data in args['expected'].items():
        assert path.read_bytes() == data
    assert source.read_bytes() == baseline and target.read_bytes() == edited
    assert model_dependencies(root / old) and model_dependencies(root / new)


def test_interrupted_move_can_resume_without_dangling_references(tmp_path):
    root = tmp_path / 'sandbox'
    project = create_starter_project(root, 'Sandbox', 'sandbox')
    old, new = 'assets/models/ground.gltf', 'assets/moved/ground.gltf'
    script = '''
import os, sys
from pathlib import Path
from editor.core import projects
from tests.test_model_move import snapshot, move_model
path, old, new = sys.argv[1:]
path = Path(path)
real = projects._replace_document
def interrupt(staged, destination, backup):
    real(staged, destination, backup)
    if destination == path.parent / 'scenes/main.json':
        os._exit(37)
projects._replace_document = interrupt
move_model(path, old, new, **snapshot(path, old))
'''
    process = subprocess.run([sys.executable, '-c', script, str(project), old, new],
                             capture_output=True, timeout=30)
    assert process.returncode == 37, process.stderr
    assert load_project(project)[2]['entities'][1]['mesh'] == new
    assert old in load_project(project)[0]['assets']
    assert all(model_dependencies(root / name) for name in (old, new))
    args = snapshot(project, old)
    with pytest.raises(ValueError, match='already exists'):
        move_model(project, old, new, **args)
    assert not move_model(project, old, new, resume=True, **args)
    assert new in load_project(project)[0]['assets']
    assert 'assets/moved/grid.png' in load_project(project)[0]['assets']
    assert not (root / old).exists() and not (root / 'assets/models/grid.png').exists()
    assert model_dependencies(root / new)


def test_moved_profile_remains_editable(tmp_path):
    root = tmp_path / 'profile'
    path = create_starter_project(root, 'Profile', '3d')
    inputs = 'Revolve', [[1, 0], [.25, 2]], [], 12
    old = store_mesh(root, 'procedural', 'lathe', profile_mesh(*inputs))
    new = 'assets/props/lathe.gltf'
    move_model(path, old, new, **snapshot(path, old))
    assert profile_settings(root, new) == inputs


def test_moving_external_animation_rejects_changed_buffers_and_path_escape(tmp_path):
    root = tmp_path / 'animation'
    project = create_starter_project(root, 'Animation', '3d')
    create_robot(root / 'assets/actors')
    old, new = 'assets/actors/robot.gltf', 'assets/models/red robot.gltf'
    binary = root / 'assets/actors/animation data.bin'
    args = snapshot(project, old)
    payload = binary.read_bytes()
    binary.write_bytes(payload[::-1])
    with pytest.raises(ValueError, match='model changed'):
        move_model(project, old, new, **args)
    binary.write_bytes(payload)
    with pytest.raises(ValueError):
        move_model(project, old, 'assets/../robot.gltf', **args)
    assert not (root / new).exists()
    move_model(project, old, new, **args)
    assert not binary.exists()
    assert model_dependencies(root / new)[1].read_bytes() == payload
