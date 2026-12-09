from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QHBoxLayout, QLabel, QSpinBox)
from editor.core.mesh_array import mesh_array


class MeshArrayDialog(QDialog):
    def __init__(self, scene, eid, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Create mesh array')
        form = QFormLayout(self)
        self.pattern = QComboBox()
        self.pattern.addItems(['Line', 'Grid', 'Ring'])
        form.addRow('Pattern', self.pattern)
        self.count, self.rows = QSpinBox(), QSpinBox()
        for field, default in ((self.count, 5), (self.rows, 3)):
            field.setRange(1, 4096)
            field.setValue(default)
        form.addRow('Items / columns', self.count)
        form.addRow('Rows', self.rows)
        spacing_row = QHBoxLayout()
        self.spacing = []
        for axis, value in zip('XYZ', (2,0,2)):
            field = QDoubleSpinBox()
            field.setRange(-100000, 100000)
            field.setValue(value)
            field.setAccessibleName('Spacing ' + axis)
            spacing_row.addWidget(QLabel(axis))
            spacing_row.addWidget(field)
            self.spacing.append(field)
        form.addRow('Spacing', spacing_row)
        self.radius = QDoubleSpinBox()
        self.radius.setRange(.01, 100000)
        self.radius.setValue(3)
        form.addRow('Ring radius', self.radius)
        self.info = QLabel()
        self.info.setWordWrap(True)
        form.addRow(self.info)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        form.addRow(buttons)

        def update():
            shape = self.pattern.currentText()
            self.rows.setEnabled(shape == 'Grid')
            self.radius.setEnabled(shape == 'Ring')
            for axis, field in enumerate(self.spacing):
                field.setEnabled(shape == 'Line' or shape == 'Grid' and axis != 1)
            total = self.count.value() * (self.rows.value() if shape == 'Grid' else 1)
            self.info.setText(f'{total:,} mesh entities including the source. Copies share the mesh asset.')
            buttons.button(QDialogButtonBox.Ok).setEnabled(2 <= total <= 4096)

        def bake():
            try:
                self.scene = mesh_array(scene, eid, self.pattern.currentText(), self.count.value(),
                                       self.rows.value(), [n.value() for n in self.spacing], self.radius.value())
            except ValueError as error:
                self.info.setText(str(error))
                return
            self.accept()

        buttons.accepted.connect(bake)
        buttons.rejected.connect(self.reject)
        self.pattern.currentTextChanged.connect(update)
        self.count.valueChanged.connect(update)
        self.rows.valueChanged.connect(update)
        update()
