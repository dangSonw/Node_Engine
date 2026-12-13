"""Author scene animation events and playback states against project clips."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Event

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout,
    QHeaderView, QLabel, QPushButton, QSlider, QStyle, QStyleOptionSlider,
    QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from editor.core.animation_clips import Clip, project_clips
from editor.core.asset_report import scene_references
from editor.core.scene import entity_text, finite_number, validate_scene
from .animation_keys import AnimationKeysDialog


class ClipTimeline(QSlider):
    def __init__(self):
        super().__init__(Qt.Horizontal)
        self.setAccessibleName('Notify playhead')
        self.setRange(0, 10000)
        self.setMinimumHeight(34)
        self.markers = []

    def paintEvent(self, event):
        super().paintEvent(event)
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        width = self.style().pixelMetric(QStyle.PM_SliderLength, option, self)
        painter = QPainter(self)
        painter.setPen(self.palette().highlight().color())
        for position in self.markers:
            x = width // 2 + QStyle.sliderPositionFromValue(
                0, self.maximum(), position, self.width() - width, option.upsideDown)
            painter.drawLine(x, 1, x, 7)
        painter.end()


class AnimationNotifiesDialog(QDialog):
    MAX_NOTIFIES = 4096

    def __init__(self, window):
        super().__init__(window)
        self.scene = window.scene
        self.setWindowTitle('Animation Notifies')
        self.resize(780, 480)
        layout = QVBoxLayout(self)
        self.clips = QComboBox()
        self.clips.setAccessibleName('Project animation clip')
        self.clips.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.clips.setEnabled(False)
        sources = QHBoxLayout()
        sources.addWidget(self.clips, 1)
        self.keyframes = QPushButton('Edit Keyframes…')
        self.keyframes.setEnabled(False)
        self.keyframes.clicked.connect(self._edit_keyframes)
        sources.addWidget(self.keyframes)
        layout.addLayout(sources)
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        events_page = QWidget()
        self.tabs.addTab(events_page, 'Notifies')
        events_layout = QVBoxLayout(events_page)
        transport = QHBoxLayout()
        self.timeline = ClipTimeline()
        self.timeline.setToolTip('Drag to an event time, then add a notify or move the selected row.')
        self.clock = QLabel()
        self.move_notify = QPushButton('Set Selected Clip and Time')
        self.move_notify.clicked.connect(self._move_notify)
        transport.addWidget(self.timeline, 1)
        transport.addWidget(self.clock)
        transport.addWidget(self.move_notify)
        events_layout.addLayout(transport)

        self.table = QTableWidget(0, 3)
        self.table.setAccessibleName('Animation notifies')
        self.table.setHorizontalHeaderLabels(['Clip', 'Time (seconds)', 'Notify name'])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(1, 140)
        events_layout.addWidget(self.table)
        animation = self.scene.get('features', {}).get('3d', {}).get('animation') or {}
        self.original_states = animation.get('states', {})
        for notify in animation.get('notifies', []):
            self._append_row(notify['clip'], str(notify['time']), notify['name'])
            self.table.item(self.table.rowCount() - 1, 0).setData(Qt.UserRole, (notify['clip'], notify['time']))

        controls = QHBoxLayout()
        self.add = QPushButton('Add Notify')
        self.remove = QPushButton('Remove Selected')
        self.add.clicked.connect(self._add_notify)
        self.remove.clicked.connect(lambda: self._remove_selected(self.table))
        self.table.itemSelectionChanged.connect(self._update_buttons)
        controls.addWidget(self.add)
        controls.addWidget(self.remove)
        controls.addStretch()
        events_layout.addLayout(controls)

        states_page = QWidget()
        self.tabs.addTab(states_page, 'Playback states')
        states_layout = QVBoxLayout(states_page)
        self.states = QTableWidget(0, 4)
        self.states.setAccessibleName('Animation playback states')
        self.states.setHorizontalHeaderLabels(['State', 'Clip', 'Loop', 'Speed (−100 to 100)'])
        self.states.setSelectionBehavior(QAbstractItemView.SelectRows)
        for column in (0, 1):
            self.states.horizontalHeader().setSectionResizeMode(column, QHeaderView.Stretch)
        self.states.setColumnWidth(3, 160)
        for name, definition in self.original_states.items():
            self._append_state(name, definition)
        states_layout.addWidget(self.states)
        state_controls = QHBoxLayout()
        self.add_state = QPushButton('Add State')
        self.add_state.clicked.connect(self._add_state)
        self.assign_state = QPushButton('Set Selected Clip')
        self.assign_state.clicked.connect(self._assign_state)
        self.remove_state = QPushButton('Remove Selected')
        self.remove_state.clicked.connect(lambda: self._remove_selected(self.states))
        self.states.itemSelectionChanged.connect(self._update_buttons)
        state_controls.addWidget(self.add_state)
        state_controls.addWidget(self.assign_state)
        state_controls.addWidget(self.remove_state)
        state_controls.addStretch()
        states_layout.addLayout(state_controls)
        self.unresolved = QCheckBox('Allow unresolved clip names for models imported later')
        layout.addWidget(self.unresolved)
        self.error = QLabel()
        self.error.setTextFormat(Qt.PlainText)
        self.error.setWordWrap(True)
        self.table.itemChanged.connect(self.error.clear)
        self.states.itemChanged.connect(self.error.clear)
        self.table.itemChanged.connect(self._refresh_timeline)
        self.table.currentCellChanged.connect(self._follow_row)
        self.timeline.valueChanged.connect(self._update_clock)
        self.clips.currentIndexChanged.connect(self._refresh_timeline)
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.ok = buttons.button(QDialogButtonBox.Ok)
        self.timer = QTimer(self)
        self.clip_rows = {}
        self.durations = {}
        self._load_clips(window)
        self._refresh_timeline()

    def _load_clips(self, window):
        project = getattr(window, 'project_path', None)
        models = {path for path in getattr(window, 'project', {}).get('assets', []) if isinstance(path, str)}
        models.update(path for path, _ in scene_references(self.scene) if path)
        assets = getattr(window, 'assets', None)
        if assets is not None:
            models.update(assets.item(i).data(Qt.UserRole) for i in range(assets.count()))
        models = sorted(path for path in models if path and path.lower().endswith(('.glb', '.gltf')))
        if not project or not models:
            self.status.setText('No project clips found. Enter names manually to reference future imports.')
            self.unresolved.setChecked(not project or bool(self.table.rowCount() or self.original_states))
            self._warn_legacy()
            return
        self.models = models
        self.status.setText('Reading animation clips…')
        self.ok.setEnabled(False)
        cancelled = Event()
        worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='animation-clips')
        self.future = worker.submit(project_clips, project.parent, models, cancelled)
        worker.shutdown(wait=False)
        self.timer.timeout.connect(self._receive_clips)
        self.timer.start(30)
        self.finished.connect(self.timer.stop)
        self.finished.connect(cancelled.set)

    def _receive_clips(self):
        if not self.future.done():
            return
        self.timer.stop()
        self.ok.setEnabled(True)
        self.keyframes.setEnabled(True)
        try:
            clips, failures = self.future.result()
        except Exception as error:
            self.status.setText(f'Clip scan failed — {error}')
            return
        self._append_clips(clips)
        self.status.setText(f'{len(clips)} project clips. Events match by clip name across models.'
                            if clips else 'No animation clips found.')
        if failures:
            self.status.setText(f'{self.status.text()} {len(failures)} model(s) unavailable. {failures[0]}')
            self.status.setToolTip('\n'.join(failures))
        self._warn_legacy()
        self._follow_row(self.table.currentRow())
        self._refresh_timeline()

    def _append_clips(self, clips):
        with QSignalBlocker(self.clips):
            for clip in clips:
                self.clip_rows.setdefault(clip.name, []).append(self.clips.count())
                self.durations[clip.name] = max(clip.duration, self.durations.get(clip.name, 0))
                self.clips.addItem(f'{clip.name}   ·   {clip.duration:g} s   ·   {clip.model}', clip)
        self.clips.setEnabled(bool(self.clips.count()))

    def _edit_keyframes(self):
        window = self.parentWidget()
        editor = AnimationKeysDialog(self, window.project_path.parent, self.models, self.clips.currentData())
        try:
            if editor.exec() != QDialog.Accepted:
                return
            relative = editor.relative
            self.models.append(relative)
            window.project.setdefault('assets', []).append(relative)
            window.refresh_assets()
            window.document_changed()
            first = self.clips.count()
            self._append_clips(Clip(clip.name, clip.duration, relative) for clip in editor.saved_clips)
            selected = editor.index if editor.index is not None else len(editor.saved_clips) - 1
            self.clips.setCurrentIndex(first + selected)
            self._refresh_timeline()
            self.error.clear()
            self.status.setText(f'Saved {relative}. Double-click the copy in Assets to create an entity.')
        finally:
            editor.deleteLater()

    def _warn_legacy(self):
        warnings = []
        for row in range(self.table.rowCount()):
            original = self.table.item(row, 0).data(Qt.UserRole)
            if original and original[1] > self.durations.get(original[0], -1):
                warnings.append(f'notify {row + 1} ({original[0]})')
        for name, state in self.original_states.items():
            clip = state if isinstance(state, str) else state['clip']
            if clip not in self.durations:
                warnings.append(f'state {name} ({clip})')
        if warnings:
            self.status.setText(f'{self.status.text()} Check {len(warnings)} saved reference(s), '
                                f'starting with {warnings[0]}.')
            self.status.setToolTip('\n'.join([self.status.toolTip(), *warnings]).strip())

    def _follow_row(self, row):
        if row < 0 or not self.table.item(row, 0):
            return
        indices = self.clip_rows.get(self.table.item(row, 0).text(), [])
        if not indices:
            return
        if self.clips.currentIndex() not in indices:
            self.clips.setCurrentIndex(indices[0])
        duration = self.clips.currentData().duration
        try:
            seconds = float(self.table.item(row, 1).text())
        except ValueError:
            return
        if duration > 0 and 0 <= seconds <= duration:
            self.timeline.setValue(round(seconds / duration * self.timeline.maximum()))

    def _refresh_timeline(self):
        clip = self.clips.currentData()
        self.timeline.setEnabled(bool(clip and clip.duration))
        self.timeline.markers.clear()
        if clip and clip.duration:
            for row in range(self.table.rowCount()):
                if self.table.item(row, 0).text() != clip.name:
                    continue
                try:
                    time = float(self.table.item(row, 1).text())
                except ValueError:
                    continue
                if 0 <= time <= clip.duration:
                    self.timeline.markers.append(round(time / clip.duration * self.timeline.maximum()))
        self.timeline.update()
        self._update_clock()
        self._update_buttons()

    def _cursor_time(self):
        return self.timeline.value() / self.timeline.maximum() * self.clips.currentData().duration

    def _update_clock(self):
        clip = self.clips.currentData()
        self.clock.setText(f'{self._cursor_time():.3f} / {clip.duration:g} s' if clip else '')

    def _move_notify(self):
        row = self.table.selectionModel().selectedRows()[0].row()
        with QSignalBlocker(self.table):
            self.table.item(row, 0).setText(self.clips.currentData().name)
            self.table.item(row, 1).setText(str(self._cursor_time()))
        self.error.clear()
        self._refresh_timeline()

    def _update_buttons(self):
        self.add.setEnabled(self.table.rowCount() < self.MAX_NOTIFIES)
        self.remove.setEnabled(self.table.selectionModel().hasSelection())
        self.remove_state.setEnabled(self.states.selectionModel().hasSelection())
        self.move_notify.setEnabled(self.clips.isEnabled() and len(self.table.selectionModel().selectedRows()) == 1)
        self.assign_state.setEnabled(self.clips.isEnabled() and len(self.states.selectionModel().selectedRows()) == 1)

    def _append_row(self, clip, time, name):
        row = self.table.rowCount()
        self.table.insertRow(row)
        for column, value in enumerate((clip, time, name)):
            self.table.setItem(row, column, QTableWidgetItem(value))

    def _add_notify(self):
        clip = self.clips.currentData()
        with QSignalBlocker(self.table):
            self._append_row(clip.name if clip else '', str(self._cursor_time()) if clip else '', '')
        self.table.setCurrentCell(self.table.rowCount() - 1, 2 if clip else 0)
        self.table.setFocus()
        self._refresh_timeline()

    def _remove_selected(self, table):
        rows = table.selectionModel().selectedRows()
        with QSignalBlocker(table):
            for row in sorted((index.row() for index in rows), reverse=True):
                table.removeRow(row)
        self.error.clear()
        self._refresh_timeline()

    def _append_state(self, name, definition):
        row = self.states.rowCount()
        self.states.insertRow(row)
        if isinstance(definition, str):
            definition = {'clip': definition}
        loop = QTableWidgetItem()
        loop.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsSelectable | Qt.ItemIsEnabled)
        loop.setCheckState(Qt.Checked if definition.get('loop', True) else Qt.Unchecked)
        self.states.setItem(row, 0, QTableWidgetItem(name))
        self.states.setItem(row, 1, QTableWidgetItem(definition['clip']))
        self.states.setItem(row, 2, loop)
        self.states.setItem(row, 3, QTableWidgetItem(str(definition.get('speed', 1.0))))

    def _add_state(self):
        clip = self.clips.currentData()
        self._append_state('', clip.name if clip else '')
        self.states.setCurrentCell(self.states.rowCount() - 1, 0)
        self.states.setFocus()

    def _assign_state(self):
        row = self.states.selectionModel().selectedRows()[0].row()
        self.states.item(row, 1).setText(self.clips.currentData().name)

    def _check_clip(self, clip, seconds=None):
        duration = self.durations.get(clip)
        if duration is None:
            if not self.unresolved.isChecked():
                raise ValueError(f'Unknown clip “{clip}”. Select a project clip or allow unresolved names.')
            return
        if seconds is not None and seconds > duration:
            raise ValueError(f'Notify time exceeds the duration of “{clip}” ({duration:g} s).')

    def _read_states(self):
        states = {}
        for row in range(self.states.rowCount()):
            name = self.states.item(row, 0).text()
            clip = self.states.item(row, 1).text()
            loop = self.states.item(row, 2).checkState() == Qt.Checked
            try:
                speed = float(self.states.item(row, 3).text())
            except ValueError:
                speed = None
            if not entity_text(name, 128) or name in states:
                self.states.setCurrentCell(row, 0)
                raise ValueError(f'State {row + 1} requires a unique name of up to 128 UTF-8 bytes.')
            original = self.original_states.get(name)
            old = {'clip': original} if isinstance(original, str) else original or {}
            if clip == old.get('clip') and loop == old.get('loop', True) and speed == old.get('speed', 1.):
                states[name] = original
                continue
            if not finite_number(speed) or abs(speed) > 100:
                self.states.setCurrentCell(row, 3)
                raise ValueError(f'State {row + 1} requires a speed between −100 and 100.')
            if clip != old.get('clip'):
                if not entity_text(clip, 512):
                    self.states.setCurrentCell(row, 1)
                    raise ValueError(f'State {row + 1} requires a clip name.')
                try:
                    self._check_clip(clip)
                except ValueError:
                    self.states.setCurrentCell(row, 1)
                    raise
            states[name] = dict(clip=clip, loop=loop, speed=speed)
        return states

    def _read_row(self, row):
        clip, seconds, name = (self.table.item(row, column).text() for column in range(3))
        for column, label, value in ((0, 'Clip', clip), (2, 'Notify name', name)):
            if not entity_text(value, 512):
                self.table.setCurrentCell(row, column)
                raise ValueError(f'{label} requires nonblank text without control characters '
                                 '(up to 512 UTF-8 bytes).')
        try:
            time = int(seconds) if seconds.isdecimal() else float(seconds)
        except ValueError:
            time = None
        if not finite_number(time) or time < 0:
            self.table.setCurrentCell(row, 1)
            raise ValueError('Enter a finite time of zero or more seconds, such as 0.25.')
        if (clip, time) != self.table.item(row, 0).data(Qt.UserRole):
            try:
                self._check_clip(clip, time)
            except ValueError:
                self.table.setCurrentCell(row, 1 if clip in self.clip_rows else 0)
                raise
        return {'clip': clip, 'time': time, 'name': name}

    def accept(self):
        if self.timer.isActive():
            self._receive_clips()
            if self.timer.isActive():
                return
        notifies = []
        for row in range(self.table.rowCount()):
            try:
                notifies.append(self._read_row(row))
            except ValueError as error:
                self.tabs.setCurrentIndex(0)
                self.error.setText(f'Row {row + 1} — {error}')
                self.table.setFocus()
                return
        try:
            states = self._read_states()
        except ValueError as error:
            self.tabs.setCurrentIndex(1)
            self.error.setText(str(error))
            self.states.setFocus()
            return
        scene = deepcopy(self.scene)
        animation = scene.get('features', {}).get('3d', {}).get('animation')
        if notifies or states or animation:
            three_d = scene.setdefault('features', {}).setdefault('3d', {})
            animation = three_d.setdefault('animation', {})
            if notifies or 'notifies' in animation:
                animation['notifies'] = notifies
            if states:
                animation['states'] = deepcopy(states)
            else:
                animation.pop('states', None)
        try:
            self._result = validate_scene(scene)
        except ValueError as error:
            self.error.setText(str(error))
            return
        super().accept()

    def result_scene(self):
        return self._result
