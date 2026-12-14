"""Author a portable primitive or a one-node runtime spawn preset."""
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
    QHBoxLayout, QSpinBox, QVBoxLayout,
)
from editor.core.materials import scene_assets
from editor.core.primitives import FIXED_SHAPES, SHAPES


class PrimitiveDialog(QDialog):
    def __init__(self, scene, title, parent, *, mesh_only=False):
        super().__init__(parent)
        self.setWindowTitle(title)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        self.shape = QComboBox()
        self.shape.addItems(SHAPES)
        form.addRow('Shape', self.shape)
        self.segments = QSpinBox()
        self.segments.setRange(3, 128)
        self.segments.setValue(32)
        form.addRow('Radial segments', self.segments)
        def update_segments(shape):
            self.segments.setEnabled(shape not in FIXED_SHAPES)
        self.shape.currentTextChanged.connect(update_segments)
        update_segments(self.shape.currentText())
        if not mesh_only:
            self.size = []
            axes = QHBoxLayout()
            for axis in 'XYZ':
                field = QDoubleSpinBox()
                field.setAccessibleName('Scale ' + axis)
                field.setPrefix(axis + '  ')
                field.setRange(.01, 10000)
                field.setValue(1.)
                axes.addWidget(field)
                self.size.append(field)
            form.addRow('Scale', axes)
            self.material = QComboBox()
            self.material.addItem('Mesh default', '')
            for item in scene_assets(scene):
                self.material.addItem(item['name'], item['id'])
            form.addRow('Material', self.material)
            self.collision = QComboBox()
            self.collision.addItem('Visual only', False)
            self.collision.addItem('Static solid · bounding box', True)
            form.addRow('Physics', self.collision)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
