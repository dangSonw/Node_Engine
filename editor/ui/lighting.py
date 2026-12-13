from copy import deepcopy

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QPushButton, QSpinBox)


class LightingDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.scene = window.scene
        three = self.scene.get('features', {}).get('3d', {})
        self.lights = deepcopy(three.get('lights', []))
        self.settings = three.get('shadows', {})
        self.setWindowTitle('Scene Lighting')
        form = QFormLayout(self)
        self.index = QComboBox()
        new, remove = QPushButton('Add light'), QPushButton('Remove')
        row = QHBoxLayout()
        for widget in (self.index, new, remove): row.addWidget(widget)
        form.addRow('Light', row)
        self.light_budget = QSpinBox()
        self.light_budget.setRange(1, 32)
        self.light_budget.setValue(three.get('light_budget', 4))
        self.light_budget.setToolTip('More lights increase per-pixel shading cost. The atmosphere sun takes priority.')
        form.addRow('Active light limit', self.light_budget)
        self.budget_status = QLabel()
        self.budget_status.setWordWrap(True)
        form.addRow(self.budget_status)
        self.kind = QComboBox()
        self.kind.addItems(['directional', 'point', 'spot'])
        form.addRow('Type', self.kind)

        def number(low,high,step=.1):
            field=QDoubleSpinBox()
            field.setDecimals(4)
            field.setRange(low,high)
            field.setSingleStep(step)
            return field

        self.fields={}
        for key,label,low,high in [('color','Linear RGB',0,32),('position','Position',-10000,10000),
                                   ('direction','Direction',-1,1)]:
            row=QHBoxLayout()
            self.fields[key]=[number(low,high) for _ in range(3)]
            for field in self.fields[key]: row.addWidget(field)
            form.addRow(label,row)
        self.intensity=number(0,10000)
        self.angle=number(1,89)
        self.casts=QCheckBox('Cast cascaded directional shadows')
        form.addRow('Intensity', self.intensity)
        form.addRow('Spot half-angle (°)',self.angle)
        form.addRow(self.casts)
        self.distance=number(.5,2000)
        self.distance.setValue(self.settings.get('distance',40))
        self.bias=number(0,.1,.0001)
        self.bias.setValue(self.settings.get('bias',.0006))
        form.addRow('Shadow distance',self.distance)
        form.addRow('Depth bias',self.bias)
        self.debug=QComboBox()
        self.debug.addItems(['Shaded scene','Cascade coverage','Shadow visibility'])
        self.debug.setCurrentIndex(self.settings.get('debug',0))
        form.addRow('View',self.debug)
        self.initial_shadows = self.shadow_values()
        self.error=QLabel()
        form.addRow(self.error)
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.apply)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.current=-1
        self.index.addItems([f'Light {i+1}' for i in range(len(self.lights))])
        self.index.currentIndexChanged.connect(self.select)
        self.kind.currentTextChanged.connect(self.update_kind)
        new.clicked.connect(self.add_light)
        remove.clicked.connect(self.remove_light)
        self.select(self.index.currentIndex())
        self.light_budget.valueChanged.connect(self.update_budget)
        self.kind.currentTextChanged.connect(self.update_budget)
        for field in [self.intensity, *self.fields['color']]:
            field.valueChanged.connect(self.update_budget)
        self.index.currentIndexChanged.connect(self.update_budget)
        self.update_budget()

    def update_budget(self):
        sun = bool(self.scene.get('features', {}).get('3d', {}).get('atmosphere'))
        active = int(sun)
        disabled = 0
        skipped = []
        limit = self.light_budget.value()
        for i, light in enumerate(self.lights):
            if i == self.current:
                light = self.light_values()
            if sun and light.get('kind') == 'directional':
                sun = False
                continue
            if light.get('intensity', 1) <= 0 or max(light.get('color', [1, 1, 1])) <= 0:
                disabled += 1
            elif active < limit:
                active += 1
            else:
                skipped.append(str(i + 1))
        message = f'{active} active, {disabled} off or black'
        if skipped:
            numbers = ', '.join(skipped[:6])
            suffix = '…' if len(skipped) > 6 else ''
            message += f'. Over limit ({len(skipped)}) — lights {numbers}{suffix}'
        self.budget_status.setText(message)

    def update_kind(self,kind):
        self.casts.setEnabled(kind=='directional')
        self.angle.setEnabled(kind=='spot')
        for field in self.fields['position']: field.setEnabled(kind!='directional')
        for field in self.fields['direction']: field.setEnabled(kind!='point')

    def shadow_values(self):
        return dict(distance=self.distance.value(), bias=self.bias.value(), debug=self.debug.currentIndex())

    def light_values(self):
        values = dict(kind=self.kind.currentText(), intensity=self.intensity.value(),
                      angle=self.angle.value(), casts_shadow=self.casts.isChecked())
        for key, fields in self.fields.items():
            values[key] = [field.value() for field in fields]
        return values

    def save_current(self):
        if self.current < 0:
            return
        light = self.lights[self.current]
        # Spin boxes can round or clamp imported values. Keep untouched components exact.
        for key, value in self.light_values().items():
            initial = self.initial_light[key]
            if value == initial:
                continue
            if key in self.fields and key in light:
                value = [old if a == b else b for old, a, b in zip(light[key], initial, value)]
            light[key] = value

    def select(self,index):
        self.save_current()
        self.current=index
        self.kind.setEnabled(index>=0)
        self.intensity.setEnabled(index>=0)
        for field in self.fields['color']:
            field.setEnabled(index>=0)
        if index < 0:
            self.casts.setEnabled(False)
            self.angle.setEnabled(False)
            for field in self.fields['direction'] + self.fields['position']:
                field.setEnabled(False)
            return
        light=self.lights[index]
        self.kind.setCurrentText(light.get('kind','point'))
        self.update_kind(self.kind.currentText())
        self.intensity.setValue(light.get('intensity',1))
        self.angle.setValue(light.get('angle',30))
        self.casts.setChecked(light.get('casts_shadow',False))
        for key,default in [('direction',[.3,.8,.5]),('color',[1,1,1]),('position',[0,2,0])]:
            for widget,value in zip(self.fields[key],light.get(key,default)): widget.setValue(value)
        self.initial_light = self.light_values()

    def add_light(self):
        if len(self.lights)>=1024:
            self.error.setText('A scene can contain up to 1024 lights.')
            return
        self.lights.append(dict(kind='directional', direction=[.3,.8,.5], position=[0,2,0],
                                intensity=1, color=[1,1,1], angle=30, casts_shadow=False))
        self.index.addItem(f'Light {len(self.lights)}')
        self.index.setCurrentIndex(len(self.lights)-1)

    def remove_light(self):
        if self.current<0: return
        index=self.current
        self.current=-1
        self.lights.pop(index)
        self.index.removeItem(index)
        self.error.clear()
        for i in range(self.index.count()): self.index.setItemText(i,f'Light {i+1}')

    def apply(self):
        self.save_current()
        for i,light in enumerate(self.lights):
            if light.get('kind') in ('spot','directional') and sum(v*v for v in light.get('direction',[0,1,0]))<1e-8:
                self.error.setText(f'Light {i+1} needs a nonzero direction.')
                return
        self.accept()

    def result_scene(self):
        scene = deepcopy(self.scene)
        if self.light_budget.value() != scene.get('features', {}).get('3d', {}).get('light_budget', 4):
            scene.setdefault('features', {}).setdefault('3d', {})['light_budget'] = self.light_budget.value()
        original = scene.get('features', {}).get('3d', {}).get('lights', [])
        if self.lights != original:
            scene.setdefault('features', {}).setdefault('3d', {})['lights'] = deepcopy(self.lights)
        for key, value in self.shadow_values().items():
            if value != self.initial_shadows[key]:
                three = scene.setdefault('features', {}).setdefault('3d', {})
                three.setdefault('shadows', {})[key] = value
        return scene
