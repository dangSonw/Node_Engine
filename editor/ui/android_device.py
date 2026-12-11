"""On-demand Android emulator and ADB screen. All device I/O is asynchronous."""
import os
import re
import socket
from time import monotonic

from PySide6.QtCore import QProcess, QProcessEnvironment, QTimer, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel,
                               QPushButton, QSizePolicy, QVBoxLayout)

from editor.app_build import KIT, binary, sdk_home


class Screen(QLabel):
    gesture = Signal(list)

    def __init__(self):
        super().__init__('Capture the device screen')
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(160, 180)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.frame = QPixmap()
        self.press = None

    def display(self, frame):
        self.frame = frame
        if frame.isNull():
            self.clear()
        else:
            self.setPixmap(frame.scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.display(self.frame)

    def point(self, pos):
        if self.frame.isNull():
            return
        size = self.pixmap().size()
        x = pos.x() - (self.width() - size.width()) / 2
        y = pos.y() - (self.height() - size.height()) / 2
        if 0 <= x < size.width() and 0 <= y < size.height():
            return int(x*self.frame.width()/size.width()), int(y*self.frame.height()/size.height())

    def mousePressEvent(self, event):
        self.press = self.point(event.position()) if event.button() == Qt.LeftButton else None
        self.started = monotonic()

    def mouseReleaseEvent(self, event):
        end = self.point(event.position())
        start, self.press = self.press, None
        if start and end and event.button() == Qt.LeftButton:
            ms = min(3000, max(100, round((monotonic()-self.started)*1000)))
            args = ['tap', *end] if start == end and ms < 450 else ['swipe', *start, *end, ms]
            self.gesture.emit(list(map(str,args)))


class AndroidDevice(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.setWindowTitle('Android device')
        self.resize(430, 650)
        self.avds, self.devices = QComboBox(), QComboBox()
        self.screen = Screen()
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.live = QCheckBox('Live screen (1 FPS)')
        self.owned = {}
        self.jobs = {}
        self.env = QProcessEnvironment.systemEnvironment()
        sdk = sdk_home().resolve()
        self.env.insert('ANDROID_HOME', str(sdk))
        if sdk == (KIT/'sdk').resolve() and (KIT/'avd').is_dir() and not os.getenv('ANDROID_AVD_HOME'):
            self.env.insert('ANDROID_AVD_HOME', str(KIT/'avd'))
        form = QVBoxLayout(self)
        def row(widget, actions):
            bar = QHBoxLayout()
            if widget is not None:
                bar.addWidget(widget, 1)
            for label, slot in actions:
                button = QPushButton(label)
                button.clicked.connect(slot)
                bar.addWidget(button)
            form.addLayout(bar)
        row(self.avds, [('Start AVD', self.start_avd)])
        row(self.devices, [('Refresh', self.refresh), ('Stop AVD', self.stop_avd)])
        form.addWidget(self.screen, 1)
        row(self.live, [('Capture', self.capture), ('Back', lambda:self.input(['keyevent','4']))])
        row(None, [('Build and run app', self.build)])
        form.addWidget(self.status)
        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self.capture)
        self.live.toggled.connect(lambda on:self.timer.start() if on and self.isVisible() else self.timer.stop())
        self.screen.gesture.connect(self.input)
        self.devices.currentTextChanged.connect(lambda _:self.screen.display(QPixmap()))

    def run(self, key, folder, tool, args, complete):
        if key in self.jobs:
            return
        try:
            program = binary(sdk_home()/folder, tool)
        except ValueError as error:
            self.status.setText(str(error))
            return
        proc = QProcess(self)
        proc.setProcessEnvironment(self.env)
        self.jobs[key] = proc
        def done(*_):
            if self.jobs.get(key) is not proc:
                return
            del self.jobs[key]
            if proc.error() == QProcess.FailedToStart or proc.exitCode() or proc.exitStatus() != QProcess.NormalExit:
                self.status.setText(bytes(proc.readAllStandardError()).decode('utf8','replace')[-500:] or proc.errorString())
            elif self.isVisible():
                complete(bytes(proc.readAllStandardOutput()))
            proc.deleteLater()
        proc.finished.connect(done)
        proc.errorOccurred.connect(lambda err:done() if err == QProcess.FailedToStart else None)
        QTimer.singleShot(15000, proc, lambda:proc.kill() if proc.state()!=QProcess.NotRunning else None)
        proc.start(program,args)

    def refresh(self):
        def fill(combo, choices):
            previous = combo.currentText()
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(choices)
            if previous in choices:
                combo.setCurrentText(previous)
            combo.blockSignals(False)
            if combo is self.devices and combo.currentText() != previous:
                self.screen.display(QPixmap())
        self.run('avds','emulator','emulator',['-list-avds'],
                 lambda data:fill(self.avds,data.decode('utf8','replace').splitlines()))
        self.run('devices','platform-tools','adb',['devices'],
                 lambda data:fill(self.devices,re.findall(r'^([^\s]+)\s+device\s*$',data.decode(),re.M)))

    def start_avd(self):
        name = self.avds.currentText()
        if not name:
            self.status.setText('Choose a configured AVD')
            return
        # Ask the emulator for a known serial so Stop can target an emulator started here.
        for port in range(5554,5682,2):
            if f'emulator-{port}' in self.owned:
                continue
            try:
                with socket.socket() as a, socket.socket() as b:
                    a.bind(('127.0.0.1',port))
                    b.bind(('127.0.0.1',port+1))
            except OSError:
                continue
            break
        else:
            self.status.setText('No available emulator ports')
            return
        try:
            program = binary(sdk_home()/'emulator','emulator')
        except ValueError as error:
            self.status.setText(str(error))
            return
        proc = QProcess(self)
        proc.setProcessEnvironment(self.env)
        serial = f'emulator-{port}'
        self.owned[serial] = proc
        def ended(*_):
            self.owned.pop(serial, None)
            proc.deleteLater()
            if self.isVisible():
                self.status.setText(f"{serial} exited ({proc.exitCode()})")
                self.refresh()
        proc.finished.connect(ended)
        proc.errorOccurred.connect(lambda err:ended() if err==QProcess.FailedToStart else None)
        proc.setStandardOutputFile(QProcess.nullDevice())
        proc.setStandardErrorFile(QProcess.nullDevice())
        proc.start(program,['-avd',name,'-port',str(port),'-read-only','-no-window','-no-audio','-no-snapshot'])
        self.status.setText(f'Starting {name} ({serial}). Refresh after Android boots.')

    def adb(self, key, args, complete):
        serial = self.devices.currentText()
        if serial:
            self.run(key,'platform-tools','adb',['-s',serial,*args],
                     lambda data:complete(data) if serial==self.devices.currentText() else None)
        else:
            self.status.setText('Refresh and select an online device')

    def stop_avd(self):
        if self.devices.currentText() in self.owned:
            self.adb('stop',['emu','kill'],lambda _:self.refresh())
        else:
            self.status.setText('Select an emulator started in this panel')

    def capture(self):
        if not self.isVisible():
            return
        def show_frame(data):
            image = QPixmap()
            if image.loadFromData(data,'PNG'):
                self.screen.display(image)
                self.status.setText(f'{self.devices.currentText()} · {image.width()} × {image.height()}')
            else:
                self.status.setText('Invalid Android screenshot')
        self.adb('capture',['exec-out','screencap','-p'],show_frame)

    def input(self, args):
        self.adb('input',['shell','input',*args],lambda _:QTimer.singleShot(250,self,self.capture))

    def build(self):
        serial = self.devices.currentText()
        if serial:
            self.window.build_app(device=serial)

    def shutdown(self):
        self.close()
        # Stop only child processes created by this editor. External devices stay under their owners.
        for proc in tuple(self.owned.values()):
            proc.terminate()
            if not proc.waitForFinished(1500):
                proc.kill()
                proc.waitForFinished(1500)
        for proc in tuple(self.jobs.values()):
            proc.waitForFinished(1000)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def hideEvent(self, event):
        self.live.setChecked(False)
        for proc in tuple(self.jobs.values()):
            proc.kill()
        super().hideEvent(event)
