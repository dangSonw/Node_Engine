import os
import struct

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QDialog

from editor.core.animation_clips import model_clips
from editor.core.animation_keys import Track, read_tracks, save_animated_copy
from editor.core.assets import model_document
from editor.core.document import create_project
from editor.ui.animation_keys import AnimationKeysDialog
from editor.ui.animation_notifies import AnimationNotifiesDialog
from editor.ui.main_window import MainWindow
from tests.test_animation_notifies_editor import wait_for_clips
from tools.animation_fixture import add_accessor, rig, write


@pytest.mark.parametrize('mode', ['external', 'embedded', 'glb'])
def test_edit_preserves_inputs_and_other_clips(tmp_path, mode):
    source = write(tmp_path / 'assets/rig', *rig(), mode)
    before = {p: p.read_bytes() for p in source.parent.iterdir()}
    original = model_document(source)
    tracks = read_tracks(source, original, 0)
    tracks[1, 'translation'].keys = [(4, 8, 2, 3), (0, 2, 2, 3)]
    tracks[0, 'rotation'].keys[1] = (2, 0, 0, 2, 0)
    relative, clips = save_animated_copy(tmp_path, source, original, 0, 'Linear', tracks)
    assert all(p.read_bytes() == data for p, data in before.items())
    assert relative.startswith('assets/rig-animated/')
    assert clips[0].duration == 4
    copy = tmp_path / relative
    doc = model_document(copy)
    assert doc['animations'][1:] == original['animations'][1:]
    assert doc['nodes'] == original['nodes']
    assert doc['meshes'] == original['meshes']
    saved = read_tracks(copy, doc, 0)
    assert saved[1, 'translation'].keys == [(0, 2, 2, 3), (4, 8, 2, 3)]
    assert saved[0, 'rotation'].keys[1] == (2, 0, 0, 1, 0)
    if mode == 'external':
        assert (copy.parent / 'animation data.bin').read_bytes() == before[source.parent / 'animation data.bin']
    second, _ = save_animated_copy(tmp_path, source, original, 0, 'Linear', tracks)
    assert second != relative
    assert model_document(copy) == doc


@pytest.mark.parametrize('external', [False, True])
def test_glb_animation_preserves_padded_binary_and_extension_chunks(tmp_path, external):
    doc, binary = rig()
    binary.extend(bytes(range(256)) * 1024 + b'end')
    directory = tmp_path / 'assets/rig'
    if external:
        path = write(directory, doc, binary, 'external')
        encoded = path.read_bytes()
        encoded += b' ' * (-len(encoded) % 4)
        source = path.with_suffix('.glb')
        content = bytearray(struct.pack('<4sIII4s', b'glTF', 2, 0, len(encoded), b'JSON') + encoded)
    else:
        source = write(directory, doc, binary, 'glb')
        content = bytearray(source.read_bytes())
    extension = struct.pack('<I4s', 8, b'EXTR') + b'trailing'
    content.extend(extension)
    struct.pack_into('<I', content, 8, len(content))
    source.write_bytes(content)

    original = model_document(source)
    tracks = read_tracks(source, original, 2)
    tracks[1, 'translation'].keys[0] = (0, 1, 2, 3, 0, 0, 0, 6, 0, 0)
    relative, _ = save_animated_copy(tmp_path, source, original, 2, 'Cubic', tracks)
    output = tmp_path / relative
    saved = model_document(output)
    assert read_tracks(output, saved, 2) == tracks
    assert source.read_bytes() == content
    data = output.read_bytes()
    json_size, = struct.unpack_from('<I', data, 12)
    tail = data[20 + json_size:]
    if external:
        assert tail == extension
        assert (output.parent / 'animation data.bin').read_bytes() == binary
    else:
        size, kind = struct.unpack_from('<I4s', tail)
        assert kind == b'BIN\0' and size == saved['buffers'][0]['byteLength']
        padded = binary + bytes(-len(binary) % 4)
        assert tail[8:8 + len(padded)] == padded
        assert tail[8 + size:] == extension


@pytest.mark.parametrize('target,keys,reason', [
    ((1, 'translation'), [(1, 2, 3, 4), (1.00000001, 5, 6, 7)], 'float32 time'),
    ((0, 'rotation'), [(0, 0, 0, 0, 0)], 'nonzero rotation'),
    ((1, 'translation'), [(0, 1e100, 3, 4)], 'finite'),
    ((1, 'scale'), [(-1, 1, 2, 3)], 'nonnegative time'),
    ((1, 'translation'), [(0, 'nan', 2, 3)], 'finite'),
    ((3, 'translation'), [(0, 1, 2, 3)], 'TRS node'),
])
def test_invalid_key_writes_nothing(tmp_path, target, keys, reason):
    source = write(tmp_path / 'assets/rig', *rig())
    doc = model_document(source)
    with pytest.raises(ValueError, match=reason):
        save_animated_copy(tmp_path, source, doc, None, 'Dance', {target: Track('LINEAR', keys)})
    assert list((tmp_path / 'assets').iterdir()) == [source.parent]


def test_incomplete_cubic_track_and_cancel_new_clip(app, tmp_path):
    doc, binary = rig()
    sampler = doc['animations'][2]['samplers'][0]
    doc['accessors'][sampler['output']]['count'] = 2
    source = write(tmp_path / 'assets/rig', doc, binary, 'glb')
    relative = source.relative_to(tmp_path).as_posix()
    editor = AnimationKeysDialog(None, tmp_path, [relative], model_clips(source, relative)[2])
    assert 'output count' in editor.error.text()
    assert not editor.save.isEnabled()
    editor.clip.setCurrentIndex(0)
    editor.name.setText('Step (2)')
    editor.add.click()
    editor.save.click()
    assert 'unique' in editor.error.text()
    editor.reject()
    assert list((tmp_path / 'assets').iterdir()) == [source.parent]
    editor.deleteLater()


@pytest.mark.parametrize('mode', ['external', 'glb', 'image', 'reverted'])
def test_cubic_editor_rejects_changed_inputs_with_original_stat(app, tmp_path, mode):
    doc, binary = rig()
    directory = tmp_path / 'assets/rig'
    if mode == 'image':
        doc['images'] = [{'uri': 'texture.png'}]
    source = write(directory, doc, binary, 'glb' if mode == 'glb' else 'external')
    if mode == 'image':
        (directory / 'texture.png').write_bytes(b'original')
    relative = source.relative_to(tmp_path).as_posix()
    clip = model_clips(source, relative)[2]
    editor = AnimationKeysDialog(None, tmp_path, [relative], clip)
    try:
        assert editor.table.item(0, 1).text() == '1.0'
        if mode == 'image':
            path = directory / 'texture.png'
            changed = b'modified'
        else:
            path = source if mode == 'glb' else directory / 'animation data.bin'
            output = doc['animations'][2]['samplers'][0]['output']
            view = doc['bufferViews'][doc['accessors'][output]['bufferView']]
            changed = bytearray(path.read_bytes())
            offset = changed.index(binary) + view['byteOffset'] + struct.calcsize('<3f')
            struct.pack_into('<f', changed, offset, 6.5)
        stat = path.stat()
        path.write_bytes(changed)
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        assert path.stat().st_size == stat.st_size and path.stat().st_mtime_ns == stat.st_mtime_ns
        if mode == 'reverted':
            editor.clip.setCurrentIndex(0)
            editor.clip.setCurrentIndex(3)
            assert editor.table.item(0, 1).text() == '6.5'
            path.write_bytes(binary)
            changed = binary
        editor.table.item(1, 1).setText('7')
        editor.save.click()
        assert 'Reopen' in editor.error.text()
        assert editor.result() != QDialog.Accepted
        assert editor.table.item(1, 1).text() == '7'
        assert path.read_bytes() == changed
        assert list((tmp_path / 'assets').iterdir()) == [directory]
        assert not list(tmp_path.glob('.animation-*'))
    finally:
        editor.deleteLater()


@pytest.mark.parametrize('mode', ['external', 'embedded', 'glb'])
def test_cubic_animation_editor_preserves_slopes(app, tmp_path, mode):
    source = write(tmp_path / 'assets/rig', *rig(), mode)
    relative = source.relative_to(tmp_path).as_posix()
    original = model_document(source)
    editor = AnimationKeysDialog(None, tmp_path, [relative], model_clips(source, relative)[2])
    try:
        assert editor.save.isEnabled() and editor.mode.currentText() == 'CUBICSPLINE'
        table = editor.table
        assert table.horizontalHeaderItem(7).text() == 'Out X'
        assert table.item(0, 7).text() == '4.0'
        table.item(0, 7).setText('6')
        table.item(1, 4).setText('-1')
        editor.mode.setCurrentText('STEP')
        assert table.isColumnHidden(4)
        editor.mode.setCurrentText('CUBICSPLINE')
        assert not table.isColumnHidden(4) and table.item(0, 7).text() == '6'
        editor.channel.setCurrentIndex(1)
        assert editor.channel.currentData() == (0, 'rotation')
        assert editor.mode.currentText() == 'LINEAR' and not table.isColumnHidden(4)
        editor.add.click()
        editor.mode.setCurrentText('CUBICSPLINE')
        assert table.item(0, 12).text() == '0'
        table.item(0, 11).setText('2')
        editor.save.click()
        assert 'at least two keys' in editor.error.text()
        assert list((tmp_path / 'assets').iterdir()) == [source.parent]
        editor.add.click()
        assert table.item(1, 11).text() == '0'
        table.item(1, 3).setText('3')
        table.item(1, 4).setText('0')
        table.item(1, 8).setText('-4')
        editor.channel.setCurrentIndex(3)
        assert table.item(1, 4).text() == '-1'
        editor.save.click()
        assert editor.result() == QDialog.Accepted, editor.error.text()
        output = tmp_path / editor.relative
        doc = model_document(output)
        tracks = read_tracks(output, doc, 2)
        assert tracks[1, 'translation'].keys == [(0, 1, 0, 0, 0, 0, 0, 6, 0, 0),
                                                 (2, 5, 0, 0, -1, 0, 0, 0, 0, 0)]
        assert tracks[0, 'rotation'].keys == [(0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 2, 0),
                                              (1, 0, 0, 1, 0, 0, 0, 0, -4, 0, 0, 0, 0)]
        assert read_tracks(output, doc, 3) == read_tracks(source, original, 3)
        assert model_document(source) == original
    finally:
        editor.deleteLater()


@pytest.mark.parametrize('padded', [False, True])
def test_cubic_triplets_across_buffer_boundaries(tmp_path, padded):
    doc, data = rig()
    sampler = doc['animations'][2]['samplers'][0]
    count = 2048  # Three VEC3s per key cross the 64 KiB read boundary inside a triplet.
    sampler['input'] = add_accessor(doc, data, [[i] for i in range(count)], 'SCALAR')
    vectors = [(i, j, 0) for i in range(count) for j in (-1, 0, 1)]
    if padded:
        sampler['output'] = add_accessor(doc, data, [(99, *v) for v in vectors], 'VEC4')
        accessor = doc['accessors'][sampler['output']]
        accessor.update(type='VEC3', byteOffset=struct.calcsize('<f'))
        doc['bufferViews'][accessor['bufferView']]['byteStride'] = 16
    else:
        sampler['output'] = add_accessor(doc, data, vectors, 'VEC3')
    source = write(tmp_path, doc, data, 'glb')
    track = read_tracks(source, model_document(source), 2)[1, 'translation']
    assert track.keys == [(i, i, 0, 0, i, -1, 0, i, 1, 0) for i in range(count)]


@pytest.mark.parametrize('change,reason', [
    ({'time': 0}, 'float32 time'),
    ({'incoming': float('inf')}, 'finite'),
    ({'outgoing': 1e90}, 'finite'),
])
def test_bad_cubic_slope_or_time_has_no_side_effects(tmp_path, change, reason):
    source = write(tmp_path / 'assets/rig', *rig(), 'glb')
    second = [change.get('time', 1), 1, 1, 1, change.get('incoming', 0), 0, 0,
              0, change.get('outgoing', 0), 0]
    track = Track('CUBICSPLINE', [[0, 1, 1, 1, 0, 0, 0, 0, 0, 0], second])
    with pytest.raises(ValueError, match=reason):
        save_animated_copy(tmp_path, source, model_document(source), None, 'Stretch', {(1, 'scale'): track})
    assert list((tmp_path / 'assets').iterdir()) == [source.parent]


def test_static_model_to_playback_state_and_edit_copy(app, tmp_path, monkeypatch):
    path = create_project(tmp_path / 'game', 'Keyframes')
    doc, binary = rig()
    del doc['animations']
    source = write(path.parent / 'assets/models', doc, binary, 'glb')
    original = source.read_bytes()
    settings = QSettings(str(tmp_path / 'layout.ini'), QSettings.IniFormat)
    window = MainWindow(path, settings)

    def create(dialog):
        dialog.show()
        assert 'rig.glb' in dialog.model.currentText()
        assert dialog.channel.count() == 9
        dialog.name.setText('Bounce')
        dialog.channel.setCurrentIndex(3)
        dialog.add.click()
        assert dialog.table.item(0, 1).text() == '1'
        dialog.add.click()
        dialog.table.item(1, 0).setText('0')
        dialog.save.click()
        assert 'same float32 time' in dialog.error.text()
        assert not dialog.result()
        dialog.table.item(1, 0).setText('2')
        dialog.table.item(1, 2).setText('4')
        dialog.channel.setCurrentIndex(2)
        dialog.mode.setCurrentText('STEP')
        dialog.add.click()
        dialog.add.click()
        dialog.add.click()
        dialog.remove.click()
        assert dialog.table.rowCount() == 2
        dialog.table.item(1, 1).setText('2')
        dialog.channel.setCurrentIndex(3)
        assert dialog.table.item(1, 2).text() == '4'
        assert dialog.mode.currentText() == 'LINEAR'
        dialog.save.click()
        assert dialog.result() == QDialog.Accepted, dialog.error.text()
        return dialog.result()

    def author(dialog):
        dialog.show()
        wait_for_clips(app, dialog)
        assert dialog.keyframes.isEnabled() and not dialog.clips.isEnabled()
        dialog.keyframes.click()
        assert dialog.clips.currentData().name == 'Bounce'
        assert dialog.durations['Bounce'] == 2
        dialog.add_state.click()
        dialog.states.item(0, 0).setText('jump')
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(AnimationKeysDialog, 'exec', create)
    monkeypatch.setattr(AnimationNotifiesDialog, 'exec', author)
    try:
        window.actions['Animation Notifies…'].trigger()
        assert source.read_bytes() == original
        relative = window.project['assets'][-1]
        item = next(window.assets.item(i) for i in range(window.assets.count())
                    if window.assets.item(i).data(Qt.UserRole) == relative)
        window.instantiate_asset(item)
        assert window.save_project() and window.open_project(path)
        assert any(entity.get('mesh') == relative for entity in window.scene['entities'])
        assert window.scene['features']['3d']['animation']['states']['jump']['clip'] == 'Bounce'
        output = path.parent / relative
        tracks = read_tracks(output, model_document(output), 0)
        assert tracks[0, 'scale'] == Track('STEP', [(0, 1, 1, 1), (1, 2, 1, 1)])
        clip = model_clips(output, relative)[0]
        editor = AnimationKeysDialog(window, path.parent, [relative], clip)
        assert editor.table.rowCount() == 2
        assert editor.channel.currentData() == (1, 'translation')
        editor.table.item(1, 0).setText('3')
        editor.accept()
        assert editor.result() == QDialog.Accepted, editor.error.text()
        assert editor.saved_clips[0].duration == 3
        assert model_clips(output, relative)[0].duration == 2
    finally:
        window.deleteLater()
