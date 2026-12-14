"""On-demand audio and video inspection with separate, timed caption drafts."""
from bisect import bisect_right
from pathlib import Path
import re

from PySide6.QtCore import Qt, QUrl, Signal, QTemporaryFile
from PySide6.QtGui import QColor, QPainter, QImage, QTextCursor
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QMessageBox,
                               QPlainTextEdit, QPushButton, QSlider, QVBoxLayout, QWidget)

from editor.core.creator_package import media_kind
from editor.core.projects import project_child
from editor.core.scene import asset_path


def preview_media(parent, root, relative, scene):
    try:
        path = project_child(root, asset_path(relative))
        if not path.is_file() or media_kind(path) not in ('Audio', 'Video'):
            raise ValueError('Select an existing audio or video file.')
        dialog = MediaPreview(parent, path, scene.get('library_assets', {}), relative)
    except (ValueError, OSError, ImportError) as error:
        message = 'Preview requires PySide6 Qt Multimedia.' if isinstance(error, ImportError) else str(error)
        QMessageBox.warning(parent, 'Media preview', message)
        return
    dialog.exec()
    dialog.deleteLater()


def timestamp(ms):
    minutes, seconds = divmod(max(0, ms) // 1000, 60)
    return f'{minutes:02d}:{seconds:02d}.{ms % 1000 // 100}'


MAX_SRT_BYTES = 1024 * 1024
SRT_TIME = r'([0-9]{2,3}):([0-5][0-9]):([0-5][0-9]),([0-9]{3})'
SRT_RANGE = re.compile(SRT_TIME + r'\s*-->\s*' + SRT_TIME)


def _milliseconds(fields):
    hours, minutes, seconds, ms = map(int, fields)
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + ms


def _timecode(ms):
    seconds, millis = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f'{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}'


def parse_captions(text):
    """Accept ordered, plain UTF-8 SubRip cues. End times are exclusive."""
    if len(text) > MAX_SRT_BYTES or len(text.encode('utf8')) > MAX_SRT_BYTES or '\0' in text:
        raise ValueError('Use up to 1 MiB of UTF-8 captions without NUL characters.')
    text = text.removeprefix('\ufeff').replace('\r\n', '\n').replace('\r', '\n').strip()
    cues = []
    if not text:
        return cues
    for number, block in enumerate(re.split(r'\n(?:[ \t]*\n)+', text, maxsplit=4096), 1):
        if number > 4096:
            raise ValueError('Use up to 4096 captions per track.')
        lines = block.split('\n')
        match = SRT_RANGE.fullmatch(lines[1].strip()) if len(lines) >= 3 else None
        if not match or not lines[0].strip().isdecimal():
            raise ValueError(f'Caption {number} needs an index, HH:MM:SS,mmm --> HH:MM:SS,mmm and text.')
        start, end = _milliseconds(match.groups()[:4]), _milliseconds(match.groups()[4:])
        if start >= end or (cues and start < cues[-1][1]):
            raise ValueError(f'Caption {number} must have positive duration and follow the previous cue.')
        caption = '\n'.join(lines[2:])
        if not caption.strip() or len(caption) > 4096:
            raise ValueError(f'Use 1–4096 characters in caption {number}.')
        cues.append((start, end, caption))
    return cues


def save_caption_copy(path, text):
    """Publish a complete new subtitle file without replacing an existing track."""
    if path.suffix.lower() != '.srt' or not parse_captions(text):
        raise ValueError('Choose a new .srt filename and supply at least one caption.')
    data = text.encode('utf8')
    staged = QTemporaryFile(str(path.parent / '.caption-XXXXXX'))
    if not staged.open() or staged.write(data) != len(data) or not staged.flush():
        raise OSError(staged.errorString())
    staged.close()
    if not staged.rename(str(path)):
        raise OSError('Choose a new filename. ' + staged.errorString())
    staged.setAutoRemove(False)


class Waveform(QWidget):
    """Rasterize decoded peaks once so seeking and repaint cost stay bounded."""

    scrubbed = Signal(int)

    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedHeight(76)
        self.setAccessibleName('Audio waveform')
        self.envelope = QImage(1024, self.height(), QImage.Format_ARGB32_Premultiplied)
        self.envelope.fill(Qt.transparent)
        self.decoded_ms = 0
        self.time = 0
        self.duration = 0
        self.starts = []
        self.markers = []

    def add_samples(self, duration, samples):
        import numpy as np
        if duration <= 0 or not len(samples) or self.duration <= 0:
            return
        scale = self.envelope.width() / self.duration
        start = self.decoded_ms
        self.decoded_ms += duration
        left = int(start * scale)
        right = min(self.envelope.width(), int(np.ceil(self.decoded_ms * scale)))
        if left >= right:
            return
        # A decoder packet can span many columns. Preserve short transients and
        # merge peaks from adjacent packets by painting outwards from center.
        offsets = np.ceil((np.arange(left, right) / scale - start) * len(samples) / duration)
        offsets = np.clip(offsets, 0, len(samples)-1).astype(np.intp)
        peaks = np.maximum.reduceat(np.abs(samples.astype(np.int32)), offsets)
        center = self.height() // 2
        painter = QPainter(self.envelope)
        color = QColor('#53c4ba')
        for x, height in enumerate(np.rint(peaks * ((center-2) / 32768)).astype(int).tolist(), left):
            if height:
                painter.fillRect(x, center-height, 1, height*2, color)
        painter.end()
        if self.isHidden():
            self.show()
        if int(self.decoded_ms * scale) > left:
            self.update()

    def _scrub(self, event):
        if self.duration and self.width():
            x = min(max(0, event.position().x()), self.width())
            self.scrubbed.emit(round(self.duration * x / self.width()))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._scrub(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            self._scrub(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor('#141e2a'))
        center = self.height() // 2
        painter.setPen(QColor('#405671'))
        painter.drawLine(0, center, self.width(), center)
        if self.duration <= 0:
            return
        scale = self.width() / self.duration
        painter.drawImage(self.rect(), self.envelope)
        painter.setPen(QColor('#f2f1e9'))
        for x in self.markers:
            painter.drawLine(x, 0, x, 8)
        x = min(self.width()-1, round(self.time * scale))
        painter.setPen(QColor('#ffd36d'))
        painter.drawLine(x, 0, x, self.height())

    def set_markers(self, starts):
        self.starts = starts
        self.markers = sorted({round(ms * self.width() / self.duration) for ms in starts
                               if ms < self.duration})
        self.update()

    def resizeEvent(self, event):
        self.set_markers(self.starts)
        super().resizeEvent(event)


class CaptionEditor(QWidget):
    """Edit external SubRip tracks independently of embedded audio/video data."""

    def __init__(self, parent):
        super().__init__(parent)
        self.preview = parent
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        for name, callback in [('Open SRT…', self.load), ('Cue here', self.insert_cue),
                               ('Preview draft', self.apply), ('Save copy…', self.save)]:
            button = QPushButton(name)
            button.setAutoDefault(False)
            button.clicked.connect(callback)
            actions.addWidget(button)
        self.text = QPlainTextEdit()
        self.text.setAccessibleName('SubRip caption draft')
        self.text.setMaximumHeight(136)
        self.text.setPlaceholderText('1\n00:00:00,000 --> 00:00:02,000\nCaption')
        layout.addWidget(self.text)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status)

    def may_discard(self):
        if not self.text.document().isModified():
            return True
        return QMessageBox.question(self, 'Unsaved captions', 'Discard the unsaved caption draft?',
                                    QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Cancel) == QMessageBox.Discard

    def load(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Open captions', '', 'SubRip (*.srt)')
        if not path:
            return
        try:
            with Path(path).open('rb') as stream:
                data = stream.read(MAX_SRT_BYTES+1)
            if len(data) > MAX_SRT_BYTES:
                raise ValueError('Caption file exceeds 1 MiB.')
            text = data.decode('utf-8-sig')
            cues = parse_captions(text)
            if not cues:
                raise ValueError('No captions in this file.')
        except (ValueError, OSError) as error:
            self.status.setText(str(error))
            return
        if not self.may_discard():
            return
        cursor = self.text.textCursor()
        cursor.select(QTextCursor.Document)
        cursor.insertText(text)
        self.text.document().setModified(False)
        self.preview.use_captions(cues)
        self.status.setText(f'Loaded {len(cues)} cues from {Path(path).name}.')

    def insert_cue(self):
        try:
            cues = parse_captions(self.text.toPlainText())
        except ValueError as error:
            self.status.setText(str(error))
            return
        player = self.preview.player
        start = player.position()
        end = min(start+2000, player.duration())
        if end <= start or (cues and start < cues[-1][1]):
            self.status.setText('Seek beyond the last cue and before the end of the clip.')
            return
        if len(cues) >= 4096:
            self.status.setText('Use up to 4096 captions per track.')
            return
        cursor = self.text.textCursor()
        cursor.movePosition(QTextCursor.End)
        gap = '\n\n' if cues else ''
        cursor.insertText(f'{gap}{len(cues)+1}\n{_timecode(start)} --> {_timecode(end)}\nCaption')
        cursor.movePosition(QTextCursor.StartOfLine, QTextCursor.KeepAnchor)
        self.text.setTextCursor(cursor)
        self.text.setFocus()
        self.status.clear()

    def apply(self):
        try:
            cues = parse_captions(self.text.toPlainText())
        except ValueError as error:
            self.status.setText(str(error))
            return
        self.preview.use_captions(cues)
        self.status.setText(f'Previewing {len(cues)} cues.')

    def save(self):
        path, _ = QFileDialog.getSaveFileName(self, 'Save new captions', '', 'SubRip (*.srt)',
                                              options=QFileDialog.DontConfirmOverwrite)
        if not path:
            return
        try:
            save_caption_copy(Path(path), self.text.toPlainText())
        except (ValueError, OSError) as error:
            self.status.setText(str(error))
            return
        self.text.document().setModified(False)
        self.status.setText(f'Saved {Path(path).name}.')


class MediaPreview(QDialog):
    def __init__(self, parent, path, library, relative):
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QMediaMetaData
        super().__init__(parent)
        self.setWindowTitle(path.name)
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.audio.setVolume(.5)
        self.player.setAudioOutput(self.audio)
        self.decoder = None
        self.cues = []
        self.starts = []
        self.external = False
        self.wave = Waveform(self)
        self.wave.scrubbed.connect(self.seek_to)
        self.wave.setToolTip('Click or drag to seek. Markers show caption starts.')
        self.wave.setCursor(Qt.PointingHandCursor)
        if media_kind(path) == 'Video':
            from PySide6.QtMultimediaWidgets import QVideoWidget
            video = QVideoWidget(self)
            video.setMinimumSize(480, 270)
            self.player.setVideoOutput(video)
            layout.addWidget(video, 1)
        self.caption = QLabel()
        self.caption.setTextFormat(Qt.PlainText)
        self.caption.setWordWrap(True)
        self.caption.setAlignment(Qt.AlignCenter)
        self.caption.setFixedHeight(3 * self.caption.fontMetrics().lineSpacing())
        self.caption.hide()
        layout.addWidget(self.caption)
        layout.addWidget(self.wave)
        self.wave.hide()
        self.seek = QSlider(Qt.Horizontal)
        self.seek.setAccessibleName('Seek in milliseconds')
        self.seek.setEnabled(False)
        self.seek.setRange(0, 0)
        layout.addWidget(self.seek)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.play = QPushButton('Play')
        self.play.setEnabled(False)
        row.addWidget(self.play)
        self.time = QLabel()
        row.addWidget(self.time)
        row.addStretch()
        self.mute = QPushButton('Mute')
        self.mute.setCheckable(True)
        self.mute.toggled.connect(self.audio.setMuted)
        row.addWidget(self.mute)
        self.subtitles = QComboBox()
        self.subtitles.setAccessibleName('Subtitles')
        self.subtitles.hide()
        self.subtitles.activated.connect(self.select_track)
        row.addWidget(self.subtitles)
        self.edit_captions = QPushButton('Captions…')
        self.edit_captions.setCheckable(True)
        row.addWidget(self.edit_captions)
        self.editor = CaptionEditor(self)
        self.editor.hide()
        layout.addWidget(self.editor)
        self.edit_captions.toggled.connect(self.editor.setVisible)
        info = [path.suffix[1:].upper(), f'{path.stat().st_size:,} bytes']
        for record in library.values():
            if isinstance(record, dict) and record.get('path') == relative:
                info.extend(str(record[k]) for k in ('title', 'author', 'license', 'url') if record.get(k))
                break
        self.info = QLabel()
        self.info.setTextFormat(Qt.PlainText)
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.info)
        self.error = QLabel()
        self.error.setTextFormat(Qt.PlainText)
        self.error.setWordWrap(True)
        layout.addWidget(self.error)

        def metadata():
            meta = self.player.metaData()
            keys = QMediaMetaData.Key
            fields = [meta.stringValue(key) for key in (keys.Title, keys.AudioCodec, keys.VideoCodec,
                                                        keys.Resolution, keys.Copyright)]
            self.info.setText(' · '.join(dict.fromkeys(filter(None, info + fields))))
            self.subtitles.clear()
            self.subtitles.addItem('Subtitles off', -1)
            for i, track in enumerate(self.player.subtitleTracks()):
                self.subtitles.addItem(track.stringValue(keys.Language) or f'Track {i+1}', i)
            if self.cues:
                self.subtitles.addItem('SRT draft', -2)
            track = -2 if self.external else self.player.activeSubtitleTrack()
            self.subtitles.setCurrentIndex(self.subtitles.findData(track))
            self.subtitles.setVisible(self.subtitles.count() > 1)

        self.refresh_metadata = metadata
        self.player.tracksChanged.connect(metadata)
        self.player.metaDataChanged.connect(metadata)
        self.player.durationChanged.connect(self.duration_changed)
        self.player.hasAudioChanged.connect(self.maybe_decode)
        self.player.seekableChanged.connect(self.seek.setEnabled)
        self.player.positionChanged.connect(self.position_changed)
        self.player.playingChanged.connect(lambda playing: self.play.setText('Pause' if playing else 'Play'))
        self.player.errorOccurred.connect(self.failed)
        self.seek.valueChanged.connect(self.seek_to)
        self.play.clicked.connect(self.toggle)
        self.finished.connect(self.release)
        metadata()
        self.position_changed(0)
        self.player.setSource(QUrl.fromLocalFile(str(path)))

    def use_captions(self, cues):
        self.cues = cues
        self.starts = [cue[0] for cue in cues]
        self.refresh_metadata()
        self.select_track(self.subtitles.findData(-2 if cues else -1))

    def select_track(self, index):
        track = self.subtitles.itemData(index)
        self.external = track == -2
        self.player.setActiveSubtitleTrack(max(track, -1))
        self.subtitles.setCurrentIndex(index)
        self.caption.setVisible(self.external)
        self.wave.set_markers(self.starts if self.external else [])
        self.position_changed(self.player.position())

    def done(self, result):
        if self.editor.may_discard():
            super().done(result)

    def failed(self, error, message):
        self.error.setText(message or 'Media decoder unavailable')
        self.play.setEnabled(False)

    def toggle(self):
        if self.player.isPlaying():
            self.player.pause()
        else:
            self.player.play()

    def duration_changed(self, duration):
        self.play.setEnabled(duration > 0)
        self.seek.setMaximum(min(duration, 2**31-1))
        self.wave.duration = duration
        self.wave.set_markers(self.starts if self.external else [])
        self.position_changed(self.player.position())
        self.maybe_decode()

    def maybe_decode(self):
        if self.decoder or not self.player.hasAudio() or not 0 < self.player.duration() <= 20*60*1000:
            return
        from PySide6.QtMultimedia import QAudioDecoder, QAudioFormat
        self.decoder = QAudioDecoder(self)
        fmt = QAudioFormat()
        fmt.setChannelCount(1)
        fmt.setSampleRate(8000)
        fmt.setSampleFormat(QAudioFormat.Int16)
        self.decoder.setAudioFormat(fmt)
        self.decoder.setSource(self.player.source())
        self.decoder.bufferReady.connect(self.add_peak)
        self.decoder.finished.connect(self.wave.update)
        self.decoder.start()

    def add_peak(self):
        import numpy as np
        buffer = self.decoder.read()
        if not buffer.isValid() or not buffer.frameCount() or self.wave.duration <= 0:
            return
        if self.wave.decoded_ms > 20*60*1000:
            self.decoder.stop()
            self.wave.hide()
            return
        samples = np.frombuffer(buffer.constData(), dtype=np.int16, count=buffer.sampleCount())
        self.wave.add_samples(buffer.duration()/1000, samples)

    def seek_to(self, ms):
        if self.player.isSeekable():
            self.player.setPosition(ms)

    def position_changed(self, ms):
        if not self.seek.isSliderDown():
            self.seek.blockSignals(True)
            self.seek.setValue(ms)
            self.seek.blockSignals(False)
        self.time.setText(f'{timestamp(ms)} / {timestamp(self.player.duration())}')
        if self.external:
            index = bisect_right(self.starts, ms) - 1
            text = self.cues[index][2] if index >= 0 and ms < self.cues[index][1] else ''
            if self.caption.text() != text:
                self.caption.setText(text)
        self.wave.time = ms
        self.wave.update()

    def release(self):
        if self.decoder:
            self.decoder.stop()
            self.decoder.setSource(QUrl())
        self.player.stop()
        self.player.setSource(QUrl())
