from copy import deepcopy
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QListWidget, QListWidgetItem, QSpinBox)
from editor.core.primitives import store_mesh
from editor.core.scene import create_entity
from editor.core.terrain import terrain_mesh


class WaterDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window=window
        self.setWindowTitle('Water Surface')
        form=QFormLayout(self)
        current=window.scene.get('features',{}).get('3d',{}).get('water',{})
        self.mode=QComboBox()
        self.mode.addItems(['Gerstner','FFT'])
        self.mode.setCurrentText(current.get('mode','Gerstner'))
        form.addRow('Wave model',self.mode)
        self.fields={}
        for key,label,low,high,default in [('extent','Surface width',.5,250,20),('period','Repeating wavelength',.3,100,8),
                ('amplitude','Amplitude',0,10,.3),('speed','Wave speed',0,8,1),('foam','Crest foam',0,2,.7),
                ('draft','Buoyancy reference depth',.01,5,.35)]:
            box=QDoubleSpinBox()
            box.setRange(low,high)
            box.setValue(current.get(key,default))
            form.addRow(label,box)
            self.fields[key]=box
        self.seed=QSpinBox()
        self.seed.setRange(0,1000000)
        self.seed.setValue(current.get('seed',42))
        form.addRow('Spectrum seed',self.seed)
        self.bodies=QListWidget()
        for entity in window.scene['entities']:
            if entity.get('rigid_body',{}).get('motion')=='dynamic':
                item=QListWidgetItem(entity.get('name',entity['id']),self.bodies)
                item.setData(Qt.UserRole,entity['id'])
                item.setCheckState(Qt.Checked if entity['id'] in current.get('bodies',[]) else Qt.Unchecked)
        form.addRow('Floating bodies',self.bodies)
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def result_scene(self):
        scene=deepcopy(self.window.scene)
        current=scene.get('features',{}).get('3d',{}).get('water',{})
        settings={**current,**{k:v.value() for k,v in self.fields.items()}}
        settings.update(mode=self.mode.currentText(),seed=self.seed.value(),bodies=[
            self.bodies.item(i).data(Qt.UserRole) for i in range(self.bodies.count()) if self.bodies.item(i).checkState()==Qt.Checked])
        model,_=terrain_mesh(0,settings['extent'],0,64,'Meadow')
        relative=store_mesh(self.window.project_path.parent,'procedural','water',model)
        existing=next((e for e in scene['entities'] if e['id']==current.get('entity')),None)
        if existing is None: scene,eid=create_entity(scene,'Water',relative)
        else:
            eid=existing['id']
            existing['mesh']=relative
        settings['entity']=eid
        scene.setdefault('features',{}).setdefault('3d',{})['water']=settings
        return scene,eid
