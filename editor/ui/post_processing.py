from copy import deepcopy

from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout

from editor.core.feature_pipeline import POST_CONTROLS


class PostProcessDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.scene = window.scene
        self.setWindowTitle('HDR and Post Processing')
        form = QFormLayout(self)
        current = self.scene.get('features', {}).get('3d', {}).get('post_process', {})
        self.enabled = QCheckBox('Render scene in 16-bit floating point')
        self.enabled.setChecked(current.get('enabled', False))
        form.addRow(self.enabled)
        self.controls = {}
        for key, (label, low, high, default) in POST_CONTROLS.items():
            field = QDoubleSpinBox()
            field.setRange(low, high)
            field.setSingleStep(.1)
            field.setValue(current.get(key, default))
            self.controls[key] = field
            form.addRow(label, field)
        self.fxaa = QCheckBox('FXAA edge smoothing')
        self.fxaa.setChecked(current.get('fxaa', True))
        form.addRow(self.fxaa)
        self.taa = QCheckBox('Temporal AA with FXAA fallback')
        self.taa.setChecked(current.get('taa', False))
        form.addRow(self.taa)
        self.fxaa.setDisabled(self.taa.isChecked())
        self.taa.toggled.connect(self.fxaa.setDisabled)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def result_scene(self):
        scene = deepcopy(self.scene)
        settings = {key: widget.value() for key, widget in self.controls.items()}
        settings.update(enabled=self.enabled.isChecked(), fxaa=self.fxaa.isChecked(), taa=self.taa.isChecked())
        scene.setdefault('features', {}).setdefault('3d', {})['post_process'] = settings
        return scene
