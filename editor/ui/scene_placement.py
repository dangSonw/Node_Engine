"""Editor commands for placing a selection on rendered geometry."""
from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout

from editor.core import scene as scene_api


class ScenePlacement:
    def __init__(self, window, menu):
        self.window = window
        self.armed = None
        self.pending = None
        self.place_action = window.action('Place on Surface', self.arm)
        self.align_action = window.action('Align Y to Surface Normal', lambda: None)
        self.align_action.setCheckable(True)
        self.align_action.setChecked(True)
        self.drop_action = window.action('Drop to Ground', self.drop)
        self.scale_action = window.action('Stretch Along Axis…', self.stretch)
        menu.addActions([self.place_action, self.align_action, self.drop_action, self.scale_action])

    def refresh(self):
        window = self.window
        selection = window.selected_entity_id()
        available = bool(selection and window.runtime.ready and window.editing_scene)
        self.place_action.setEnabled(available)
        self.drop_action.setEnabled(available)
        self.scale_action.setEnabled(bool(selection))
        if not available or (self.armed and self.armed != selection):
            self.armed = None
        if not available:
            self.pending = None

    def arm(self):
        self.window.transform_tools.tool.setCurrentText('Select')
        self.armed = self.window.selected_entity_id()
        self.window.statusBar().showMessage('Click a surface in Scene view. Esc cancels.')
        self.window.focus_game_view()

    def drop(self):
        self.armed = None
        self.request()

    def request(self, **pointer):
        window = self.window
        eid = window.selected_entity_id()
        if eid and window.editing_scene and window.runtime.ready:
            request = window.runtime.send('place_entity', entity=eid, align=self.align_action.isChecked(), **pointer)
            self.pending = (request, window.scene, eid)

    def handle(self, message):
        window = self.window
        event = message.get('event')
        if event == 'release_focus':
            self.armed = None
            window.statusBar().clearMessage()
        if event == 'entity_picked' and self.armed:
            self.armed = None
            self.request(x=message['x'], y=message['y'])
            return True
        if event not in ('placement_ready', 'placement_missed') or not self.pending:
            return False
        request, scene, eid = self.pending
        if request != message.get('request'):
            return True
        self.pending = None
        if window.scene is not scene or window.selected_entity_id() != eid or not window.editing_scene:
            return True
        if event == 'placement_missed':
            window.statusBar().showMessage('No surface under the pointer.', 4000)
            return True
        try:
            after = scene
            for field in ('position', 'rotation'):
                if scene_api.entity(after, eid)[field] != message[field]:
                    after = scene_api.set_entity_property(after, eid, field, message[field])
            window.push_scene('Place on surface', after, eid)
            surface = message.get('surface')
            target = next((e['name'] for e in scene['entities'] if e['id'] == surface), surface or 'ground plane')
            window.statusBar().showMessage(f'Placed on {target}', 4000)
        except ValueError as error:
            window.statusBar().showMessage(str(error), 5000)
        return True

    def stretch(self):
        window = self.window
        eid = window.selected_entity_id()
        if not eid:
            return
        dialog = QDialog(window)
        dialog.setWindowTitle('Stretch along axis')
        form = QFormLayout(dialog)
        axis = QComboBox()
        axis.addItems(['X', 'Y', 'Z'])
        factor = QDoubleSpinBox()
        factor.setDecimals(4)
        factor.setRange(0.0001, 10000)
        factor.setValue(2)
        form.addRow('Local axis', axis)
        form.addRow('Scale multiplier', factor)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.Accepted:
            scale = list(scene_api.entity(window.scene, eid)['scale'])
            scale[axis.currentIndex()] *= factor.value()
            try:
                after = scene_api.set_entity_property(window.scene, eid, 'scale', scale)
                window.push_scene('Stretch along ' + axis.currentText(), after, eid)
            except ValueError as error:
                window.statusBar().showMessage(str(error), 5000)
        dialog.deleteLater()
