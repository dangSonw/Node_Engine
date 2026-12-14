"""Exercise the editor's real, muted local media player and transport."""
import time

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QPushButton

from editor.ui import media_preview
from editor.ui.audio import SoundLibraryDialog
from tests.test_audio import sound_scene
from tools.create_audio_demo import tone


def wait_for(condition):
    deadline = time.monotonic() + 8
    while not condition():
        QApplication.processEvents()
        assert time.monotonic() < deadline
        time.sleep(.01)


def test_preview_selected_sound(app, tmp_path, monkeypatch):
    scene = sound_scene(tmp_path)
    dlg = SoundLibraryDialog(scene, tmp_path)
    calls = []
    monkeypatch.setattr(media_preview, 'preview_media', lambda *args: calls.append(args))
    preview = next(b for b in dlg.findChildren(QPushButton) if b.text() == 'Preview…')
    preview.click()
    assert calls == [(dlg, tmp_path, 'assets/tone.wav', scene)]
    dlg.remove()
    assert not preview.isEnabled()
    dlg.close()


def test_local_waveform_play_pause_and_seek(app, tmp_path):
    pytest.importorskip('PySide6.QtMultimedia')
    path = tmp_path / 'tín hiệu.wav'
    tone(path, duration=2.)
    relative = 'assets/' + path.name
    library = {'music': dict(path=relative, author='Artist', license='CC0')}
    dlg = media_preview.MediaPreview(None, path, library, relative)
    dlg.mute.click()
    dlg.show()
    try:
        wait_for(lambda: dlg.seek.isEnabled() and dlg.wave.decoded_ms and not dlg.decoder.isDecoding())
        assert dlg.audio.isMuted()
        assert dlg.wave.isVisible() and dlg.wave.decoded_ms == pytest.approx(2000, abs=6)
        assert dlg.wave.envelope.pixelColor(512, 38).alpha() == 255
        assert 'Artist · CC0' in dlg.info.text()
        assert dlg.info.textFormat() == Qt.PlainText
        assert dlg.seek.maximum() == 2000 and not dlg.player.isPlaying()
        dlg.play.click()
        wait_for(lambda: dlg.player.position() > 0)
        dlg.play.click()
        wait_for(lambda: not dlg.player.isPlaying())
        dlg.seek.setValue(1200)
        wait_for(lambda: dlg.player.position() == 1200)
        assert dlg.time.text() == '00:01.2 / 00:02.0'
        dlg.play.click()
        wait_for(lambda: dlg.player.position() > 1200)
    finally:
        dlg.close()
    assert dlg.player.source().isEmpty()
    assert not dlg.player.isPlaying() and not dlg.decoder.isDecoding()


def test_wave_preserves_transients_and_silence_in_a_single_packet(app):
    import numpy as np
    wave = media_preview.Waveform(None)
    wave.duration = 250
    samples = np.zeros(2048, dtype=np.int16)
    samples[1537] = -32768
    wave.add_samples(250, samples)
    assert wave.envelope.pixelColor(768, 4).alpha() == 255
    assert wave.envelope.pixelColor(767, 38).alpha() == 0
    assert wave.envelope.pixelColor(769, 38).alpha() == 0
    wave.close()


CAPTIONS = '1\n00:00:00,200 --> 00:00:00,500\nBến tàu\n<i>Sương</i>\n\n2\n00:00:00,700 --> 00:00:01,000\nSáng'


@pytest.mark.parametrize('text', [
    'bad', CAPTIONS.replace(',200', ',500'), CAPTIONS.replace(',700', ',450'),
    CAPTIONS.replace('01,000', '90,000'), CAPTIONS+'\0', CAPTIONS+'x'*4096, 'ấ'*400000,
], ids=['format', 'zero', 'overlap', 'seconds', 'nul', 'long-cue', 'large-file'])
def test_invalid_captions_cannot_create_copy(tmp_path, text):
    path = tmp_path/'invalid.srt'
    with pytest.raises(ValueError):
        media_preview.save_caption_copy(path, text)
    assert not path.exists()


def test_srt_draft_wave_click_seek_and_undo(app, tmp_path, monkeypatch):
    pytest.importorskip('PySide6.QtMultimedia')
    path = tmp_path/'Tin nhắn.wav'
    tone(path, duration=2.)
    source = tmp_path/'Bến tàu.srt'
    original = CAPTIONS.replace('\n', '\r\n').encode('utf-8-sig')
    source.write_bytes(original)
    copy = tmp_path/'Bản sao.srt'
    dlg = media_preview.MediaPreview(None, path, {}, 'assets/'+path.name)
    dlg.mute.click()
    dlg.show()
    editor = dlg.editor
    try:
        wait_for(lambda: dlg.seek.isEnabled() and dlg.wave.isVisible())
        dlg.edit_captions.click()
        monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *args: (str(source), ''))
        editor.load()
        assert dlg.external and dlg.subtitles.currentText() == 'SRT draft'
        assert dlg.caption.textFormat() == Qt.PlainText
        assert len(dlg.wave.markers) == 2
        for ms, text in [(200,'Bến tàu\n<i>Sương</i>'), (500,''), (770,'Sáng'), (1000,''), (199,'')]:
            dlg.seek.setValue(ms)
            wait_for(lambda: dlg.player.position() == ms and dlg.caption.text() == text)
        dlg.select_track(0)
        assert not dlg.wave.markers and dlg.caption.isHidden()
        dlg.select_track(1)
        QTest.mouseClick(dlg.wave, Qt.LeftButton, pos=QPoint(round(dlg.wave.width()*.75), 38))
        wait_for(lambda: abs(dlg.player.position() - 1500) < 5)
        editor.insert_cue()
        assert editor.text.textCursor().selectedText() == 'Caption'
        editor.text.insertPlainText('Lời nhắn')
        editor.apply()
        assert dlg.caption.text() == 'Lời nhắn'
        assert dlg.cues[2][1] == 2000 and len(dlg.wave.markers) == 3
        editor.text.insertPlainText('\n\ninvalid')
        editor.apply()
        assert 'Caption 4' in editor.status.text() and len(dlg.cues) == 3
        editor.text.undo()
        assert editor.text.toPlainText().endswith('Lời nhắn')
        monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args, **kw: (str(source), ''))
        editor.save()
        assert source.read_bytes() == original and editor.text.document().isModified()
        monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.Cancel)
        editor.load()
        assert editor.text.toPlainText().endswith('Lời nhắn')
        dlg.reject()
        assert dlg.isVisible()
        monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args, **kw: (str(copy), ''))
        editor.save()
        assert media_preview.parse_captions(copy.read_text('utf8')) == dlg.cues
        assert not editor.text.document().isModified()
        assert not list(tmp_path.glob('.caption-*'))
    finally:
        monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.Discard)
        dlg.close()
    assert dlg.player.source().isEmpty()


def test_long_audio_keeps_caption_clock_without_second_decoder(app, tmp_path):
    import wave
    pytest.importorskip('PySide6.QtMultimedia')
    path = tmp_path/'dialogue.wav'
    with wave.open(str(path), 'wb') as stream:
        stream.setparams((1, 1, 8000, 0, 'NONE', ''))
        minute = bytes([128]) * (8000*60)
        for _ in range(21):
            stream.writeframesraw(minute)
    dlg = media_preview.MediaPreview(None, path, {}, 'assets/dialogue.wav')
    dlg.mute.click()
    dlg.show()
    try:
        wait_for(lambda: dlg.seek.isEnabled() and dlg.player.duration() == 1260000)
        dlg.use_captions(media_preview.parse_captions('1\n00:20:59,000 --> 00:21:00,000\nTạm biệt'))
        dlg.seek.setValue(1259500)
        wait_for(lambda: dlg.caption.text() == 'Tạm biệt')
        assert dlg.wave.isHidden() and dlg.decoder is None
    finally:
        dlg.close()
