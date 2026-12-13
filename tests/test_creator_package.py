import hashlib
import json
import shutil
import time
from zipfile import ZipFile

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QFileDialog, QMessageBox

from editor.core import audio, creator_package as package, sprite_states, sprites, vector_art
from editor.core.animation_clips import model_clips
from editor.core.document import create_project, default_scene, load_project, save_json
from editor.core.registry import ROOT
from editor.ui.creator_library import CreatorLibraryDialog
from editor.ui.main_window import MainWindow
from editor.ui.vector_art import VectorArtDialog
from tools.create_animated_robot import create


def wait(app, dialog):
    deadline = time.monotonic() + 10
    while dialog.timer.isActive() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.01)
    assert not dialog.timer.isActive()
    assert 'failed' not in dialog.status.text(), dialog.details.toPlainText()


def test_export_and_import_between_open_projects(app, tmp_path, monkeypatch):
    src = create_project(tmp_path / 'Source', 'Source')
    dst = create_project(tmp_path / 'Target', 'Target')
    archive = tmp_path / 'Media.nepack'
    assets = src.parent / 'assets'
    create(assets / 'models')
    image = QImage(16, 8, QImage.Format_RGBA8888)
    image.fill(0xff2299ff)
    assert image.save(str(assets / 'hero.png'))
    sound = audio.new_asset('assets/audio/chime.wav', 'Chime')
    shutil.copyfile(ROOT / 'examples/audio_demo/assets/effect.wav', src.parent / sound['file'])
    (assets / 'trailer.mp4').write_bytes(b'opaque video payload')
    sprite = dict(sprites.new_asset('assets/hero.png', 'Hero'), columns=2)
    machine = sprite_states.new_asset(sprite['id'], 'Idle')
    machine['states']['idle'] = [0, 1]
    scene = dict(default_scene(), sprite_assets=[sprite], audio_assets=[sound], sprite_state_assets=[machine])
    save_json(src.parent / 'scenes/main.json', scene)
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *_: (str(archive), ''))
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *_: (str(archive), ''))
    monkeypatch.setattr(QMessageBox, 'exec', lambda _: QMessageBox.Ok)
    window = MainWindow(src, QSettings(str(tmp_path / 'library.ini'), QSettings.IniFormat))
    dialog = CreatorLibraryDialog(window)
    try:
        dialog.show()
        wait(app, dialog)
        dialog.table.clearSelection()
        for row, kind, _ in dialog.rows:
            if (kind == 'Video' or row.text(0) in ('robot.gltf', 'Walk', 'Idle', 'Chime', 'Hero')):
                row.setSelected(True)
        assert dialog.export_button.isEnabled()
        dialog.export_button.click()
        wait(app, dialog)
        dialog.close()
        with ZipFile(archive) as z:
            names = json.loads(z.read('package.json'))['files']
        assert set(names) == {'assets/models/robot.glb', 'assets/models/robot.gltf',
                              'assets/models/animation data.bin', 'assets/hero.png',
                              'assets/audio/chime.wav', 'assets/trailer.mp4'}
        assert window.open_project(dst)
        dialog = CreatorLibraryDialog(window)
        dialog.show()
        wait(app, dialog)
        dialog.import_button.click()
        wait(app, dialog)
        assert window.scene['sprite_assets'] == [sprite]
        assert window.scene['sprite_state_assets'] == [machine]
        assert window.scene['audio_assets'] == [sound]
        for name in names:
            assert (dst.parent / name).read_bytes() == (src.parent / name).read_bytes()
            assert name in dialog.asset_rows
        for suffix in ('gltf', 'glb'):
            name = 'assets/models/robot.' + suffix
            assert 'Walk' in [clip.name for clip in model_clips(dst.parent / name, name)]
        dialog.import_button.click()
        wait(app, dialog)
        assert dialog.status.text() == 'All items already present'
        dialog.close()
        stack = window.adapter.graph.undo_stack()
        stack.undo()
        assert not window.scene.get('sprite_assets') and (dst.parent / 'assets/hero.png').exists()
        stack.redo()
        assert window.save_project()
        assert load_project(dst)[2]['sprite_state_assets'] == [machine]
    finally:
        dialog.close()
        window.dirty = False
        window.close()


def test_edit_vector_sprite_after_project_transfer(app, tmp_path, monkeypatch):
    src = create_project(tmp_path / 'Source', 'Source')
    dst = create_project(tmp_path / 'Target', 'Target')
    archive = tmp_path / 'Drawing.nepack'
    shape = vector_art.Shape('Ellipse', ((20, 30), (200, 300)), '#ff002244', '#ff000000', 3)
    drawing = vector_art.Drawing('Beacon', 256, (vector_art.Layer('Glow', True, (shape,)),
                                                 vector_art.Layer('Guide', False, (shape,))))
    scene, source = vector_art.save(src.parent, default_scene(), drawing)
    sprite, = sprites.scene_assets(scene)
    texture = sprite['texture']
    save_json(src.parent / 'scenes/main.json', scene)
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *_: (str(archive), ''))
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *_: (str(archive), ''))
    monkeypatch.setattr(QMessageBox, 'exec', lambda _: QMessageBox.Ok)
    window = MainWindow(src, QSettings(str(tmp_path / 'library.ini'), QSettings.IniFormat))
    dialog = CreatorLibraryDialog(window)
    try:
        dialog.show()
        wait(app, dialog)
        dialog.kind.setCurrentText('Sprite')
        assert dialog.current().name == 'Beacon'
        dialog.export_button.click()
        wait(app, dialog)
        dialog.close()
        assert window.open_project(dst)
        dialog = CreatorLibraryDialog(window)
        dialog.show()
        wait(app, dialog)
        dialog.import_button.click()
        wait(app, dialog)
        assert sprites.scene_assets(window.scene) == [sprite]
        for name in (source, texture):
            assert name in dialog.asset_rows
            assert (dst.parent / name).read_bytes() == (src.parent / name).read_bytes()
        dialog.kind.setCurrentText('Vector Art')
        assert dialog.current().path == source and dialog.export_button.isEnabled()
        dialog.close()
        assert window.save_project() and window.open_project(dst)
        editor = VectorArtDialog(window, source)
        assert editor.layers == drawing.layers
        editor.list.setCurrentRow(1)
        editor.width_box.setValue(12)
        editor.save_button.click()
        window.push_scene('Save vector sprite', editor.result_scene, window.selected_entity_id())
        assert window.save_project()
        revised, = sprites.scene_assets(load_project(dst)[2])
        assert revised['id'] == sprite['id'] and revised['texture'] != texture
        updated = vector_art.load(dst.parent, editor.saved_source)
        assert updated.layers[0].shapes[0].width == 12
        assert vector_art.load(src.parent, source) == drawing
        image = QImage(str(dst.parent / revised['texture']))
        assert vector_art.render(updated).convertToFormat(image.format()) == image
    finally:
        dialog.close()
        window.dirty = False
        window.close()


def test_raw_vector_pair_reuses_either_file(tmp_path):
    src = create_project(tmp_path / 'Source', 'Source').parent
    scene, source = vector_art.save(src, default_scene(), vector_art.Drawing())
    texture = sprites.scene_assets(scene)[0]['texture']
    archive = tmp_path / 'Drawing.nepack'
    for folder, selected, missing in (('Image', texture, source), ('Drawing', source, texture)):
        dst = create_project(tmp_path / folder, 'Target').parent
        (dst / selected).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src / selected, dst / selected)
        assert package.write_package(archive, src, [selected]) == 2
        target = default_scene()
        plan = package.preview_package(archive, dst, target)
        assert plan.reused == [selected] and plan.additions == [missing]
        assert package.import_package(archive, dst, target, plan) == target
        assert (dst / missing).read_bytes() == (src / missing).read_bytes()


@pytest.mark.parametrize('include_png, error', [
    (False, 'Missing vector sprite PNG'),
    (True, 'Invalid or unsupported vector source'),
])
def test_invalid_vector_pair_is_atomic(tmp_path, include_png, error):
    root = create_project(tmp_path / 'Target', 'Target').parent
    archive = tmp_path / 'Drawing.nepack'
    scene = default_scene()
    payloads = {'assets/drawing.vector.json': b'{}'}
    if include_png:
        payloads['assets/drawing.png'] = b'invalid'
    files = {name: hashlib.sha256(data).hexdigest() for name, data in payloads.items()}
    with ZipFile(archive, 'w') as z:
        z.writestr('package.json', json.dumps(dict(version=1, files=files, definitions=[])))
        for name, content in payloads.items():
            z.writestr(files[name], content)
    preview = package.preview_package(archive, root, scene)
    with pytest.raises(ValueError, match=error):
        package.import_package(archive, root, scene, preview)
    assert not any((root / name).exists() for name in files)


def test_dedup_conflicts_and_stale_previews(tmp_path):
    src = create_project(tmp_path / 'A', 'A').parent
    dst = create_project(tmp_path / 'B', 'B').parent
    archive = tmp_path / 'audio.nepack'
    sound = audio.new_asset('assets/tone.wav')
    names = ['assets/tone.wav', 'assets/copy.wav']
    for name in names:
        (src / name).write_bytes(b'tone')
    package.write_package(archive, src, names, [sound])
    with ZipFile(archive) as z:
        assert len(z.namelist()) == 2
    scene = default_scene()
    original = package.preview_package(archive, dst, scene)
    (dst / names[0]).write_bytes(b'other')
    with pytest.raises(ValueError, match='changed'):
        package.import_package(archive, dst, scene, original)
    changed = dict(scene, audio_assets=[dict(sound, name='Local')])
    preview = package.preview_package(archive, dst, changed)
    assert set(preview.conflicts) == {names[0], 'sound ID ' + sound['id']}
    with pytest.raises(ValueError, match='conflicts'):
        package.import_package(archive, dst, changed, preview)
    assert (dst / names[0]).read_bytes() == b'other' and not (dst / names[1]).exists()
    (dst / names[0]).write_bytes(b'tone')
    preview = package.preview_package(archive, dst, scene)
    assert preview.reused == [names[0]] and preview.size == 4
    assert package.import_package(archive, dst, scene, preview)['audio_assets'] == [sound]


def test_shared_atlas_decoded_once_per_import_and_all_grids_checked(tmp_path, monkeypatch):
    src = create_project(tmp_path / 'A', 'A').parent
    dst = create_project(tmp_path / 'B', 'B').parent
    archive = tmp_path / 'atlas.nepack'
    texture = 'assets/atlas.png'
    image = QImage(16, 8, QImage.Format_RGBA8888)
    image.fill(0xff2299ff)
    assert image.save(str(src / texture))
    assets = [dict(sprites.new_asset(texture), columns=count) for count in (1, 2, 4)]
    scene = default_scene()
    inspect = sprites.inspect_texture
    calls = []

    def track_decode(path, asset=None):
        calls.append(path)
        return inspect(path, asset)

    monkeypatch.setattr(sprites, 'inspect_texture', track_decode)
    assets[-1]['rows'] = 3
    package.write_package(archive, src, [texture], assets)
    plan = package.preview_package(archive, dst, scene)
    with pytest.raises(ValueError, match='grid must divide'):
        package.import_package(archive, dst, scene, plan)
    assert not (dst / texture).exists()
    assert not list(dst.glob('.creator-*'))
    assert len(calls) == 1

    assets[-1]['rows'] = 2
    package.write_package(archive, src, [texture], assets)
    for expected in (2, 3):
        plan = package.preview_package(archive, dst, scene)
        result = package.import_package(archive, dst, scene, plan)
        assert result['sprite_assets'] == assets
        assert len(calls) == expected
    assert calls[-1] == dst / texture


def test_invalid_atlas_releases_staged_file(tmp_path):
    src = create_project(tmp_path / 'A', 'A').parent
    dst = create_project(tmp_path / 'B', 'B').parent
    archive = tmp_path / 'atlas.nepack'
    texture = 'assets/atlas.png'
    (src / texture).write_bytes(b'invalid')
    package.write_package(archive, src, [texture], [sprites.new_asset(texture)])
    scene = default_scene()
    plan = package.preview_package(archive, dst, scene)
    with pytest.raises(ValueError, match='Sprite image is invalid'):
        package.import_package(archive, dst, scene, plan)
    assert not (dst / texture).exists()
    assert not list(dst.glob('.creator-*'))


def test_shared_payload_extracted_once_with_independent_files(tmp_path, monkeypatch):
    src = create_project(tmp_path / 'A', 'A').parent
    dst = create_project(tmp_path / 'B', 'B').parent
    archive = tmp_path / 'sounds.nepack'
    scene = default_scene()
    names = ['assets/a.wav', 'assets/b.wav', 'assets/c.wav']
    for name in names:
        (src / name).write_bytes(b'shared')
    package.write_package(archive, src, names)
    plan = package.preview_package(archive, dst, scene)
    opened = []
    original = ZipFile.open

    def track_read(self, name, *args, **kwargs):
        if name != 'package.json':
            opened.append(name)
        return original(self, name, *args, **kwargs)

    monkeypatch.setattr(ZipFile, 'open', track_read)
    package.import_package(archive, dst, scene, plan)
    assert opened == [hashlib.sha256(b'shared').hexdigest()]
    (dst / names[0]).write_bytes(b'edited')
    assert (dst / names[1]).read_bytes() == (dst / names[2]).read_bytes() == b'shared'


def test_invalid_archive_is_atomic(tmp_path):
    root = create_project(tmp_path / 'Test', 'Test').parent
    archive = tmp_path / 'broken.nepack'
    scene = default_scene()
    digest = '0' * 64
    for path in ('assets/../broken.mp4', 'assets/broken.mp4'):
        with ZipFile(archive, 'w') as z:
            z.writestr('package.json', json.dumps(dict(version=1, files={path: digest}, definitions=[])))
            z.writestr(digest, b'partial')
        with pytest.raises(ValueError):
            preview = package.preview_package(archive, root, scene)
            package.import_package(archive, root, scene, preview)
        assert not (root / path).exists()


def test_rollback_keeps_a_concurrent_file(tmp_path, monkeypatch):
    src = create_project(tmp_path / 'A', 'A').parent
    dst = create_project(tmp_path / 'B', 'B').parent
    names = ['assets/a.mp4', 'assets/b.mp4']
    for name in names:
        (src / name).write_bytes(b'film')
    archive = tmp_path / 'video.nepack'
    scene = default_scene()
    package.write_package(archive, src, names)
    preview = package.preview_package(archive, dst, scene)
    link = package.os.link

    def concurrent(source, target):
        if target == dst / names[1]:
            target.write_bytes(b'local')
        link(source, target)

    monkeypatch.setattr(package.os, 'link', concurrent)
    with pytest.raises(FileExistsError):
        package.import_package(archive, dst, scene, preview)
    assert not (dst / names[0]).exists() and (dst / names[1]).read_bytes() == b'local'
