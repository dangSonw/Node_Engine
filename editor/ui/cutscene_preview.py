"""Dedicated native viewport for the unsaved visual tracks of a cutscene."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QObject, QProcessEnvironment, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QWindow
from PySide6.QtWidgets import QWidget

from editor.core.document import save_json
from editor.services import RuntimeClient


class CutscenePreview(QObject):
    position = Signal(float)
    status = Signal(str)
    playing = Signal(bool)

    def __init__(self, window, surface):
        super().__init__(surface)
        self.window = window
        self.surface = surface
        self.container = None
        self.folder = None
        self.client = RuntimeClient(self)
        env = QProcessEnvironment.systemEnvironment()
        env.insert('SDL_WINDOW_ACTIVATE_WHEN_SHOWN', '0')
        env.insert('SDL_AUDIO_DRIVER', 'dummy')
        self.client.process.setProcessEnvironment(env)
        self.client.log.connect(self._log)
        self.client.message.connect(self._receive)
        self.client.stopped.connect(self._stopped)
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self._advance)
        self.pending = None
        self.waiting = None
        self.play_requested = False
        self.closing = False
        self.last_log = ''

    def _log(self, message):
        self.last_log = message.strip()[-500:]

    def pause(self):
        self.timer.stop()
        self.play_requested = False
        self.playing.emit(False)

    def render(self, ir, seconds, duration, play):
        self.timer.stop()
        self.play_requested = play
        self.playing.emit(play)
        self.origin = seconds
        self.duration = duration
        self.status.emit('Preparing camera and animation preview…')
        if self.client.active:
            # Coalesce rapid edits while the previous native upload is in flight.
            self.pending = ir
            if self.waiting is None:
                self._reload()
            return
        exe = self.window.preview_executable()
        if exe is None:
            self.pause()
            self.status.emit('Use Build Game to prepare the native preview.')
            return
        self.last_log = ''
        self.folder = TemporaryDirectory(prefix='nodeengine-cutscene-')
        path = Path(self.folder.name) / 'preview.ir.json'
        try:
            save_json(path, ir)
            self.waiting = 'startup'
            self.client.start(exe, path, self.window.project_path.parent)
        except (OSError, RuntimeError, ValueError):
            self._cleanup()
            raise

    def _reload(self):
        try:
            self.waiting = self.client.send('load_ir', ir=self.pending)
        except (RuntimeError, ValueError) as error:
            self.waiting = None
            self.pause()
            self.status.emit(str(error))
        self.pending = None

    def _begin(self):
        self.client.send('play')
        self.waiting = self.client.send('pause')

    def _advance(self):
        # Step twice per presentation at 30 Hz. Wait for the last acknowledgement
        # before queuing more work so a slow renderer cannot accumulate requests.
        if self.waiting is None:
            self.client.send('step')
            self.waiting = self.client.send('step')

    def _receive(self, message):
        if self.closing:
            return
        event = message['event']
        if event == 'window_handle' and os.name == 'nt' and QGuiApplication.platformName() == 'windows':
            foreign = QWindow.fromWinId(message['handle'])
            if foreign:
                self.container = QWidget.createWindowContainer(foreign, self.surface)
                self.surface.layout().addWidget(self.container)
                self.surface.show()
        elif event == 'node_error':
            self.pause()
            self.waiting = None
            self.pending = None
            self.status.emit(message['message'])
        elif event == 'state' and self.waiting == 'startup':
            self.client.send('render_preferences', editor_fps=30, play_fps=30, vsync=True)
            self.client.send('mute', enabled=True)
            self.client.send('view_camera', game=True)
            if self.pending is None:
                self._begin()
            else:
                self._reload()
        elif event == 'frame_stepped' and self.timer.isActive():
            seconds = self.origin + message['frame'] / 60
            self.position.emit(min(seconds, self.duration))
            if seconds >= self.duration:
                self.pause()
        elif event == 'ack' and message['id'] == self.waiting:
            self.waiting = None
            if self.pending is not None:
                self._reload()
            elif message['command'] == 'load_ir':
                self._begin()
            elif message['command'] == 'pause':
                self.status.emit('Camera and animation preview · Drag the playhead to seek.')
                if self.play_requested:
                    self.timer.start(33)

    def _cleanup(self):
        self.pause()
        self.waiting = None
        self.pending = None
        if self.container:
            self.surface.hide()
            self.container.deleteLater()
            self.container = None
        if self.folder:
            self.folder.cleanup()
            self.folder = None

    def _stopped(self, code):
        self._cleanup()
        if not self.closing:
            detail = self.last_log if code else ''
            self.status.emit(detail or 'Preview closed.')

    def close(self):
        self.closing = True
        self.pause()
        if self.client.active:
            self.client.shutdown()
            if self.client.ready:
                self.client.socket.flush()
            process = self.client.process
            if not self.client.ready or not process.waitForFinished(500):
                process.kill()
                process.waitForFinished()
        self._cleanup()
