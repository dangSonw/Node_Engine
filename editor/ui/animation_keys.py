"""Local transform keyframes for an independent copy of a project model."""
import math
import struct

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from editor.core.animation_clips import clip_names
from editor.core.animation_keys import (
    DEFAULTS, INTERPOLATIONS, MAX_EDIT_KEYS, Track, editable_nodes, key_width, read_tracks, save_animated_copy,
    source_fingerprint,
)
from editor.core.assets import model_document
from editor.core.projects import project_child
from editor.core.scene import asset_path


MODEL_ERRORS = (OSError, ValueError, IndexError, KeyError, AttributeError, TypeError,
                OverflowError, RecursionError, struct.error)


class AnimationKeysDialog(QDialog):
    def __init__(self, parent, root, models, selected):
        super().__init__(parent)
        self.root = root
        self.setWindowTitle('Edit Transform Keyframes')
        self.resize(min(980, self.screen().availableGeometry().width() - 40), 460)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        self.model = QComboBox()
        self.model.addItems(models)
        if selected:
            self.model.setCurrentText(selected.model)
        self.clip = QComboBox()
        self.name = QLineEdit()
        self.name.setPlaceholderText('Enter a unique clip name')
        self.channel = QComboBox()
        self.mode = QComboBox()
        self.mode.addItems(INTERPOLATIONS)
        for label, field in [('Model', self.model), ('Clip', self.clip), ('Clip name', self.name),
                             ('Node · local transform', self.channel), ('Interpolation', self.mode)]:
            form.addRow(label, field)
        self.table = QTableWidget()
        self.table.setAccessibleName('Transform keyframes')
        self.table.horizontalHeader().setMinimumSectionSize(68)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        layout.addWidget(self.table)
        controls = QHBoxLayout()
        self.add = QPushButton('Add Key')
        self.remove = QPushButton('Remove Selected')
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        controls.addWidget(self.add)
        controls.addWidget(self.remove)
        controls.addStretch()
        layout.addLayout(controls)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setTextFormat(Qt.PlainText)
        layout.addWidget(self.error)
        layout.addWidget(QLabel('Saving creates a separate model in Assets immediately.'))
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.save = buttons.button(QDialogButtonBox.Save)
        self.save.setText('Save Copy to Assets')
        layout.addWidget(buttons)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.model.currentIndexChanged.connect(self._load_model)
        self.clip.currentIndexChanged.connect(self._load_clip)
        self.channel.currentIndexChanged.connect(self._switch_channel)
        self.table.itemChanged.connect(self._edited)
        self.table.itemSelectionChanged.connect(self._buttons)
        self.mode.currentIndexChanged.connect(self._change_mode)
        self.name.textEdited.connect(self._edited)
        self.add.clicked.connect(self._add_key)
        self.remove.clicked.connect(self._remove_keys)
        self._load_model()
        if selected and self.doc:
            for index in range(1, self.clip.count()):
                if self.clip.itemText(index) == selected.name:
                    self.clip.setCurrentIndex(index)
                    break

    def _load_model(self):
        with QSignalBlocker(self.clip):
            self.clip.clear()
            self.clip.addItem('New clip')
            self.doc = None
            try:
                self.source = project_child(self.root, asset_path(self.model.currentText()))
                self.source_stamp = source_fingerprint(self.source)
                doc = model_document(self.source)
                self.nodes = editable_nodes(doc)
                self.clip.addItems(list(clip_names(doc)))
                self.doc = doc
            except MODEL_ERRORS as error:
                self.error.setText(f'Cannot read model — {error}')
        self._load_clip()

    def _load_clip(self):
        self.current = None
        self.tracks = {}
        self.original_tracks = None
        self.index = self.clip.currentIndex() - 1 if self.clip.currentIndex() > 0 else None
        self.name.setText(self.clip.currentText() if self.index is not None else '')
        self.name.setReadOnly(self.index is not None)
        with QSignalBlocker(self.channel):
            self.channel.clear()
            if self.doc:
                self.error.clear()
                try:
                    if self.index is not None:
                        self.original_tracks = read_tracks(self.source, self.doc, self.index)
                        # _remember replaces entire tracks, so immutable key rows can be shared.
                        self.tracks = self.original_tracks.copy()
                    first = next(iter(self.tracks), None)
                    for node in self.nodes:
                        for prop in DEFAULTS:
                            self.channel.addItem(self._label(node, prop), (node, prop))
                            if (node, prop) == first:
                                self.channel.setCurrentIndex(self.channel.count() - 1)
                except MODEL_ERRORS as error:
                    self.error.setText(f'Cannot edit this clip — {error}')
        self._switch_channel()

    def _label(self, node, prop):
        count = len(self.tracks[node, prop].keys) if (node, prop) in self.tracks else 0
        name = self.nodes[node].get('name', '')
        return f'{node}  {name}  ·  {prop}' + (f'  ({count})' if count else '')

    def _buttons(self):
        self.remove.setEnabled(self.table.selectionModel().hasSelection())
        self.add.setEnabled(self.current is not None and self.table.rowCount() < MAX_EDIT_KEYS)
        self.save.setEnabled(self.current is not None)

    def _edited(self):
        # Keep the source fixed until the draft is saved or cancelled.
        self.model.setEnabled(False)
        self.clip.setEnabled(False)
        self.error.clear()

    def _change_mode(self):
        self._edited()
        self._show_columns()

    def _show_columns(self):
        prop = self.channel.currentData()[1]
        cubic = self.mode.currentText() == 'CUBICSPLINE'
        first_tangent = 1 + len(DEFAULTS[prop])
        with QSignalBlocker(self.table):
            for column in range(self.table.columnCount()):
                self.table.setColumnHidden(column, not cubic and column >= first_tangent)
            if cubic:
                for row in range(self.table.rowCount()):
                    for column in range(first_tangent, self.table.columnCount()):
                        if self.table.item(row, column) is None:
                            self.table.setItem(row, column, QTableWidgetItem('0'))
        message = 'Quaternion XYZW · normalized on save' if prop == 'rotation' else ''
        if cubic:
            message = 'In and Out are slopes per second. Use at least two keys.'
            if prop == 'rotation':
                message += ' Only the XYZW value is normalized.'
        self.hint.setText(message)

    def _remember(self):
        if self.current is None:
            return
        target = self.channel.itemData(self.current)
        width = key_width(target[1], self.mode.currentText())
        keys = [[self.table.item(row, column).text() for column in range(width)]
                for row in range(self.table.rowCount())]
        if keys:
            self.tracks[target] = Track(self.mode.currentText(), keys)
        else:
            self.tracks.pop(target, None)
        self.channel.setItemText(self.current, self._label(*target))

    def _switch_channel(self):
        self._remember()
        self.current = self.channel.currentIndex() if self.channel.count() else None
        with QSignalBlocker(self.table), QSignalBlocker(self.mode):
            self.table.setRowCount(0)
            self.hint.clear()
            self.mode.setEnabled(self.current is not None)
            if self.current is not None:
                target = self.channel.currentData()
                track = self.tracks.get(target, Track('LINEAR', []))
                self.mode.setCurrentText(track.interpolation)
                axes = 'XYZW' if target[1] == 'rotation' else 'XYZ'
                labels = ['Seconds'] + [prefix + axis for prefix in ('', 'In ', 'Out ') for axis in axes]
                self.table.setColumnCount(len(labels))
                self.table.setHorizontalHeaderLabels(labels)
                self._show_columns()
                for key in track.keys:
                    self._append(key)
        self._buttons()

    def _append(self, key):
        row = self.table.rowCount()
        self.table.insertRow(row)
        for column, value in enumerate(key):
            self.table.setItem(row, column, QTableWidgetItem(str(value)))
        if self.mode.currentText() == 'CUBICSPLINE':
            for column in range(len(key), self.table.columnCount()):
                self.table.setItem(row, column, QTableWidgetItem('0'))

    def _add_key(self):
        node, prop = self.channel.currentData()
        data = DEFAULTS[prop]
        time = 0
        count = self.table.rowCount()
        if count:
            try:
                times = [float(self.table.item(row, 0).text()) for row in range(count)]
                time = max(times) + 1
                if not math.isfinite(time):
                    raise ValueError
            except ValueError:
                self.error.setText('Enter a valid key time first.')
                return
            last = times.index(max(times))
            data = [self.table.item(last, column + 1).text() for column in range(len(data))]
        else:
            data = self.nodes[node].get(prop, data)
            if not isinstance(data, (list, tuple)) or len(data) != len(DEFAULTS[prop]):
                self.error.setText('Invalid node transform.')
                return
        self._append((time, *data))
        self.table.setCurrentCell(count, 0)
        self.table.setFocus()
        self._buttons()

    def _remove_keys(self):
        rows = self.table.selectionModel().selectedRows()
        for row in sorted((index.row() for index in rows), reverse=True):
            self.table.removeRow(row)
        self._edited()
        self._buttons()

    def accept(self):
        if self.current is None:
            return
        self._remember()
        try:
            self.relative, self.saved_clips = save_animated_copy(
                self.root, self.source, self.doc, self.index, self.name.text(), self.tracks,
                expected_source=self.source_stamp, original_tracks=self.original_tracks)
        except MODEL_ERRORS as error:
            self.error.setText(f'Cannot save copy — {error}')
            return
        super().accept()
