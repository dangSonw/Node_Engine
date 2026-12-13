"""Dialogs for baking editable profile inputs and terrain to project assets."""
import json
from pathlib import Path
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import (QComboBox,QDialog,QDialogButtonBox,QDoubleSpinBox,QFileDialog,
    QFormLayout,QHBoxLayout,QLabel,QLineEdit,QPlainTextDocumentLayout,QPlainTextEdit,QPushButton,QSpinBox,QVBoxLayout)
from editor.core.primitives import store_mesh
from editor.core.profile_mesh import profile_mesh, profile_settings
from editor.core.scene import entity, set_entity_property
from editor.core.terrain import BIOMES,terrain_mesh
from .profile_points import ProfileCanvas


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
    def __init__(self,root,parent,*,settings=None):
        super().__init__(root,'Model from profile',parent)
        self.resize(640, 620)
        self.mode=QComboBox(); self.mode.addItems(['Extrude','Sweep','Revolve']); self.form.addRow('Operation',self.mode)
        self.profile=QPlainTextEdit(); self.path=QPlainTextEdit()
        self.canvas = ProfileCanvas(self.profile)
        toolbar = QHBoxLayout()
        self.point_label = QLabel()
        toolbar.addWidget(self.point_label, 1)
        self.add_point = QPushButton('Add after')
        self.remove_point = QPushButton('Delete')
        self.undo = QPushButton('Undo')
        self.redo = QPushButton('Redo')
        for button in (self.add_point, self.remove_point, self.undo, self.redo):
            button.setAutoDefault(False)
            toolbar.addWidget(button)
        self.add_point.clicked.connect(self.canvas.add_after)
        self.remove_point.clicked.connect(self.canvas.remove)
        self.undo.clicked.connect(self.profile.undo)
        self.redo.clicked.connect(self.profile.redo)
        self.canvas.changed.connect(self.refresh_points)
        self.profile.undoAvailable.connect(self.undo.setEnabled)
        self.profile.redoAvailable.connect(self.redo.setEnabled)
        self.form.addRow(toolbar)
        self.form.addRow(self.canvas)
        instructions = QLabel('Drag to move. Double-click to insert. Use ← / → to select a point.')
        instructions.setWordWrap(True)
        self.form.addRow(instructions)
        self.profile.setMaximumHeight(62)
        self.path.setMaximumHeight(62)
        self.form.addRow('Profile (2D JSON)',self.profile); self.form.addRow('Path (XYZ JSON)',self.path)
        self.detail=self.number('Subdivisions',3,64,16)
        self.profile.textChanged.connect(self.error.clear)
        self.path.textChanged.connect(self.error.clear)
        self.detail.valueChanged.connect(self.error.clear)
        self.hint=QLabel(); self.hint.setWordWrap(True); self.form.addRow(self.hint)
        self.saved={}
        self.last=None
        self.mode.currentTextChanged.connect(self.defaults); self.defaults(self.mode.currentText())
        if settings is not None:
            mode, profile, path, detail = settings
            self.setWindowTitle('Edit selected profile')
            self.mode.setCurrentText(mode)
            self.profile.setPlainText(json.dumps(profile))
            self.path.setPlainText(json.dumps(path))
            self.detail.setValue(detail)

    def refresh_points(self):
        canvas = self.canvas
        self.add_point.setEnabled(canvas.can_add())
        self.remove_point.setEnabled(canvas.can_remove())
        if not canvas.vertices:
            self.point_label.setText('Check profile JSON')
            return
        x, y = canvas.preview if canvas.drag_start is not None else canvas.vertices[canvas.selected]
        self.point_label.setText(f'Point {canvas.selected + 1} / {len(canvas.vertices)}   ({x:.6g}, {y:.6g})')

    def defaults(self,mode):
        if self.last:
            self.saved[self.last] = self.profile.document(), self.path.toPlainText(), self.canvas.selected
        square='[[-0.4,-0.4],[0.4,-0.4],[0.4,0.4],[-0.4,0.4]]'
        defaults={'Extrude':(square,'[[0,0,0],[0,2,0]]'),'Sweep':(square,'[[0,0,0],[0,1,0],[1,2,0],[2,2,1]]'),
                  'Revolve':('[[0.7,0],[0.8,0.4],[0.4,1],[0.5,1.3]]','[]')}
        # Each operation has a separate document, including its text and gesture history.
        if mode in self.saved:
            document, path, selected = self.saved[mode]
        else:
            outline, path = defaults[mode]
            document = QTextDocument(self)
            document.setDocumentLayout(QPlainTextDocumentLayout(document))
            document.setPlainText(outline)
            selected = 0
        self.canvas.revolve = mode == 'Revolve'
        self.canvas.selected = selected
        self.profile.setDocument(document)
        self.canvas.read_profile()
        self.undo.setEnabled(document.isUndoAvailable())
        self.redo.setEnabled(document.isRedoAvailable())
        self.path.setPlainText(path)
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
        except (ValueError,OSError,TypeError,RecursionError) as error:
            self.error.setText(str(error)); return
        self.accept()


def edit_selected_profile(window):
    """Rebind only the selected entity, keeping the previous asset available for Undo."""
    selection = window.selected_entity_ids()
    if not window.project_path or len(selection) != 1:
        window.statusBar().showMessage('Select one mesh created with Model from Profile.', 6000)
        return
    eid = selection[0]
    root = window.project_path.parent
    try:
        original = entity(window.scene, eid).get('mesh', '')
        settings = profile_settings(root, original)
        dialog = ProfileDialog(root, window, settings=settings)
        try:
            if dialog.exec() != QDialog.Accepted or dialog.relative == original:
                return
            after = set_entity_property(window.scene, eid, 'mesh', dialog.relative)
            window.push_scene('Edit profile mesh', after, eid)
            window.refresh_assets()
        finally:
            dialog.deleteLater()
    except (OSError, ValueError) as error:
        message = f'Cannot edit profile: {error}'
        window.statusBar().showMessage(message, 6000)
        window.console.appendPlainText(message)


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
