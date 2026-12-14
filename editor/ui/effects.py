from copy import deepcopy
from uuid import uuid4

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox)

from editor.core.feature_pipeline import validate_emitter_profile
from editor.core.sprites import scene_assets


EMITTER_PRESETS = {
    'Sparks': dict(radius=.07, opacity=1, rate=85, lifetime=.85, speed=4.5,
                   gravity=9.8, softness=.08, color=[3, 1.25, .18]),
    'Embers': dict(radius=.06, opacity=.95, rate=18, lifetime=2.7, speed=1.25,
                   gravity=-.12, softness=.12, color=[2.4, .36, .04]),
    'Steam': dict(radius=.38, opacity=.18, rate=32, lifetime=1.8, speed=1.2,
                  gravity=-.4, softness=.55, color=[.82, .93, 1]),
    'Smoke': dict(radius=.65, opacity=.24, rate=16, lifetime=4, speed=.52,
                  gravity=-.18, softness=.8, color=[.16, .17, .2]),
    'Falling petals': dict(radius=.09, opacity=.9, rate=12, lifetime=4, speed=1.75,
                           gravity=1.6, softness=.08, color=[1, .34, .52]),
}
DEFAULT_COLOR = [1, .48, .12]
DEFAULT_SEED = 42


class EmitterProfileDialog(QDialog):
    def __init__(self, parent, entry):
        super().__init__(parent)
        self.setWindowTitle('Particle motion and lifetime')
        form = QFormLayout(self)
        self.burst = QSpinBox()
        self.burst.setRange(0, 512)
        self.burst.setValue(entry.get('burst', 0))
        form.addRow('Particles at activation', self.burst)
        self.sheet = QComboBox()
        self.sheet.addItem('Soft circle', None)
        for sprite in scene_assets(parent.scene):
            self.sheet.addItem(f"{sprite['name']} ({sprite['columns']} × {sprite['rows']})", sprite['id'])
        if 'sheet' in entry:
            self.sheet.setCurrentIndex(self.sheet.findData(entry['sheet']))
        form.addRow('Sprite sheet', self.sheet)
        form.addRow(QLabel('Use commas between values. Clear a field to restore its default.'))
        self.inputs = {}
        for key, title, hint in (
            ('fps', 'Loop rate (frames/s)', 'Once per lifetime'),
            ('field', 'Field (X, Y, Z, radius, strength)', 'Positive pulls, negative pushes'),
            ('acceleration', 'Extra acceleration (X, Y, Z)', '0, 0, 0'),
            ('floor_y', 'Floor height (world Y)', 'No floor'),
            ('bounce', 'First bounce (0–1)', '0'),
            ('size_curve', 'Radius multipliers (0–10)', '0.6, 1.2'),
            ('opacity_curve', 'Opacity multipliers (0–1)', '1, 0'),
        ):
            field = QLineEdit()
            field.setPlaceholderText(hint)
            if key in entry:
                value = entry[key]
                field.setText(', '.join(map(str, value)) if isinstance(value, list) else str(value))
            form.addRow(title, field)
            self.inputs[key] = field
        form.addRow(QLabel('Curves use 2–16 evenly spaced samples from birth to death.'))
        self.sheet.currentIndexChanged.connect(self.inputs['fps'].setEnabled)
        self.inputs['fps'].setEnabled(bool(self.sheet.currentData()))
        self.error = QLabel()
        form.addRow(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.entry = entry

    def accept(self):
        candidate = self.entry.copy()
        if self.sheet.currentData():
            candidate['sheet'] = self.sheet.currentData()
        else:
            candidate.pop('sheet', None)
        if 'burst' in candidate or self.burst.value():
            candidate['burst'] = self.burst.value()
        try:
            for key, field in self.inputs.items():
                text = field.text().strip()
                if not text or not field.isEnabled():
                    candidate.pop(key, None)
                else:
                    if key in ('floor_y', 'bounce', 'fps'):
                        value = float(text)
                    else:
                        value = [float(x) for x in text.split(',')]
                    if value != candidate.get(key):
                        candidate[key] = value
            if 'floor_y' in self.entry and 'floor_y' not in candidate:
                candidate.pop('bounce', None)
            validate_emitter_profile(candidate)
        except ValueError as error:
            self.error.setText(str(error))
            return
        self.entry.clear()
        self.entry.update(candidate)
        super().accept()


class EffectsDialog(QDialog):
    def __init__(self,window):
        super().__init__(window)
        self.scene=window.scene
        self.entries=deepcopy(self.scene.get('features',{}).get('3d',{}).get('effects',[]))
        self.setWindowTitle('Scene Effects')
        form=QFormLayout(self)
        self.index=QComboBox()
        self.add_button = QPushButton('Add effect')
        self.remove_button = QPushButton('Remove')
        row=QHBoxLayout()
        for w in (self.index, self.add_button, self.remove_button):
            row.addWidget(w)
        form.addRow(row)
        self.kind=QComboBox()
        for k,n in [('emitter','Particle emitter'),('trail','Motion trail'),('decal','Projected decal'),('fog','Fog volume')]:
            self.kind.addItem(n,k)
        self.anchor=QComboBox()
        for e in self.scene['entities']: self.anchor.addItem(e.get('name',e['id']),e['id'])
        form.addRow('Effect',self.kind)
        form.addRow('Attached entity',self.anchor)
        self.preset = QComboBox()
        self.preset.addItems(['Custom', *EMITTER_PRESETS])
        self.preset.setToolTip('Choose a starting point, then adjust the particle settings below.')
        form.addRow('Emitter preset', self.preset)
        self.seed = QSpinBox()
        self.seed.setRange(0, 1_000_000)
        self.seed.setValue(DEFAULT_SEED)
        self.seed.setToolTip('Reuse a seed to repeat the launch directions, or change it to vary the pattern.')
        self.profile = QPushButton('Motion and lifetime…')
        self.profile.clicked.connect(self.edit_profile)
        row = QHBoxLayout()
        row.addWidget(self.seed)
        row.addWidget(self.profile)
        form.addRow('Random seed', row)
        self.fields={}
        for key,title,lo,hi,default in [('radius','Radius / half extent',.01,100,.3),('opacity','Opacity',0,1,.75),
                ('rate','Particles per second',0,256,24),('lifetime','Lifetime (s)',.05,20,1.5),('speed','Initial speed',0,100,2),
                ('gravity','Gravity',-100,100,1),('softness','Soft intersection distance',0,10,.3),('density','Fog density',0,10,1)]:
            field=QDoubleSpinBox()
            field.setRange(lo,hi)
            field.setSingleStep(.1)
            field.setValue(default)
            form.addRow(title,field)
            self.fields[key]=(field,default)
        self.rgb=[]
        row=QHBoxLayout()
        for value in DEFAULT_COLOR:
            field=QDoubleSpinBox()
            field.setRange(0,10)
            field.setValue(value)
            self.rgb.append(field)
            row.addWidget(field)
        form.addRow('Linear RGB',row)
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.current=-1
        self.index.addItems([e['kind'] for e in self.entries])
        self.index.currentIndexChanged.connect(self.select)
        self.kind.currentIndexChanged.connect(self.relevance)
        self.select(self.index.currentIndex())
        self.add_button.clicked.connect(self.add_effect)
        self.remove_button.clicked.connect(self.remove_effect)
        self.preset.currentTextChanged.connect(self.apply_preset)
        for key, (field, _) in self.fields.items():
            if key != 'density':
                field.valueChanged.connect(self.match_preset)
        for field in self.rgb:
            field.valueChanged.connect(self.match_preset)

    def edit_profile(self):
        dialog = EmitterProfileDialog(self, self.entries[self.current])
        dialog.exec()
        dialog.deleteLater()

    def apply_preset(self, name):
        if not self.preset.isEnabled() or name not in EMITTER_PRESETS:
            return
        values = EMITTER_PRESETS[name]
        for key, (field, _) in self.fields.items():
            if key in values:
                with QSignalBlocker(field):
                    field.setValue(values[key])
        for field, value in zip(self.rgb, values['color']):
            with QSignalBlocker(field):
                field.setValue(value)
        # Applying a preset explicitly replaces even values that rounded to the same number.
        self.entries[self.current].update(deepcopy(values))
        self.initial.update(values)

    def match_preset(self):
        values = {key: field.value() for key, (field, _) in self.fields.items() if key != 'density'}
        values['color'] = [field.value() for field in self.rgb]
        name = next((name for name, preset in EMITTER_PRESETS.items() if values == preset), 'Custom')
        with QSignalBlocker(self.preset):
            self.preset.setCurrentText(name)

    def relevance(self):
        active = self.current >= 0
        self.add_button.setEnabled(self.anchor.count() > 0 and len(self.entries) < 32)
        self.remove_button.setEnabled(active)
        self.kind.setEnabled(active)
        self.anchor.setEnabled(active)
        for field in (self.fields['radius'][0], self.fields['opacity'][0], *self.rgb):
            field.setEnabled(active)
        kind = self.kind.currentData() if active else None
        self.preset.setEnabled(kind == 'emitter')
        self.seed.setEnabled(kind == 'emitter')
        self.profile.setEnabled(kind == 'emitter')
        for k in ('rate','speed','gravity'):self.fields[k][0].setEnabled(kind=='emitter')
        for k in ('lifetime','softness'):self.fields[k][0].setEnabled(kind in ('emitter','trail'))
        self.fields['density'][0].setEnabled(kind=='fog')

    def values(self):
        values = {key: field.value() for key, (field, _) in self.fields.items()}
        values.update(kind=self.kind.currentData(), entity=self.anchor.currentData(),
                      seed=self.seed.value(), color=[field.value() for field in self.rgb])
        return values

    def save_current(self):
        if self.current<0:return
        entry=self.entries[self.current]
        # Spin boxes round on display. Keep untouched precision and absent optional keys.
        values = self.values()
        for key, value in values.items():
            if value != self.initial[key]:
                if key == 'color':
                    original = entry.get('color', DEFAULT_COLOR)
                    value = [old if shown == new else new
                             for old, shown, new in zip(original, self.initial[key], value)]
                entry[key] = value
        self.initial = values
        self.index.setItemText(self.current,entry['kind'])

    def select(self,index):
        self.save_current()
        self.current=index
        if index < 0:
            self.relevance()
            return
        entry=self.entries[index]
        self.kind.setCurrentIndex(self.kind.findData(entry['kind']))
        self.anchor.setCurrentIndex(self.anchor.findData(entry['entity']))
        self.seed.setValue(entry.get('seed', DEFAULT_SEED))
        for k,(f,default) in self.fields.items():f.setValue(entry.get(k,default))
        for f,v in zip(self.rgb,entry.get('color',DEFAULT_COLOR)):f.setValue(v)
        self.initial = self.values()
        self.match_preset()
        self.relevance()

    def add_effect(self):
        if not self.add_button.isEnabled():
            return
        anchor = self.anchor.currentData() or self.anchor.itemData(0)
        self.entries.append({'id': uuid4().hex, 'kind': 'emitter', 'entity': anchor})
        self.index.addItem('emitter')
        self.index.setCurrentIndex(len(self.entries)-1)

    def remove_effect(self):
        if self.current<0:return
        index=self.current
        self.current=-1
        self.entries.pop(index)
        self.index.removeItem(index)

    def result_scene(self):
        self.save_current()
        scene=deepcopy(self.scene)
        if self.entries or 'effects' in scene.get('features', {}).get('3d', {}):
            scene.setdefault('features', {}).setdefault('3d', {})['effects'] = deepcopy(self.entries)
        return scene
