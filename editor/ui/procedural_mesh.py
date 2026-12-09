"""Dialogs for baking editable profile inputs and terrain to project assets."""
import json
from pathlib import Path
from PySide6.QtWidgets import (QComboBox,QDialog,QDialogButtonBox,QDoubleSpinBox,QFileDialog,
    QFormLayout,QHBoxLayout,QLabel,QLineEdit,QPlainTextEdit,QPushButton,QSpinBox,QVBoxLayout)
from editor.core.primitives import store_mesh
from editor.core.profile_mesh import profile_mesh
from editor.core.terrain import BIOMES,terrain_mesh


class MeshDialog(QDialog):
    def __init__(self,root,title,parent):
        super().__init__(parent)
        self.root=root; self.relative=None
        self.setWindowTitle(title); self.resize(465,395)
        layout=QVBoxLayout(self); self.form=QFormLayout(); layout.addLayout(self.form,1)
        self.error=QLabel(); self.error.setWordWrap(True); layout.addWidget(self.error)
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.bake); buttons.rejected.connect(self.reject); layout.addWidget(buttons)

    def number(self,label,low,high,value,integer=True):
        field=QSpinBox() if integer else QDoubleSpinBox(); field.setRange(low,high); field.setValue(value)
        self.form.addRow(label,field); return field


class ProfileDialog(MeshDialog):
    def __init__(self,root,parent):
        super().__init__(root,'Model from profile',parent)
        self.mode=QComboBox(); self.mode.addItems(['Extrude','Sweep','Revolve']); self.form.addRow('Operation',self.mode)
        self.profile=QPlainTextEdit(); self.path=QPlainTextEdit()
        self.form.addRow('Profile points (2D)',self.profile); self.form.addRow('Path points (XYZ)',self.path)
        self.detail=self.number('Subdivisions',3,64,16)
        self.hint=QLabel(); self.hint.setWordWrap(True); self.form.addRow(self.hint)
        self.saved={}
        self.last=None
        self.mode.currentTextChanged.connect(self.defaults); self.defaults(self.mode.currentText())

    def defaults(self,mode):
        if self.last: self.saved[self.last]=(self.profile.toPlainText(),self.path.toPlainText())
        square='[[-0.4,-0.4],[0.4,-0.4],[0.4,0.4],[-0.4,0.4]]'
        defaults={'Extrude':(square,'[[0,0,0],[0,2,0]]'),'Sweep':(square,'[[0,0,0],[0,1,0],[1,2,0],[2,2,1]]'),
                  'Revolve':('[[0.7,0],[0.8,0.4],[0.4,1],[0.5,1.3]]','[]')}
        outline,path=self.saved.get(mode,defaults[mode]); self.profile.setPlainText(outline); self.path.setPlainText(path)
        self.path.setEnabled(mode!='Revolve'); self.detail.setEnabled(mode!='Extrude')
        self.hint.setText({'Extrude':'Use a closed profile and two path endpoints. End caps support concave profiles.',
                           'Sweep':'The profile follows a Catmull–Rom spline through the path points.',
                           'Revolve':'Enter [radius, height] pairs from bottom to top. The axis is Y.'}[mode])
        self.last=mode

    def bake(self):
        self.name=self.mode.currentText()
        try:
            model=profile_mesh(self.name,json.loads(self.profile.toPlainText()),json.loads(self.path.toPlainText()),self.detail.value())
            self.relative=store_mesh(self.root,'procedural',self.name.lower(),model)
        except (ValueError,OSError,TypeError) as error:
            self.error.setText(str(error)); return
        self.accept()


class TerrainDialog(MeshDialog):
    def __init__(self,root,models,parent):
        super().__init__(root,'Terrain and scatter',parent)
        self.seed=self.number('Seed',0,2147483647,42); self.size=self.number('Width / length',1,10000,12,False)
        self.height=self.number('Height',0,1000,2,False); self.steps=self.number('Grid cells per edge',2,192,32)
        self.biome=QComboBox(); self.biome.addItems(BIOMES); self.form.addRow('Biome',self.biome)
        self.image=QLineEdit(); self.image.setPlaceholderText('Seeded noise')
        row=QHBoxLayout(); row.addWidget(self.image); browse=QPushButton('Browse…'); row.addWidget(browse)
        def choose():
            file,_=QFileDialog.getOpenFileName(self,'Heightmap',str(root),'Heightmaps (*.png *.jpg *.jpeg *.bmp)')
            if file: self.image.setText(file)
        browse.clicked.connect(choose); self.form.addRow('Heightmap',row)
        self.model=QComboBox(); self.model.addItem('None','')
        for path in models: self.model.addItem(Path(path).stem,path)
        self.form.addRow('Scatter model',self.model)
        self.count=self.number('Target instances',0,1024,30); self.slope=self.number('Maximum slope (°)',0,90,30,False)
        self.scatter=[]

    def bake(self):
        try:
            model,self.scatter=terrain_mesh(self.seed.value(),self.size.value(),self.height.value(),self.steps.value(),
                                            self.biome.currentText(),self.count.value() if self.model.currentData() else 0,
                                            self.slope.value(),self.image.text().strip() or None)
            self.relative=store_mesh(self.root,'procedural','terrain',model)
        except (ValueError,OSError) as error:
            self.error.setText(str(error)); return
        self.accept()
