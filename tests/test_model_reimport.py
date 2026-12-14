from copy import deepcopy
import json
import os
import time

import pytest
from PySide6.QtCore import QLockFile, QSettings
from PySide6.QtWidgets import QFileDialog

from editor.core import assets, projects
from editor.core.asset_report import asset_report
from editor.core.assets import import_model, reimport_model
from editor.core.document import load_project, save_json
from editor.core.registry import ROOT
from editor.ui.asset_browser import AssetInspector
from editor.ui.main_window import MainWindow
from tools.create_animated_robot import create as create_robot
from tools.create_texture_demo import create


def test_reimport_keeps_scene_prefab_graph_and_lod_references(tmp_path):
    root = tmp_path / 'game'
    root.mkdir()
    source = ROOT / 'examples/world_pause_demo/assets/robot.glb'
    relative = import_model(source, root)
    variant = 'assets/low.glb'
    prefab = dict(name='Pack', nested=[dict(overrides={'child': {'mesh': relative}})])
    scene = dict(entities=[dict(id='actor', mesh=relative)], prefab_assets=[prefab],
                 features={'3d': {'lod': {'models': {relative: variant}}}})
    graph = dict(nodes=[dict(id='spawn', type=8010, values={'Mesh': relative})])
    documents = dict(main=dict(scene=scene, graph=graph),
                     other=dict(scene={'entities': [dict(id='npc', mesh=relative)]}, graph={}))
    manifest = {'assets': [relative, variant]}
    original = deepcopy((manifest, documents))
    before = asset_report(root, manifest, documents)
    incoming = create(tmp_path / 'source') / 'assets/board.glb'
    assert reimport_model(incoming, root, relative, before) == 4
    assert (root / relative).read_bytes() == incoming.read_bytes()
    assert len(list(root.rglob('*.glb'))) == 1
    assert (manifest, documents) == original
    after = asset_report(root, manifest, documents)
    assert after[relative].users == before[relative].users
    assert {'main / Spawn Entity / spawn', 'other / npc', 'main / Pack'} <= after[relative].users
    assert variant in after[relative].dependencies
    assert not after[relative].problems
    original_times = {p: p.stat().st_mtime_ns for p in root.rglob('*') if p.is_file()}
    assert reimport_model(incoming, root, relative, after) == 0
    assert original_times == {p: p.stat().st_mtime_ns for p in root.rglob('*') if p.is_file()}


def test_reimport_dependency_collision_bad_geometry_and_partial_write(tmp_path, monkeypatch):
    root = tmp_path / 'game'
    root.mkdir()
    incoming = create(tmp_path / 'source') / 'assets/board.gltf'
    relative = import_model(incoming, root)
    target = root / relative
    old = {p: p.read_bytes() for p in root.rglob('*') if p.is_file()}
    texture = incoming.parent / 'images/mip.png'
    texture.write_bytes((incoming.parent / 'images/quadrants.png').read_bytes())
    other = target.with_name('other.gltf')
    other.write_bytes(target.read_bytes())
    with pytest.raises(ValueError, match='shared'):
        reimport_model(incoming, root, relative, asset_report(root, {}, {}))
    other.unlink()
    records = asset_report(root, {}, {})
    doc = json.loads(incoming.read_text())
    save_json(incoming, dict(doc, meshes=[]))
    with pytest.raises(ValueError, match='triangle geometry'):
        reimport_model(incoming, root, relative, records)
    doc['asset']['generator'] = 'revised'
    save_json(incoming, doc)
    replace = projects._replace_document

    def fail_at_model(source, destination, backup):
        if destination == target:
            raise OSError('model is in use')
        replace(source, destination, backup)

    with monkeypatch.context() as temporary:
        temporary.setattr(projects, '_replace_document', fail_at_model)
        with pytest.raises(OSError, match='in use'):
            reimport_model(incoming, root, relative, records)
    assert old == {p: p.read_bytes() for p in root.rglob('*') if p.is_file()}
    assert reimport_model(incoming, root, relative, records) == 2
    assert (target.parent / 'images/mip.png').read_bytes() == texture.read_bytes()
    assert target.read_bytes() == incoming.read_bytes()


def test_reimport_handles_unfinished_export_and_locked_project(tmp_path):
    root = tmp_path / 'game'
    root.mkdir()
    relative = import_model(ROOT / 'examples/blockbench_demo/assets/robot.gltf', root)
    original = (root / relative).read_bytes()
    source = create_robot(tmp_path / 'animated') / 'robot.gltf'
    records = asset_report(root, {}, {})
    lock = QLockFile(str(root / '.model-import.lock'))
    assert lock.tryLock(0)
    try:
        with pytest.raises(RuntimeError, match='in progress'):
            reimport_model(source, root, relative, records)
    finally:
        lock.unlock()
    binary = source.with_name('animation data.bin')
    binary.write_bytes(b'partial')
    with pytest.raises(ValueError, match='Incomplete model buffer'):
        reimport_model(source, root, relative, records)
    binary.unlink()
    with pytest.raises(ValueError, match='Missing model dependency'):
        reimport_model(source, root, relative, records)
    assert (root / relative).read_bytes() == original
    assert not (root / relative).with_name(binary.name).exists()


@pytest.mark.parametrize('relink', [False, True])
@pytest.mark.parametrize('timing', ['before_check', 'after_check', 'both'])
def test_failed_update_preserves_concurrent_texture_edit(tmp_path, monkeypatch, relink, timing):
    root = tmp_path / 'game'
    root.mkdir()
    source = create(tmp_path / 'source') / 'assets/board.gltf'
    relative = import_model(source, root)
    model = root / relative
    texture = model.parent / 'images/mip.png'
    original = texture.read_bytes()
    if relink:
        texture.unlink()
        model.unlink()
    else:
        (source.parent / 'images/mip.png').write_bytes((source.parent / 'images/quadrants.png').read_bytes())
        save_json(source, dict(json.loads(source.read_bytes()), extras={'revision': 2}))
    records = asset_report(root, {'assets': [relative]}, {})
    module = os if relink else projects
    publish = ('rename' if os.name == 'nt' else 'link') if relink else '_replace_document'
    install = getattr(module, publish)
    external = bytearray((source.parent / 'images/mip.png').read_bytes())
    external[-1] ^= 1
    latest = b'newer external edit' if timing == 'both' else external
    digest = assets._file_digest

    def edit_after_check(path):
        result = digest(path)
        texture.write_bytes(latest)
        return result

    def fail_at_model(staged, destination, *args):
        if destination == model:
            if timing in ('before_check', 'both'):
                # Keep size and timestamp unchanged, as a second exporter can do.
                stamp = texture.stat()
                texture.write_bytes(external)
                os.utime(texture, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            if timing in ('after_check', 'both'):
                patch.setattr(assets, '_file_digest', edit_after_check)
            raise OSError('model is in use')
        install(staged, destination, *args)

    def no_link(*args):
        raise OSError('Hard links not supported')

    with monkeypatch.context() as patch:
        if os.name == 'nt':
            patch.setattr(os, 'link', no_link)
        patch.setattr(module, publish, fail_at_model)
        with pytest.raises(OSError) as exc:
            reimport_model(source, root, relative, records, relink=relink)
    assert texture.read_bytes() == latest
    assert str(texture) in str(exc.value)
    assert model.exists() != relink
    backups = list(root.glob('.model-backups-*/original-*'))
    if timing == 'both':
        pending, = root.glob('.model-backups-*/pending-*')
        assert pending.read_bytes() == external and str(pending) in str(exc.value)
    if relink:
        if timing != 'both':
            assert not list(root.glob('.model-backups-*'))
        texture.unlink()
    else:
        assert len(backups) == 1 and backups[0].read_bytes() == original
        assert str(backups[0]) in str(exc.value)
        backups[0].replace(texture)
    assert reimport_model(source, root, relative, records, relink=relink) == 2
    assert texture.read_bytes() == (source.parent / 'images/mip.png').read_bytes()
    assert model.read_bytes() == source.read_bytes()


def test_reimport_refuses_file_created_during_validation(tmp_path, monkeypatch):
    root = tmp_path / 'game'
    root.mkdir()
    source = create(tmp_path / 'source') / 'assets/board.gltf'
    relative = import_model(source, root)
    texture = (root / relative).parent / 'images/mip.png'
    texture.unlink()
    validate = assets._validate_replacement

    def changed_during_validation(model):
        validate(model)
        texture.write_bytes(b'unrelated asset')

    monkeypatch.setattr(assets, '_validate_replacement', changed_during_validation)
    with pytest.raises(FileExistsError):
        reimport_model(source, root, relative, asset_report(root, {}, {}))
    assert texture.read_bytes() == b'unrelated asset'


@pytest.mark.parametrize('edit', ['model', 'replacement', 'reused'])
def test_reimport_rejects_existing_file_changed_during_validation(tmp_path, monkeypatch, edit):
    root = tmp_path / 'game'
    root.mkdir()
    source = create(tmp_path / 'source') / 'assets/board.gltf'
    relative = import_model(source, root)
    model = root / relative
    texture = model.parent / 'images/mip.png'
    reused = model.parent / 'images/quadrants.png'
    original = {path: path.read_bytes() for path in (model, texture, reused)}
    (source.parent / 'images/mip.png').write_bytes(original[reused])
    save_json(source, dict(json.loads(source.read_bytes()), extras={'revision': 2}))
    edited = dict(model=model, replacement=texture, reused=reused)[edit]
    validate = assets._validate_replacement

    def external_edit(staged):
        validate(staged)
        stat = edited.stat()
        original[edited] = bytes([original[edited][0] ^ 1]) + original[edited][1:]
        edited.write_bytes(original[edited])
        os.utime(edited, ns=(stat.st_atime_ns, stat.st_mtime_ns))

    monkeypatch.setattr(assets, '_validate_replacement', external_edit)
    with pytest.raises(ValueError, match='changed on disk'):
        reimport_model(source, root, relative, asset_report(root, {}, {}))
    assert original == {path: path.read_bytes() for path in original}
    assert not list(root.glob('.model-backups-*'))


def test_reimport_detects_reused_texture_modified_during_model_publication(tmp_path, monkeypatch):
    root = tmp_path/'game'
    root.mkdir()
    source = create(tmp_path/'source') / 'assets/board.gltf'
    relative = import_model(source, root)
    model = root/relative
    original = model.read_bytes()
    reused = model.parent/'images/mip.png'
    save_json(source, dict(json.loads(source.read_bytes()), extras={'revision': 2}))
    replace = projects._replace_document

    def concurrent(staged, target, backup):
        replace(staged, target, backup)
        reused.write_bytes(b'new external texture')

    monkeypatch.setattr(projects, '_replace_document', concurrent)
    with pytest.raises(ValueError, match='changed on disk'):
        reimport_model(source, root, relative, asset_report(root, {}, {}))
    assert reused.read_bytes() == b'new external texture'
    assert model.read_bytes() == original
    assert not list(root.glob('.model-backups-*'))


@pytest.mark.skipif(os.name != 'nt', reason='Windows replacement without hard links')
def test_reimport_captures_actual_displaced_file_without_hardlinks(tmp_path, monkeypatch):
    root = tmp_path / 'game'
    root.mkdir()
    source = create(tmp_path / 'source') / 'assets/board.gltf'
    relative = import_model(source, root)
    model = root / relative
    save_json(source, dict(json.loads(source.read_bytes()), extras={'revision': 2}))
    replace = projects._replace_document

    def race(staged, target, backup):
        external = tmp_path / 'edited.gltf'
        external.write_bytes(b'newer external edit')
        os.replace(external, target)
        replace(staged, target, backup)

    def no_link(*args):
        raise OSError('Hard links not supported')

    monkeypatch.setattr(os, 'link', no_link)
    monkeypatch.setattr(projects, '_replace_document', race)
    with pytest.raises(ValueError, match='changed on disk'):
        reimport_model(source, root, relative, asset_report(root, {}, {}))
    assert model.read_bytes() == b'newer external edit'
    assert not list(root.glob('.model-backups-*'))


def test_reimport_rejects_stale_inspector_digest(tmp_path):
    root = tmp_path / 'game'
    root.mkdir()
    source = create(tmp_path / 'source') / 'assets/board.gltf'
    relative = import_model(source, root)
    records = asset_report(root, {}, {})
    digest = assets.model_digests(root, records)[relative]
    texture = (root / relative).parent / 'images/mip.png'
    texture.write_bytes(b'external revision')
    with pytest.raises(ValueError, match='changed on disk'):
        reimport_model(source, root, relative, records, expected_digest=digest)
    assert texture.read_bytes() == b'external revision'


@pytest.mark.skipif(os.name != 'nt', reason='Windows backup on partial replacement')
@pytest.mark.parametrize('occupied', [False, True])
def test_reimport_interrupted_after_displacing_model(tmp_path, monkeypatch, occupied):
    root = tmp_path / 'game'
    root.mkdir()
    source = create(tmp_path / 'source') / 'assets/board.gltf'
    relative = import_model(source, root)
    model = root / relative
    original = model.read_bytes()
    save_json(source, dict(json.loads(original), extras={'revision': 2}))

    def interrupt(staged, target, backup):
        os.rename(target, backup)
        if occupied:
            target.write_bytes(b'another edit')
        raise OSError('Interrupted replacement')

    monkeypatch.setattr(projects, '_replace_document', interrupt)
    with pytest.raises(OSError, match='Restore model' if occupied else 'Interrupted') as error:
        reimport_model(source, root, relative, asset_report(root, {}, {}))
    if occupied:
        backup, = root.glob('.model-backups-*/original-*')
        assert str(backup) in str(error.value) and backup.read_bytes() == original
        assert model.read_bytes() == b'another edit'
    else:
        assert model.read_bytes() == original and not list(root.glob('.model-backups-*'))


def test_reimport_legacy_project_from_inspector(app, tmp_path, monkeypatch):
    project = create(tmp_path / 'game') / 'project.json'
    manifest, graph, scene = load_project(project)
    relative = scene['entities'][0]['mesh']
    source = create_robot(tmp_path / 'animation') / 'robot.gltf'
    settings = QSettings(str(tmp_path / 'local.ini'), QSettings.IniFormat)
    window = MainWindow(project, settings)
    dialog = AssetInspector(project.parent, manifest, window.project_documents, relative, settings, window)
    dialog.show()

    def wait():
        limit = time.monotonic() + 10
        while dialog.timer.isActive() and time.monotonic() < limit:
            app.processEvents()
            time.sleep(.01)
        assert not dialog.timer.isActive(), dialog.details.text()

    try:
        wait()
        assert dialog.reimport.isVisible()
        invalid = tmp_path / 'bad.gltf'
        invalid.write_bytes(b'bad')
        selected = iter([invalid, source, source])
        monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *args: (str(next(selected)), ''))
        target = project.parent / relative
        before = target.read_bytes()
        dialog.reimport.click()
        wait()
        assert 'failed' in dialog.details.text() and target.read_bytes() == before
        dialog.reimport.click()
        wait()
        assert dialog.table.currentItem().text(0) == relative
        assert dialog.records[relative].triangles == 108, dialog.details.text()
        assert 'assets/animation data.bin' in dialog.records[relative].dependencies
        assert target.with_name('animation data.bin').read_bytes() == source.with_name('animation data.bin').read_bytes()
        assert target.read_bytes() == source.read_bytes()
        assert settings.value(dialog.source_key()) == str(source)
        dialog.reimport.click()
        wait()
        assert 'Already up to date' in dialog.details.text()
        assert not window.dirty
        assert load_project(project) == (manifest, graph, scene)
    finally:
        dialog.close()
        window.close()
