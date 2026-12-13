from copy import deepcopy
from PySide6.QtWidgets import QCheckBox,QComboBox,QDialog,QDialogButtonBox,QDoubleSpinBox,QFormLayout


class ReflectionDialog(QDialog):
    def __init__(self,window):
        super().__init__(window)
        self.scene=window.scene
        self.setWindowTitle('Planar and Screen-space Reflections')
        form=QFormLayout(self)
        data=self.scene.get('features',{}).get('3d',{}).get('reflections',{})
        self.surface=QComboBox()
        self.surface.addItem('Disabled','')
        for e in self.scene['entities']:
            if e.get('mesh'): self.surface.addItem(e.get('name',e['id']),e['id'])
        entity = data.get('entity', '')
        if self.surface.findData(entity) < 0:
            self.surface.addItem(f'Missing surface ({entity})', entity)
        self.surface.setCurrentIndex(self.surface.findData(entity))
        form.addRow('Reflective top face',self.surface)
        self.planar=QCheckBox('Render mirrored scene')
        self.ssr=QCheckBox('Trace screen-space reflections')
        self.planar.setChecked(data.get('planar',True))
        self.ssr.setChecked(data.get('ssr',True))
        form.addRow(self.planar)
        form.addRow(self.ssr)
        self.fields={}
        for key,label,lo,hi,default in [('strength','Reflectivity',0,1,.85),('temporal','History weight',0,.95,.75),
                                       ('thickness','Surface tolerance',.005,.5,.08)]:
            box=QDoubleSpinBox()
            box.setDecimals(3)
            box.setSingleStep(.025)
            box.setRange(lo,hi)
            box.setValue(data.get(key,default))
            self.fields[key]=box
            form.addRow(label,box)
        self.initial = self.values()
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def values(self):
        return dict(entity=self.surface.currentData(), ssr=self.ssr.isChecked(),
                    planar=self.planar.isChecked(), **{k: v.value() for k, v in self.fields.items()})

    def result_scene(self):
        scene = deepcopy(self.scene)
        values = self.values()
        if not values['entity']:
            scene.get('features', {}).get('3d', {}).pop('reflections', None)
        elif values != self.initial:
            three = scene.setdefault('features', {}).setdefault('3d', {})
            settings = three.setdefault('reflections', {})
            for key, value in values.items():
                if not self.initial['entity'] or self.initial[key] != value:
                    settings[key] = value
        return scene
