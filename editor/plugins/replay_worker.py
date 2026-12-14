"""One serial, idle-expiring native replay process per NodeSCP session."""
import json

from PySide6.QtCore import QProcess, QTimer


class ReplayWorker:
    def __init__(self, parent):
        self.parent = parent
        self.process = None
        self.callback = None
        self.unsupported = None
        self.idle = QTimer(parent)
        self.idle.setSingleShot(True)
        self.idle.timeout.connect(self.stop)

    def stop(self):
        self.idle.stop()
        self.callback = None
        process, self.process = self.process, None
        if process:
            if process.state() != QProcess.NotRunning:
                process.kill()
                process.waitForFinished(1000)
            process.deleteLater()

    def run(self, executable, project, command, callback, *, reusable):
        """Send only after the protocol handshake. Never retry a dispatched job."""
        if self.callback:
            raise RuntimeError('A replay is already running')
        self.idle.stop()
        stat = executable.stat()
        key = executable, stat.st_mtime_ns, stat.st_size, project
        reusable = reusable and key != self.unsupported
        if self.process and (not reusable or self.key != key or self.process.state() != QProcess.Running):
            self.stop()
        self.key = key
        self.command = command
        self.callback = callback
        if self.process:
            self._send()
        else:
            self._launch(reusable)

    def _launch(self, reusable):
        process = self.process = QProcess(self.parent)
        executable, _, _, project = self.key
        self.reusable = reusable
        self.starting = reusable
        self.stderr = b''
        # A warm Windows process must not keep a project directory locked.
        process.setWorkingDirectory(str(executable.parent if reusable else project))
        process.readyReadStandardOutput.connect(lambda: self._receive(process))
        process.readyReadStandardError.connect(lambda: self._read_error(process))
        process.finished.connect(lambda code, status: self._exit(process, code, status))
        process.errorOccurred.connect(
            lambda error: self._exit(process, -1, QProcess.CrashExit) if error == QProcess.FailedToStart else None)
        process.start(str(executable), ['--worker'] if reusable else self.command)

    def _send(self):
        self.stderr = b''
        data = json.dumps(self.command, ensure_ascii=True).encode() + b'\n'
        if self.process.write(data) != len(data):
            self._finish('Cannot write replay request', close=True)

    def _receive(self, process):
        if process != self.process:
            return
        if not self.reusable:
            process.readAllStandardOutput()
            return
        if not process.canReadLine():
            if process.bytesAvailable() > 256 * 1024:
                self._finish('Oversized replay status', close=True)
            return
        line = bytes(process.readLine()).strip()
        if self.starting:
            if line != b'node-preview/1':
                self._fallback()
                return
            self.starting = False
            self._send()
            return
        try:
            error = json.loads(line)
            if error is not None and not isinstance(error, dict):
                raise ValueError('Invalid replay status')
        except (ValueError, RecursionError):
            self._finish('Invalid replay status', close=True)
            return
        self._finish(line.decode('utf-8', 'replace')[-2000:] if error is not None else None,
                     close=error is not None)

    def _read_error(self, process):
        if process == self.process:
            self.stderr = (self.stderr + bytes(process.readAllStandardError()))[-8000:]

    def _exit(self, process, code, status):
        if process != self.process:
            return
        if self.starting:
            self._fallback()
            return
        self._read_error(process)
        error = None
        if self.reusable or code != 0 or status != QProcess.NormalExit:
            error = self.stderr.decode('utf-8', 'replace')[-2000:] or process.errorString()
        self._finish(error, close=True)

    def _fallback(self):
        # Older preview builds reject --worker before receiving any input.
        self.unsupported = self.key
        callback = self.callback
        self.stop()
        self.callback = callback
        self._launch(False)

    def _finish(self, error, *, close):
        callback, self.callback = self.callback, None
        if close:
            self.stop()
        else:
            self.idle.start(15000)
        if callback:
            callback(error)
