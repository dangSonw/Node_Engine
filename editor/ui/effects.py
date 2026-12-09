from copy import deepcopy
from uuid import uuid4
from PySide6.QtWidgets import (QComboBox,QDialog,QDialogButtonBox,QDoubleSpinBox,QFormLayout,
    QHBoxLayout,QLabel,QPushButton)


class EffectsDialog(QDialog):
    def __init__(self,window):
        super().__init__(window)
        self.scene=window.scene
        self.entries=deepcopy(self.scene.get('features',{}).get('3d',{}).get('effects',[]))
        self.setWindowTitle('Scene Effects')
        form=QFormLayout(self)
        self.index=QComboBox()
        add,remove=QPushButton('Add effect'),QPushButton('Remove')
        row=QHBoxLayout()
        for w in (self.index,add,remove):row.addWidget(w)
        form.addRow(row)
        self.kind=QComboBox()
        for k,n in [('emitter','Particle emitter'),('trail','Motion trail'),('decal','Projected decal'),('fog','Fog volume')]:
            self.kind.addItem(n,k)
        self.anchor=QComboBox()
        for e in self.scene['entities']: self.anchor.addItem(e.get('name',e['id']),e['id'])
        form.addRow('Effect',self.kind)
        form.addRow('Attached entity',self.anchor)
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
        for value in (1,.48,.12):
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
        add.clicked.connect(self.add_effect)
        remove.clicked.connect(self.remove_effect)
        add.setEnabled(self.anchor.count()>0)

    def relevance(self):
        kind=self.kind.currentData()
        for k in ('rate','speed','gravity'):self.fields[k][0].setEnabled(kind=='emitter')
        for k in ('lifetime','softness'):self.fields[k][0].setEnabled(kind in ('emitter','trail'))
        self.fields['density'][0].setEnabled(kind=='fog')

    def save_current(self):
        if self.current<0:return
        entry=self.entries[self.current]
        entry.update({k:f.value() for k,(f,_) in self.fields.items()})
        entry.update(kind=self.kind.currentData(),entity=self.anchor.currentData(),color=[f.value() for f in self.rgb])
        self.index.setItemText(self.current,entry['kind'])

    def select(self,index):
        self.save_current()
        self.current=index
        if index<0:return
        entry=self.entries[index]
        self.kind.setCurrentIndex(self.kind.findData(entry['kind']))
        self.anchor.setCurrentIndex(self.anchor.findData(entry['entity']))
        for k,(f,default) in self.fields.items():f.setValue(entry.get(k,default))
        for f,v in zip(self.rgb,entry.get('color',[1,.48,.12])):f.setValue(v)
        self.relevance()

    def add_effect(self):
        if len(self.entries)>=32:return
        self.entries.append({'id':uuid4().hex,'kind':'emitter','entity':self.anchor.currentData()})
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
        scene.setdefault('features',{}).setdefault('3d',{})['effects']=self.entries
        return scene
