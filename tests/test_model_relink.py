import shutil
import time

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QFileDialog

from editor.core import assets
from editor.core.app_starters import create_starter_project
from editor.core.asset_report import asset_report
from editor.core.document import load_project, save_json
from editor.ui.asset_browser import AssetInspector
from editor.ui.main_window import MainWindow
from tools.create_texture_demo import create


def inventory(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob('*') if p.is_file()}


def wait_for_inspector(app, dialog):
    limit = time.monotonic() + 15
    while dialog.timer.isActive() and time.monotonic() < limit:
        app.processEvents()
        time.sleep(.01)
    assert not dialog.timer.isActive(), dialog.details.text()


@pytest.mark.parametrize('kind', ['nen', 'legacy'])
def test_relink_after_close_and_reopen(app, tmp_path, monkeypatch, kind):
    root = tmp_path / 'game'
    if kind == 'nen':
        project = create_starter_project(root, 'Sandbox', 'sandbox')
        relative = 'assets/models/ground.gltf'
    else:
        project = create(root) / 'project.json'
        manifest, _, scene = load_project(project)
        relative = 'assets/board.glb'
        scene['entities'][0]['mesh'] = relative
        manifest['assets'] = [relative]
        save_json(project, manifest)
        save_json(root / manifest['scene'], scene)
    target = root / relative
    before = inventory(root / 'assets')
    original = load_project(project)
    settings_path = str(tmp_path / 'local.ini')

    def open_inspector():
        settings = QSettings(settings_path, QSettings.IniFormat)
        window = MainWindow(project, settings)
        dialog = AssetInspector(root, window.project, window.project_documents, relative, settings, window)
        dialog.show()
        wait_for_inspector(app, dialog)
        return window, dialog

    window, dialog = open_inspector()
    try:
        assert dialog.preview.isVisible() and not dialog.relink.isVisible()
        assert dialog.settings.contains(dialog.digest_key(relative))
        consumers = dialog.records[relative].users
        dialog.settings.sync()
    finally:
        dialog.close()
        window.close()

    moved = tmp_path / 'moved' / ('đã đổi tên' + target.suffix)
    moved.parent.mkdir()
    target.rename(moved)
    dependency = next(iter(assets.model_resource_paths(moved, assets.model_document(moved))))
    old_file = target.parent / dependency.relative_to(moved.parent)
    dependency.parent.mkdir(exist_ok=True)
    if kind == 'nen':
        old_file.rename(dependency)
    else:
        shutil.copytree(target.parent / 'images', moved.parent / 'images', dirs_exist_ok=True)
    actual_texture = dependency.read_bytes()
    dependency.write_bytes(b'wrong texture')
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *args: (str(moved), ''))
    window, dialog = open_inspector()
    try:
        dialog.mode.setCurrentText('Import problems')
        dialog.search.setText(target.name)
        assert dialog.relink.isVisible() and 'last inspection' in dialog.details.text()
        dialog.relink.click()
        wait_for_inspector(app, dialog)
        assert 'Relink failed' in dialog.details.text()
        assert not target.exists() and not dialog.settings.contains(dialog.source_key())
        dependency.write_bytes(actual_texture)
        if kind == 'legacy':
            # The original textures stayed in the project when just the GLB moved.
            (moved.parent / 'images').rename(moved.parent / 'unused')
        actual_model = moved.read_bytes()
        moved.write_bytes(actual_model + b' ')
        dialog.relink.click()
        wait_for_inspector(app, dialog)
        assert 'Relink failed' in dialog.details.text()
        assert not target.exists()
        moved.write_bytes(actual_model)
        dialog.relink.click()
        wait_for_inspector(app, dialog)
        assert dialog.table.currentItem().text(0) == relative, dialog.details.text()
        assert not dialog.relink.isVisible() and dialog.preview.isVisible()
        assert dialog.records[relative].users == consumers
        assert dialog.settings.value(dialog.source_key()) == str(moved)
        assert relative in [window.assets.item(i).data(Qt.UserRole) for i in range(window.assets.count())]
        assert not window.dirty
        assert moved.read_bytes() == actual_model and old_file.read_bytes() == actual_texture
    finally:
        dialog.close()
        window.close()

    window, dialog = open_inspector()
    try:
        assert not dialog.records[relative].problems
        assert dialog.records[relative].users == consumers
        assert dialog.preview.isVisible()
        assert load_project(project) == original
        assert inventory(root / 'assets') == before
    finally:
        dialog.close()
        window.close()


def test_relink_without_history_requires_original_name_and_avoids_conflicts(tmp_path):
    root = tmp_path / 'game'
    root.mkdir()
    source = create(tmp_path / 'source') / 'assets/board.gltf'
    relative = assets.import_model(source, root)
    target = root / relative
    target.unlink()
    records = asset_report(root, {'assets': [relative]}, {})
    renamed = source.with_name('other.gltf')
    shutil.copyfile(source, renamed)
    with pytest.raises(ValueError, match='original file'):
        assets.reimport_model(renamed, root, relative, records, relink=True)
    with pytest.raises(ValueError, match='same format'):
        assets.reimport_model(source.with_suffix('.glb'), root, relative, records, relink=True)
    texture = target.parent / 'images/mip.png'
    texture.write_bytes(b'another asset')
    before = inventory(root)
    with pytest.raises(ValueError, match='shared or unrelated'):
        assets.reimport_model(source, root, relative, records, relink=True)
    assert inventory(root) == before
    texture.unlink()
    assert assets.reimport_model(source, root, relative, records, relink=True) == 2
    with pytest.raises(ValueError, match='missing model'):
        assets.reimport_model(source, root, relative, records, relink=True)


def test_relink_rolls_back_when_model_reappears_during_publication(tmp_path, monkeypatch):
    root = tmp_path / 'game'
    root.mkdir()
    source = create(tmp_path / 'source') / 'assets/board.gltf'
    relative = 'assets/board.gltf'
    target = root / relative
    target.parent.mkdir()
    records = asset_report(root, {'assets': [relative]}, {})
    original = assets._validate_replacement

    def race(staged):
        original(staged)
        target.write_bytes(b'external edit')

    monkeypatch.setattr(assets, '_validate_replacement', race)
    with pytest.raises(FileExistsError):
        assets.reimport_model(source, root, relative, records, relink=True)
    assert inventory(root) == {target.relative_to(root): b'external edit'}
    assert list(target.parent.iterdir()) == [target]
