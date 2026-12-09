from copy import deepcopy

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QPushButton)


class LightingDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.scene = window.scene
        three = self.scene.get('features', {}).get('3d', {})
        self.lights = deepcopy(three.get('lights', []))
        self.settings = deepcopy(three.get('shadows', {}))
        self.setWindowTitle('Scene Lighting')
        form = QFormLayout(self)
        self.index = QComboBox()
        new, remove = QPushButton('Add light'), QPushButton('Remove')
        row = QHBoxLayout()
        for widget in (self.index, new, remove): row.addWidget(widget)
        form.addRow('Light', row)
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
        self.error=QLabel()
        form.addRow(self.error)
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.apply)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.current=-1
        self.index.currentIndexChanged.connect(self.select)
        self.kind.currentTextChanged.connect(self.update_kind)
        for i,light in enumerate(self.lights[:4]): self.index.addItem(f'Light {i+1}')
        new.clicked.connect(self.add_light)
        remove.clicked.connect(self.remove_light)
        self.select(self.index.currentIndex())

    def update_kind(self,kind):
        self.casts.setEnabled(kind=='directional')
        self.angle.setEnabled(kind=='spot')
        for field in self.fields['position']: field.setEnabled(kind!='directional')
        for field in self.fields['direction']: field.setEnabled(kind!='point')

    def save_current(self):
        if self.current<0: return
        light=self.lights[self.current]
        light.update(kind=self.kind.currentText(),intensity=self.intensity.value(),
                     angle=self.angle.value(),casts_shadow=self.casts.isChecked())
        for key,fields in self.fields.items(): light[key]=[field.value() for field in fields]

    def select(self,index):
        self.save_current()
        self.current=index
        self.kind.setEnabled(index>=0)
        if index<0: return
        light=self.lights[index]
        self.kind.setCurrentText(light.get('kind','point'))
        self.update_kind(self.kind.currentText())
        self.intensity.setValue(light.get('intensity',1))
        self.angle.setValue(light.get('angle',30))
        self.casts.setChecked(light.get('casts_shadow',False))
        for key,default in [('direction',[.3,.8,.5]),('color',[1,1,1]),('position',[0,2,0])]:
            for widget,value in zip(self.fields[key],light.get(key,default)): widget.setValue(value)

    def add_light(self):
        if len(self.lights)>=4:
            self.error.setText('The renderer supports four active lights.')
            return
        self.lights.append({'kind':'directional'})
        self.index.addItem(f'Light {len(self.lights)}')
        self.index.setCurrentIndex(len(self.lights)-1)

    def remove_light(self):
        if self.current<0: return
        index=self.current
        self.current=-1
        self.lights.pop(index)
        self.index.removeItem(index)
        if len(self.lights)>=4: self.index.addItem('Light 4')
        for i in range(self.index.count()): self.index.setItemText(i,f'Light {i+1}')

    def apply(self):
        self.save_current()
        for i,light in enumerate(self.lights[:4]):
            if light.get('kind') in ('spot','directional') and sum(v*v for v in light.get('direction',[0,1,0]))<1e-8:
                self.error.setText(f'Light {i+1} needs a nonzero direction.')
                return
        self.accept()

    def result_scene(self):
        scene=deepcopy(self.scene)
        three=scene.setdefault('features',{}).setdefault('3d',{})
        three['lights']=self.lights
        three['shadows']={'distance':self.distance.value(),'bias':self.bias.value(),'debug':self.debug.currentIndex()}
        return scene
