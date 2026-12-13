"""Interactive local-space editing of static procedural meshes."""
import json
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, QSignalBlocker, QUrl, Slot
from PySide6.QtGui import QKeySequence, QShortcut, QUndoCommand, QUndoStack
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QHBoxLayout, QLabel, QPushButton, QSpinBox, QVBoxLayout)


class Move(QUndoCommand):
    def __init__(self, dialog, indices, positions):
        super().__init__('Move ' + dialog.mode.currentText().lower())
        self.dialog = dialog
        self.indices = indices
        self.before = dialog.mesh.points[indices]
        self.after = positions

    def undo(self):
        self.dialog.update_points(self.indices, self.before)

    def redo(self):
        self.dialog.update_points(self.indices, self.after)


class ViewBridge(QObject):
    """The local WebGL viewport sends picks and drag offsets to the Qt undo stack."""
    @Slot(bool)
    def ready(self, enabled):
        dialog = self.parent()
        if not enabled:
            dialog.web.hide()
            dialog.hint.setText('WebGL unavailable. Select by number and use local offsets.')
            return
        dialog.loaded = True
        mesh = dialog.mesh
        dialog.send('load', mesh.points.ravel().tolist(), mesh.edges.ravel().tolist(), mesh.faces.ravel().tolist())
        dialog.select()

    @Slot(str, int, float, float, float)
    def drag(self, mode, index, x, y, z):
        dialog = self.parent()
        if dialog.mode.currentText() == mode and 0 <= index < dialog.index.maximum():
            dialog.index.setValue(index + 1)
            dialog.move_by([x, y, z])


class DirectMeshDialog(QDialog):
    def __init__(self, root, mesh, parent=None):
        super().__init__(parent)
        self.root = root
        self.mesh = mesh
        self.relative = None
        self.loaded = False
        self.setWindowTitle('Edit mesh')
        self.resize(810, 585)
        layout = QVBoxLayout(self)
        self.history = QUndoStack(self)
        self.history.setUndoLimit(256)
        toolbar = QHBoxLayout()
        layout.addLayout(toolbar)
        self.mode = QComboBox()
        self.mode.addItems(list(mesh.elements))
        self.index = QSpinBox()
        self.index.setMinimum(1)
        self.summary = QLabel()
        toolbar.addWidget(self.mode)
        toolbar.addWidget(self.index)
        toolbar.addWidget(self.summary, 1)
        self.fit = QPushButton('Fit')
        self.fit.clicked.connect(lambda: self.send('fit'))
        self.fit.setEnabled(False)
        toolbar.addWidget(self.fit)
        for key, label, action, available in [
            (QKeySequence.Undo, 'Undo', self.history.undo, self.history.canUndoChanged),
            (QKeySequence.Redo, 'Redo', self.history.redo, self.history.canRedoChanged),
        ]:
            button = QPushButton(label)
            button.setEnabled(False)
            button.clicked.connect(action)
            available.connect(button.setEnabled)
            toolbar.addWidget(button)
            QShortcut(key, self, activated=action)

        self.hint = QLabel('Drag a component to move it. Right-drag to orbit. Scroll to zoom.')
        try:
            from PySide6.QtWebChannel import QWebChannel
            from PySide6.QtWebEngineWidgets import QWebEngineView
        except ImportError:
            self.hint.setText('Install the Designer component for 3D preview. Select by number to edit.')
        else:
            self.web = QWebEngineView(self)
            layout.addWidget(self.web, 1)
            self.channel = QWebChannel(self.web)
            self.bridge = ViewBridge(self)
            self.channel.registerObject('editor', self.bridge)
            self.web.page().setWebChannel(self.channel)
            self.web.load(QUrl.fromLocalFile(str(Path(__file__).with_name('mesh_view') / 'index.html')))
        layout.addWidget(self.hint)
        offsets = QHBoxLayout()
        layout.addLayout(offsets)
        offsets.addWidget(QLabel('Local offset'))
        self.axes = []
        for axis in 'XYZ':
            field = QDoubleSpinBox()
            field.setPrefix(axis + '  ')
            field.setDecimals(6)
            field.setRange(-1e6, 1e6)
            field.setSingleStep(.1)
            self.axes.append(field)
            offsets.addWidget(field, 1)
        self.apply = QPushButton('Move')
        self.apply.clicked.connect(lambda: self.move_by([field.value() for field in self.axes]))
        offsets.addWidget(self.apply)
        self.error = QLabel()
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Save).setText('Save GLB copy')
        self.buttons.accepted.connect(self.save)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.mode.currentTextChanged.connect(self.select)
        self.index.valueChanged.connect(self.select)
        self.select()

    def send(self, operation, *args):
        if self.loaded:
            payload = json.dumps(args, separators=(',', ':'), allow_nan=False)
            self.web.page().runJavaScript(f'viewport.{operation}(...{payload})')

    def select(self):
        mode = self.mode.currentText()
        elements = self.mesh.elements[mode]
        with QSignalBlocker(self.index):
            self.index.setMaximum(len(elements))
            self.index.setSuffix(f' / {len(elements)}')
        self.selected = elements[self.index.value() - 1]
        center = self.mesh.points[self.selected].mean(axis=0)
        self.summary.setText('Center  ' + ', '.join(f'{v:.6g}' for v in center))
        self.fit.setEnabled(self.loaded)
        self.send('select', mode, self.selected.tolist())
        self.buttons.button(QDialogButtonBox.Save).setEnabled(not np.array_equal(self.mesh.original, self.mesh.points))

    def move_by(self, offset):
        self.error.clear()
        if not any(offset):
            return
        try:
            positions = self.mesh.translated(self.selected, offset)
            if not np.array_equal(positions, self.mesh.points[self.selected]):
                self.history.push(Move(self, self.selected, positions))
        except ValueError as error:
            self.error.setText(str(error))

    def update_points(self, indices, positions):
        self.mesh.points[indices] = positions
        self.send('update', indices.tolist(), positions.ravel().tolist())
        self.select()

    def save(self):
        try:
            self.relative = self.mesh.save(self.root)
        except (OSError, ValueError) as error:
            self.error.setText(str(error))
            return
        self.accept()
