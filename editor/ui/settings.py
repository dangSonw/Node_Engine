"""Application preferences and the installed editor plugin lifecycle."""
import os
from pathlib import Path
import shlex
import sys
from PySide6.QtCore import Qt, QSettings
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget)


SCALES = (1.0, .75, .5, .25)


def client_command(endpoint):
    python = Path(sys.executable)
    if python.name.lower() == 'pythonw.exe':
        python = python.with_name('python.exe')
    args = [str(python), str(Path(__file__).resolve().parents[1] / 'nodescp.py'), endpoint, 'describe']
    if os.name == 'nt':
        return '& ' + ' '.join("'" + arg.replace("'", "''") + "'" for arg in args)
    return shlex.join(args)


MOUSE_DEFAULTS = dict(select=1, orbit=3, pan=2, invert_x=True, invert_y=True,
                      cursor_zoom=True, reverse_wheel=False, zoom_modifier=2)
MOUSE_BUTTONS = ('Left', 'Middle', 'Right', 'Back', 'Forward')


def mouse_preferences(settings):
    result = {k: settings.value('viewport/' + k, v, type=type(v)) for k, v in MOUSE_DEFAULTS.items()}
    buttons = [result[k] for k in ('select', 'orbit', 'pan')]
    if len(set(buttons)) != 3 or any(b < 1 or b > 5 for b in buttons):
        result.update(select=1, orbit=3, pan=2)
    if result["zoom_modifier"] not in range(1,5): result["zoom_modifier"]=2
    return result


class EditorSettings(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.setWindowTitle('Editor Settings')
        self.resize(660, 430)
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        general = QWidget()
        self.tabs.addTab(general, 'General')
        general_layout = QVBoxLayout(general)
        workspace = QGroupBox('Workspace')
        general_layout.addWidget(workspace)
        self.remember = QCheckBox('Restore window and panel layout on startup')
        self.remember.setChecked(window.settings.value('general/restoreLayout', True, type=bool))
        QVBoxLayout(workspace).addWidget(self.remember)
        preview = QGroupBox('Game preview')
        general_layout.addWidget(preview)
        form = QFormLayout(preview)
        self.scale = QComboBox()
        for value in SCALES:
            self.scale.addItem(f'{value:.0%}', value)
        self.scale.setCurrentIndex(self.scale.findData(window.preview_scale))
        form.addRow('3D render scale', self.scale)
        self.fps = {}
        for key,label,default in [('editor_fps','Editor FPS while navigating',30),('play_fps','Play FPS limit',30)]:
            field=QSpinBox()
            field.setRange(1,240)
            field.setValue(window.settings.value('preview/'+key,default,type=int))
            form.addRow(label,field)
            self.fps[key]=field
        self.vsync=QCheckBox('Synchronize presentation with display (VSync)')
        self.vsync.setChecked(window.settings.value('preview/vsync',True,type=bool))
        form.addRow(self.vsync)
        self.mute = QCheckBox('Mute preview audio')
        self.mute.setChecked(window.preview_muted)
        form.addRow(self.mute)
        assets = QGroupBox('Asset inspection')
        general_layout.addWidget(assets)
        limits = QFormLayout(assets)
        self.budgets = {}
        from .asset_browser import ASSET_BUDGETS
        for label, key, low, high, default in ASSET_BUDGETS:
            field = QSpinBox()
            field.setRange(low, high)
            field.setValue(window.settings.value('budget/' + key, default, type=int))
            limits.addRow(label, field)
            self.budgets[key] = (field, default)
        general_layout.addStretch()
        mouse = QWidget()
        self.tabs.addTab(mouse, 'Viewport mouse')
        controls = QFormLayout(mouse)
        self.mouse_fields = {}
        values = mouse_preferences(window.settings)
        for key, label in [('select', 'Select / transform handle'), ('orbit', 'Hold to orbit (3D)'),
                           ('pan', 'Hold to grab and pan')]:
            combo = QComboBox()
            combo.addItems(MOUSE_BUTTONS)
            combo.setCurrentIndex(values[key] - 1)
            controls.addRow(label, combo)
            self.mouse_fields[key] = combo
        chord = QComboBox()
        chord.addItems(['Disabled','Ctrl','Shift','Alt'])
        chord.setCurrentIndex(values['zoom_modifier'] - 1)
        controls.addRow('Hold with pan button to drag-zoom', chord)
        self.mouse_fields['zoom_modifier'] = chord
        for key, label in [('invert_x', 'Reverse horizontal orbit'), ('invert_y', 'Reverse vertical orbit'),
                           ('cursor_zoom', 'Zoom toward the pointer'), ('reverse_wheel', 'Reverse scroll direction')]:
            field = QCheckBox(label)
            field.setChecked(values[key])
            controls.addRow(field)
            self.mouse_fields[key] = field
        plugins = QWidget()
        self.tabs.addTab(plugins, 'Plugins')
        row = QHBoxLayout(plugins)
        self.list = QListWidget()
        self.list.setAccessibleName('Installed plugins')
        self.list.setMaximumWidth(190)
        row.addWidget(self.list)
        detail = QVBoxLayout()
        row.addLayout(detail, 1)
        self.title, self.description, self.status = QLabel(), QLabel(), QLabel()
        self.title.setStyleSheet('font-size: 16px; font-weight: 600;')
        self.status.setAccessibleName('Plugin status')
        self.description.setWordWrap(True)
        self.enabled = QCheckBox('Enable this plugin')
        self.endpoint = QLineEdit()
        self.endpoint.setReadOnly(True)
        self.endpoint.setAccessibleName('Local session')
        self.copy = QPushButton('Copy client command')
        self.copy.clicked.connect(lambda: QApplication.clipboard().setText(client_command(self.endpoint.text())))
        for widget in (self.title, self.description, self.enabled, self.status, self.endpoint, self.copy):
            detail.addWidget(widget)
        detail.addStretch()
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addWidget(self.error)
        self.desired = {}
        for key, plugin in window.plugins.plugins.items():
            item = QListWidgetItem(plugin.name, self.list)
            item.setData(Qt.UserRole, key)
            self.desired[key] = plugin.instance is not None
        self.list.currentRowChanged.connect(self.details)
        self.enabled.toggled.connect(self.toggle)
        self.list.setCurrentRow(0)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel | QDialogButtonBox.Apply |
                                   QDialogButtonBox.RestoreDefaults)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.Apply).clicked.connect(self.apply)
        buttons.button(QDialogButtonBox.RestoreDefaults).clicked.connect(self.defaults)
        layout.addWidget(buttons)

    def key(self):
        return self.list.currentItem().data(Qt.UserRole)

    def toggle(self, enabled):
        self.desired[self.key()] = enabled
        self.details()

    def details(self, *_):
        key = self.key()
        plugin = self.window.plugins.plugins[key]
        self.title.setText(f'{plugin.name}  ·  {plugin.version}')
        self.description.setText(plugin.description)
        running = plugin.instance is not None
        self.enabled.blockSignals(True)
        self.enabled.setChecked(self.desired[key])
        self.enabled.blockSignals(False)
        state = plugin.error or ('Running' if running else 'Disabled')
        if running != self.desired[key]:
            state += ' · Change pending'
        self.status.setText('Status · ' + state)
        endpoint = plugin.instance.endpoint if running and key == 'nodescp' else ''
        self.endpoint.setText(endpoint)
        self.endpoint.setVisible(bool(endpoint))
        self.copy.setVisible(bool(endpoint))

    def defaults(self):
        for key, value in MOUSE_DEFAULTS.items():
            widget = self.mouse_fields[key]
            if isinstance(widget, QComboBox):
                widget.setCurrentIndex(value - 1)
            else:
                widget.setChecked(value)
        self.remember.setChecked(True)
        self.scale.setCurrentIndex(0)
        self.fps["editor_fps"].setValue(30)
        self.fps["play_fps"].setValue(30)
        self.vsync.setChecked(True)
        self.mute.setChecked(False)
        for field, default in self.budgets.values():
            field.setValue(default)
        self.desired = dict.fromkeys(self.desired, False)
        self.details()

    def apply(self):
        w = self.window
        manager = w.plugins
        mouse = {k: widget.currentIndex() + 1 if isinstance(widget, QComboBox) else widget.isChecked()
                 for k, widget in self.mouse_fields.items()}
        if len({mouse['select'], mouse['orbit'], mouse['pan']}) != 3:
            self.error.setText('Choose a different mouse button for select, orbit and pan.')
            self.error.show()
            return False
        applied = []
        try:
            for key, enabled in self.desired.items():
                if enabled != (manager.plugins[key].instance is not None):
                    (manager.enable if enabled else manager.disable)(key)
                    applied.append(key)
        except Exception as error:
            message = str(error)
            for key in reversed(applied):
                try:
                    (manager.disable if self.desired[key] else manager.enable)(key)
                except Exception as rollback_error:
                    message += f'\n{key}: {rollback_error}'
            self.error.setText(message)
            self.error.show()
            self.details()
            return False
        for key, enabled in self.desired.items():
            w.settings.setValue('plugins/' + key, enabled)
        w.settings.setValue('general/restoreLayout', self.remember.isChecked())
        for key, (field, _) in self.budgets.items():
            w.settings.setValue('budget/' + key, field.value())
        w.apply_preview_preferences(self.scale.currentData(), self.mute.isChecked())
        for key, value in mouse.items():
            w.settings.setValue('viewport/' + key, value)
        for key,field in self.fps.items(): w.settings.setValue('preview/'+key,field.value())
        w.settings.setValue('preview/vsync',self.vsync.isChecked())
        w.apply_render_preferences()
        w.apply_mouse_preferences()
        w.settings.sync()
        if w.settings.status() != QSettings.NoError:
            self.error.setText('The settings store could not be written. Check its permissions and try Apply again.')
            self.error.show()
            self.details()
            return False
        self.error.hide()
        self.details()
        return True

    def accept(self):
        if self.apply():
            super().accept()
