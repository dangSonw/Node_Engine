"""Edit scene colliders and joint definitions using shared validation."""
from copy import deepcopy
from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import (QDialog, QFormLayout, QComboBox, QLineEdit,
    QCheckBox, QLabel, QDialogButtonBox, QHBoxLayout)
from editor.core.physics import (SURFACE_PRESETS, default_body, default_character,
    edit_joint, joint_settings, scene_joints, validate_body)


class RigidBodyDialog(QDialog):
    def __init__(self, body=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Rigid Body and Collider')
        form = QFormLayout(self)
        form.setVerticalSpacing(3)
        value = body or default_body()
        self.choices, self.fields, self.flags = {}, {}, {}
        shapes = ['box', 'sphere', 'capsule']
        self.parts = value.get('parts')
        if self.parts:
            shapes.append(value['shape'])
        for key, options in [('shape', shapes),
                             ('motion', ['static', 'kinematic', 'dynamic'])]:
            widget = QComboBox(); widget.addItems(options); widget.setCurrentText(value[key])
            widget.setAccessibleName('Rigid body ' + key)
            form.addRow(key.title(), widget); self.choices[key] = widget
        self.extents = [QLineEdit(str(v)) for v in value['half_extents']]
        row = QHBoxLayout()
        for axis, widget in zip('XYZ', self.extents):
            widget.setAccessibleName('Box half extent ' + axis)
            row.addWidget(QLabel(axis)); row.addWidget(widget)
        form.addRow('Box half extents', row)
        for key, label in [('radius','Sphere/capsule radius'), ('half_height','Capsule half cylinder height'),
                           ('mass','Mass'),
                           ('gravity_scale','Gravity multiplier'), ('linear_damping','Linear damping'),
                           ('angular_damping','Angular damping'), ('mask','Collision layer mask')]:
            widget = QLineEdit(str(value[key])); widget.setAccessibleName('Rigid body ' + key)
            self.fields[key] = widget; form.addRow(label, widget)
        self.surface = QComboBox()
        self.surface.setAccessibleName('Rigid body physical material')
        self.surface.addItems(['Manual', *SURFACE_PRESETS])
        self.surface.setToolTip('Set sliding friction and bounce independently of the visual material.')
        form.addRow('Physical material', self.surface)
        coefficients = QHBoxLayout()
        for key, label in [('friction', 'Friction (0–10)'), ('restitution', 'Restitution (0–1)')]:
            widget = QLineEdit(str(value[key]))
            widget.setAccessibleName('Rigid body ' + key)
            self.fields[key] = widget
            coefficients.addWidget(QLabel(label))
            coefficients.addWidget(widget)
            widget.textChanged.connect(self.match_surface)
        form.addRow(coefficients)
        self.surface.currentTextChanged.connect(self.apply_surface)
        self.match_surface()
        for key, label in [('enabled','Enabled'), ('sensor','Trigger (sensor)'),
                           ('continuous','Continuous collision detection')]:
            widget = QCheckBox(label); widget.setChecked(value[key])
            widget.setAccessibleName('Rigid body ' + key); self.flags[key] = widget; form.addRow(widget)
        self.character = QCheckBox('Character controller (upright capsule)')
        self.character.setChecked('character' in value); form.addRow(self.character)
        self.character_fields = {}
        config = value.get('character', default_character())
        for key,label in [('max_slope','Walkable slope (degrees)'),('step_height','Step height (metres)'),
                          ('floor_snap','Floor snap (metres)'),('max_strength','Push strength (newtons)')]:
            widget = QLineEdit(str(config[key])); widget.setAccessibleName('Character ' + key)
            self.character_fields[key] = widget; form.addRow(label,widget)
        note = QLabel('Dimensions are local to the entity, centered on its origin. Capsules use the Y axis. '
                      'The entity Layer controls filtering. These settings apply when the scene starts.')
        note.setWordWrap(True); form.addRow(note)
        self.error = QLabel(); self.error.setWordWrap(True); form.addRow(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject); form.addRow(buttons)
        self.choices['shape'].currentTextChanged.connect(self.update_shape)
        self.character.toggled.connect(self.update_character)
        self.update_character()

    def apply_surface(self, name):
        for key, value in SURFACE_PRESETS.get(name, {}).items():
            with QSignalBlocker(self.fields[key]):
                self.fields[key].setText(str(value))

    def match_surface(self):
        try:
            values = {key: float(self.fields[key].text()) for key in ('friction', 'restitution')}
        except ValueError:
            values = {}
        name = next((name for name, preset in SURFACE_PRESETS.items() if values == preset), 'Manual')
        # Preserve typed text even when a partial edit happens to match a preset.
        with QSignalBlocker(self.surface):
            self.surface.setCurrentText(name)

    def update_character(self, *_):
        enabled = self.character.isChecked()
        if enabled:
            self.choices['shape'].setCurrentText('capsule')
            self.choices['motion'].setCurrentText('kinematic')
            self.flags['sensor'].setChecked(False)
        for widget in self.choices.values(): widget.setEnabled(not enabled)
        self.flags['sensor'].setEnabled(not enabled)
        for widget in self.character_fields.values(): widget.setEnabled(enabled)
        self.update_shape()

    def update_shape(self, *_):
        shape = self.choices['shape'].currentText()
        for widget in self.extents: widget.setEnabled(shape == 'box')
        self.fields['radius'].setEnabled(shape in ('sphere', 'capsule'))
        self.fields['half_height'].setEnabled(shape == 'capsule')

    def accept(self):
        try:
            body = {key: widget.currentText() for key, widget in self.choices.items()}
            body.update({key: (int(widget.text()) if key == 'mask' else float(widget.text()))
                         for key, widget in self.fields.items()})
            body.update({key: widget.isChecked() for key, widget in self.flags.items()})
            body['half_extents'] = [float(widget.text()) for widget in self.extents]
            if body['shape'] in ('compound', 'mesh'):
                body['parts'] = self.parts
            if self.character.isChecked():
                body['character'] = {key:float(widget.text()) for key,widget in self.character_fields.items()}
            validate_body(body)
        except ValueError as error:
            self.error.setText(str(error)); return
        self.result_body = body
        super().accept()


class JointDialog(QDialog):
    """Create or replace one pair in the same transaction as an Inspector edit."""

    def __init__(self, scene, selected, joint=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Physics Joint')
        self.scene = scene
        self.original = joint
        form = QFormLayout(self)
        self.name = QLineEdit(joint['id'] if joint else '')
        self.name.setReadOnly(joint is not None)
        self.kind = QComboBox()
        self.kind.addItems(['hinge', 'slider'])
        form.addRow('ID', self.name)
        form.addRow('Type', self.kind)
        self.first, self.second = QComboBox(), QComboBox()
        for obj in scene['entities']:
            body = obj.get('rigid_body')
            if body and not body['sensor'] and 'character' not in body:
                for combo in (self.first, self.second):
                    combo.addItem(f"{obj['name']} ({obj['id']})", obj['id'])
        self.first.setCurrentIndex(self.first.findData(joint['first'] if joint else selected))
        self.second.setCurrentIndex(self.second.findData(joint['second']) if joint else
                                    (1 if self.first.currentIndex() == 0 else 0))
        form.addRow('Reference body', self.first)
        form.addRow('Moving body', self.second)
        self.anchor, self.axis, self.limits, self.friction = QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit('0')
        self.anchor.setPlaceholderText('Default: moving body origin')
        form.addRow('World pivot (X, Y, Z)', self.anchor)
        form.addRow('World axis (X, Y, Z)', self.axis)
        self.limit_label = QLabel()
        self.friction_label = QLabel()
        form.addRow(self.limit_label, self.limits)
        form.addRow(self.friction_label, self.friction)
        self.collide = QCheckBox('Allow contact between the two bodies')
        form.addRow(self.collide)
        self.error = QLabel()
        self.error.setWordWrap(True)
        form.addRow(self.error)
        self.kind.currentTextChanged.connect(self.change_kind)
        self.change_kind(self.kind.currentText())
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        if joint:
            self.kind.setCurrentText(joint['kind'])
            for key in ('anchor', 'axis', 'limits'):
                getattr(self, key).setText(', '.join(map(str, joint[key] or [])))
            self.friction.setText(str(joint['friction']))
            self.collide.setChecked(joint['collide'])
            remove = buttons.addButton('Remove joint', QDialogButtonBox.ButtonRole.DestructiveRole)
            remove.clicked.connect(self.remove)
        form.addRow(buttons)

    def change_kind(self, kind):
        hinge = kind == 'hinge'
        self.axis.setText('0, 1, 0' if hinge else '1, 0, 0')
        self.limit_label.setText('Limits (degrees)' if hinge else 'Limits (world units)')
        self.friction_label.setText('Friction torque' if hinge else 'Friction force')
        self.limits.setText('-180, 180' if hinge else '-1, 1')

    def remove(self):
        self.result_scene = deepcopy(self.scene)
        edit_joint(self.result_scene, self.original['id'], None)
        super().accept()

    def accept(self):
        def vector(field):
            return [float(value) for value in field.text().split(',')]

        try:
            name = self.name.text()
            if not self.original and any(j['id'] == name for j in scene_joints(self.scene)):
                raise ValueError('Choose a new joint ID')
            joint = joint_settings(self.kind.currentText(), name, self.first.currentData(), self.second.currentData(),
                                   axis=vector(self.axis), limits=vector(self.limits),
                                   anchor=vector(self.anchor) if self.anchor.text().strip() else None,
                                   collide=self.collide.isChecked(), friction=float(self.friction.text()))
            self.result_scene = deepcopy(self.scene)
            edit_joint(self.result_scene, name, joint)
        except ValueError as error:
            self.error.setText(str(error))
            return
        super().accept()
