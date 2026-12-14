"""Author scene-entry camera cuts, clip playback, voices and graph events."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Event

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout,
    QHeaderView, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from editor.core.animation_clips import project_clips
from editor.core.cutscene import MAX_CUES, check_targets, preview_ir, validate_cues
from editor.core.scene import finite_number
from .animation_notifies import ClipTimeline
from .cutscene_preview import CutscenePreview


ACTIONS = {
    'camera': 'Camera cut', 'animation': 'Play animation', 'sound': 'Play sound',
    'stop_sound': 'Stop sound', 'event': 'Broadcast event', 'marker': 'Log marker',
    'checkpoint': 'Save checkpoint',
}
TARGETS = {'camera': 'camera', 'animation': 'entity', 'sound': 'sound', 'event': 'event'}
DETAILS = {
    'sound': ('voice', 'cutscene'), 'stop_sound': ('voice', 'cutscene'),
    'marker': ('name', 'Marker'), 'checkpoint': ('slot', 'chapter'),
}


class CutsceneDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.setWindowTitle('Cutscene Timeline')
        self.resize(850, 460)
        self.seconds = 0.
        self.scene = window.scene
        self.events = window.adapter.event_definitions
        self.clips = {}
        self.meshes = {e['id']: e['mesh'] for e in self.scene['entities']
                       if (e.get('mesh') or '').lower().endswith(('.glb', '.gltf'))}
        self.targets = {
            'camera': [e for e in self.scene['entities'] if e.get('camera') is not None],
            'animation': [e for e in self.scene['entities'] if e['id'] in self.meshes],
            'sound': self.scene.get('audio_assets', []),
            'event': self.events,
        }
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel('Cues run from scene load in game seconds. Equal times run from top to bottom.'))
        surface = QWidget()
        surface.setMinimumHeight(215)
        surface.setLayout(QVBoxLayout())
        surface.layout().setContentsMargins(0, 0, 0, 0)
        surface.hide()
        layout.addWidget(surface, 2)
        self.preview = CutscenePreview(window, surface)
        self.preview.position.connect(self._position)
        self.finished.connect(self.preview.close)
        self.seek_timer = QTimer(self)
        self.seek_timer.setSingleShot(True)
        self.seek_timer.timeout.connect(self._preview_frame)
        self.finished.connect(self.seek_timer.stop)
        self.timer = QTimer(self)
        transport = QHBoxLayout()
        self.frame = QPushButton('Preview Frame')
        self.frame.clicked.connect(self._preview_frame)
        self.play = QPushButton('Play')
        self.play.clicked.connect(self._toggle_play)
        self.play_selected = QPushButton('Play from Cue')
        self.play_selected.clicked.connect(lambda: self._render(True, from_cue=True))
        self.preview.playing.connect(lambda active: self.play.setText('Pause' if active else 'Play'))
        for button in (self.frame, self.play, self.play_selected):
            transport.addWidget(button)
        self.timeline = ClipTimeline()
        self.timeline.setAccessibleName('Cutscene playhead')
        self.clock = QLabel()
        self.timeline.valueChanged.connect(self._clock)
        self.timeline.valueChanged.connect(self._schedule_preview)
        self.move = QPushButton('Set Selected Time')
        self.move.clicked.connect(self._set_time)
        transport.addWidget(self.timeline, 1)
        transport.addWidget(self.clock)
        transport.addWidget(self.move)
        layout.addLayout(transport)
        self.table = QTableWidget(0, 5)
        self.table.setAccessibleName('Cutscene cues')
        self.table.setHorizontalHeaderLabels(['Time (s)', 'Action', 'Target', 'Clip / Voice / Marker / Slot', 'Loop'])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setColumnWidth(0, 95)
        self.table.setColumnWidth(1, 150)
        self.table.setColumnWidth(4, 60)
        for column in (2, 3):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.Stretch)
        layout.addWidget(self.table, 3)
        controls = QHBoxLayout()
        self.action = QComboBox()
        self.action.setAccessibleName('New cue action')
        for kind, name in ACTIONS.items():
            self.action.addItem(name, kind)
        self.add = QPushButton('Add Cue')
        self.remove = QPushButton('Remove')
        self.up = QPushButton('Move Up')
        self.down = QPushButton('Move Down')
        self.add.clicked.connect(self._add)
        self.remove.clicked.connect(self._remove)
        self.up.clicked.connect(lambda: self._reorder(-1))
        self.down.clicked.connect(lambda: self._reorder(1))
        for widget in (self.action, self.add, self.remove, self.up, self.down):
            controls.addWidget(widget)
        controls.addStretch()
        layout.addLayout(controls)
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        self.preview.status.connect(self.status.setText)
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.ok = buttons.button(QDialogButtonBox.Ok)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        for cue in self.scene.get('features', {}).get('3d', {}).get('cutscene', []):
            self._insert(self.table.rowCount(), cue)
        self.table.itemChanged.connect(self._refresh)
        self.table.currentCellChanged.connect(self._buttons)
        if self.meshes:
            self._scan(window.project_path.parent)
        self._refresh()

    def _scan(self, root):
        self.status.setText('Reading scene animation clips…')
        self.ok.setEnabled(False)
        cancel = Event()
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='cutscene-clips')
        self.future = pool.submit(project_clips, root, sorted(set(self.meshes.values())), cancel)
        pool.shutdown(wait=False)
        self.timer.timeout.connect(self._receive)
        self.timer.start(30)
        self.finished.connect(self.timer.stop)
        self.finished.connect(cancel.set)

    def _receive(self):
        if not self.future.done():
            return
        self.timer.stop()
        self._buttons()
        self.ok.setEnabled(True)
        try:
            clips, errors = self.future.result()
        except Exception as error:
            self.status.setText(str(error))
            return
        self.status.setText(errors[0] if errors else '')
        for clip in clips:
            self.clips.setdefault(clip.model, {})[clip.name] = clip.duration
        for row in range(self.table.rowCount()):
            if self.table.item(row, 1).data(Qt.UserRole) == 'animation':
                picker = self.table.cellWidget(row, 3)
                self._fill_clips(self.table.cellWidget(row, 2), picker, picker.currentData())
        self._refresh()

    @staticmethod
    def _select(combo, value):
        if value is None:
            return
        index = combo.findData(value)
        if index < 0:
            combo.addItem(f'Missing: {value}', value)
            index = combo.count() - 1
        combo.setCurrentIndex(index)

    def _fill_clips(self, target, picker, selected=None):
        picker.clear()
        for name in self.clips.get(self.meshes.get(target.currentData()), ()):
            picker.addItem(name, name)
        self._select(picker, selected)

    def _insert(self, row, cue):
        kind = cue['kind']
        self.table.insertRow(row)
        action = QTableWidgetItem(ACTIONS[kind])
        action.setData(Qt.UserRole, kind)
        action.setFlags(action.flags() & ~Qt.ItemIsEditable)
        self.table.setItem(row, 1, action)
        if kind in TARGETS:
            target = QComboBox()
            target.setAccessibleName(ACTIONS[kind] + ' target')
            for item in self.targets[kind]:
                name = item.get('name', item['id'])
                target.addItem(f'{name} ({item["id"]})', item['id'])
            self._select(target, cue.get(TARGETS[kind]))
            self.table.setCellWidget(row, 2, target)
            if kind in ('animation', 'camera'):
                target.currentIndexChanged.connect(self._schedule_preview)
        if kind == 'animation':
            picker = QComboBox()
            picker.setAccessibleName('Animation clip')
            self._fill_clips(target, picker, cue.get('clip'))
            target.currentIndexChanged.connect(lambda: self._fill_clips(target, picker))
            self.table.setCellWidget(row, 3, picker)
            picker.currentIndexChanged.connect(self._refresh)
        elif kind in DETAILS:
            key, default = DETAILS[kind]
            detail = QTableWidgetItem(cue.get(key, default))
            if kind == 'checkpoint':
                detail.setToolTip('Save Game slot. Open Save Storage in the graph before the cue runs.')
            self.table.setItem(row, 3, detail)
        if kind in ('animation', 'sound'):
            loop = QCheckBox()
            loop.setAccessibleName('Loop ' + ACTIONS[kind])
            loop.setChecked(cue.get('loop', False))
            self.table.setCellWidget(row, 4, loop)
            loop.toggled.connect(self._schedule_preview)
        for column in (2, 3, 4):
            if self.table.cellWidget(row, column) is None and self.table.item(row, column) is None:
                blank = QTableWidgetItem()
                blank.setFlags(blank.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(row, column, blank)
        self.table.setItem(row, 0, QTableWidgetItem(str(cue['time'])))

    def _read(self, row):
        kind = self.table.item(row, 1).data(Qt.UserRole)
        cue = dict(kind=kind, time=self.table.item(row, 0).text())
        if kind in TARGETS:
            cue[TARGETS[kind]] = self.table.cellWidget(row, 2).currentData()
        if kind == 'animation':
            cue['clip'] = self.table.cellWidget(row, 3).currentData()
        elif kind in DETAILS:
            key, _ = DETAILS[kind]
            cue[key] = self.table.item(row, 3).text()
        if kind in ('animation', 'sound'):
            cue['loop'] = self.table.cellWidget(row, 4).isChecked()
        return cue

    def _buttons(self):
        row = self.table.currentRow()
        count = self.table.rowCount()
        self.add.setEnabled(count < MAX_CUES)
        self.move.setEnabled(row >= 0)
        self.remove.setEnabled(row >= 0)
        self.up.setEnabled(row > 0)
        self.down.setEnabled(0 <= row < count - 1)
        ready = not self.timer.isActive()
        self.frame.setEnabled(ready)
        self.play.setEnabled(ready)
        self.play_selected.setEnabled(ready and row >= 0)

    def _refresh(self):
        times = []
        duration = 10.
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is None:
                continue
            try:
                time = float(item.text())
            except ValueError:
                continue
            if finite_number(time) and time >= 0:
                times.append(time)
                tail = 1.
                if self.table.item(row, 1).data(Qt.UserRole) == 'animation':
                    mesh = self.meshes.get(self.table.cellWidget(row, 2).currentData())
                    name = self.table.cellWidget(row, 3).currentData()
                    tail = max(tail, self.clips.get(mesh, {}).get(name, 0.))
                duration = max(duration, time + tail)
        self.duration = duration
        self.timeline.markers = [round(t / self.duration * self.timeline.maximum()) for t in times]
        self.timeline.update()
        self._position(min(self.seconds, duration))
        self._buttons()
        self._schedule_preview()

    def _position(self, seconds):
        with QSignalBlocker(self.timeline):
            self.timeline.setValue(round(seconds / self.duration * self.timeline.maximum()))
        self.seconds = seconds
        self.clock.setText(f'{seconds:g} / {self.duration:g} s')

    def _clock(self):
        self._position(round(self.timeline.value() / self.timeline.maximum() * self.duration, 6))

    def _schedule_preview(self):
        if self.preview.client.active:
            self.preview.pause()
            self.seek_timer.start(160)

    def _toggle_play(self):
        if self.preview.play_requested:
            self.preview.pause()
        else:
            self._render(True)

    def _preview_frame(self):
        self._render(False)

    def _render(self, play, from_cue=False):
        self.seek_timer.stop()
        self.preview.pause()
        try:
            cues = self._cues()
            seconds = self.seconds
            if from_cue:
                seconds = cues[self.table.currentRow()]['time']
            elif play and seconds >= self.duration:
                seconds = 0.
            ir = preview_ir(self.scene, self.parent().adapter.document(), cues, seconds, self.clips)
            self._position(seconds)
            self.preview.render(ir, seconds, self.duration, play)
        except (ValueError, OSError, RuntimeError) as error:
            self.preview.pause()
            self.status.setText(str(error))

    def _set_time(self):
        self.table.item(self.table.currentRow(), 0).setText(str(self.seconds))

    def _add(self):
        row = self.table.rowCount()
        self._insert(row, dict(kind=self.action.currentData(), time=self.seconds))
        self.table.setCurrentCell(row, 0)

    def _remove(self):
        self.table.removeRow(self.table.currentRow())
        self._refresh()

    def _reorder(self, offset):
        row = self.table.currentRow()
        cue = self._read(row)
        self.table.removeRow(row)
        self._insert(row + offset, cue)
        self.table.setCurrentCell(row + offset, 0)

    def _cues(self):
        cues = [self._read(row) for row in range(self.table.rowCount())]
        for row, cue in enumerate(cues, 1):
            try:
                cue['time'] = float(cue['time'])
            except ValueError:
                raise ValueError(f'Cutscene row {row}: enter time in seconds') from None
        return cues

    def accept(self):
        if self.timer.isActive():
            return
        try:
            cues = self._cues()
            validate_cues(cues)
            check_targets(cues, self.scene, self.events, self.clips)
        except ValueError as error:
            self.status.setText(str(error))
            return
        self.cues = sorted(cues, key=lambda cue: cue['time'])
        super().accept()

    def result_scene(self):
        scene = deepcopy(self.scene)
        if self.cues:
            scene.setdefault('features', {}).setdefault('3d', {})['cutscene'] = self.cues
        else:
            scene.get('features', {}).get('3d', {}).pop('cutscene', None)
        return scene
