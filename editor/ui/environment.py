from copy import deepcopy
from PySide6.QtWidgets import (QCheckBox,QComboBox,QDialog,QDialogButtonBox,QDoubleSpinBox,QFileDialog,
                               QFormLayout,QHBoxLayout,QLabel,QLineEdit,QPushButton)
from editor.core.environment import bake_probe


class EnvironmentDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window=window
        self.setWindowTitle('Sky and reflection probe')
        self.resize(470,280)
        form=QFormLayout(self)
        current=window.scene.get('features',{}).get('3d',{}).get('environment',{})
        self.panorama=QLineEdit()
        self.panorama.setPlaceholderText('Procedural daylight sky')
        browse=QPushButton('Browse…')
        def choose():
            path,_=QFileDialog.getOpenFileName(self,'Equirectangular panorama','','Images (*.png *.jpg *.jpeg *.bmp)')
            if path: self.panorama.setText(path)
        browse.clicked.connect(choose)
        row=QHBoxLayout();row.addWidget(self.panorama);row.addWidget(browse)
        form.addRow('Sky panorama',row)
        self.position=[]
        row=QHBoxLayout()
        for axis,value in zip('XYZ',current.get('position',[0,1.5,0])):
            field=QDoubleSpinBox();field.setRange(-100000,100000);field.setValue(value);field.setPrefix(axis+' ')
            self.position.append(field);row.addWidget(field)
        form.addRow('Probe position',row)
        self.resolution=QComboBox();self.resolution.addItems(['64','128','256']);self.resolution.setCurrentText('128')
        form.addRow('Probe width',self.resolution)
        self.intensity=QDoubleSpinBox();self.intensity.setRange(0,32);self.intensity.setValue(current.get('intensity',1.))
        form.addRow('Lighting intensity',self.intensity)
        self.sky=QCheckBox('Draw sky behind scene');self.sky.setChecked(current.get('visible',True))
        form.addRow(self.sky)
        self.error=QLabel();self.error.setWordWrap(True);form.addRow(self.error)
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText('Bake probe')
        buttons.accepted.connect(self.bake);buttons.rejected.connect(self.reject)
        self.after=None
        if current:
            buttons.addButton('Remove probe',QDialogButtonBox.DestructiveRole).clicked.connect(self.remove)
        form.addRow(buttons)

    def remove(self):
        self.after=deepcopy(self.window.scene)
        self.after['features']['3d'].pop('environment',None)
        self.accept()

    def bake(self):
        try:
            probe=bake_probe(self.window.project_path.parent,self.window.scene,[f.value() for f in self.position],
                             self.panorama.text() or None,int(self.resolution.currentText()))
            probe.update(intensity=self.intensity.value(),visible=self.sky.isChecked())
        except (ValueError,RuntimeError,OSError) as error:
            self.error.setText(str(error));return
        self.after=deepcopy(self.window.scene)
        self.after.setdefault('features',{}).setdefault('3d',{})['environment']=probe
        self.accept()
