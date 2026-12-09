"""Bake selected world geometry and preview traversable surfaces from above."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import tempfile
import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QBrush, QColor, QPen, QPolygonF
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QGraphicsScene, QGraphicsView, QLabel, QPushButton, QVBoxLayout)
from editor.core.mesh_bake import read_geometry, world_transform
from editor.core.registry import ROOT


def bake(root, scene, ids, **settings):
    executable = ROOT/'build'/('node_nav_bake.exe' if os.name=='nt' else 'node_nav_bake')
    if not executable.is_file():
        raise ValueError('Build the node_nav_bake target to bake navigation geometry.')
    vertices, indices, offset = [], [], 0
    for item in scene['entities']:
        if not item.get('mesh') or item['id'] not in ids:
            continue
        mesh = read_geometry(root,item)
        mesh.apply_transform(world_transform(scene,item))
        vertices.append(mesh.vertices)
        indices.append(mesh.faces+offset)
        offset += len(mesh.vertices)
    if not indices:
        raise ValueError('Select at least one static triangle mesh.')
    if offset>1_000_000 or sum(len(batch) for batch in indices)>1_000_000:
        raise ValueError('Select up to one million triangles and vertices per bake.')
    with tempfile.TemporaryDirectory() as directory:
        source, output = (Path(directory)/file for file in ('triangles.json','polygons.json'))
        source.write_text(json.dumps(dict(settings,vertices=np.concatenate(vertices).ravel().tolist(),
                              indices=np.concatenate(indices).ravel().tolist()),allow_nan=False),'utf-8')
        # Use a Unicode-capable working directory and ASCII relative filenames in the C++ tool.
        result=subprocess.run([executable,source.name,output.name],cwd=directory,capture_output=True,
                              text=True,timeout=120,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if result.returncode:
            raise ValueError(result.stderr.strip() or 'Navigation bake failed.')
        return json.loads(output.read_text('utf-8'))


class NavMeshDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.setWindowTitle('Bake navigation mesh')
        self.resize(530,540)
        self.after = None
        layout=QVBoxLayout(self)
        self.selection=QCheckBox('Bake only selected meshes')
        layout.addWidget(self.selection)
        self.selection.setEnabled(bool(window.selected_entity_ids()))
        form=QFormLayout()
        layout.addLayout(form)
        self.fields={}
        for key,title,value,low,high in [('radius','Agent radius',.3,.025,10),('height','Agent height',1.8,.1,20),
            ('climb','Maximum step height',.35,0,10),('slope','Maximum slope (degrees)',45,0,88),
            ('cell','Voxel cell size',.15,.025,2)]:
            spin=QDoubleSpinBox()
            spin.setDecimals(3);spin.setRange(low,high);spin.setValue(value)
            form.addRow(title,spin)
            self.fields[key]=spin
        self.scene=QGraphicsScene(self)
        self.preview=QGraphicsView(self.scene)
        self.preview.setAccessibleName('Baked walkable polygons, top view')
        layout.addWidget(self.preview,1)
        self.info=QLabel()
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        buttons=QDialogButtonBox(QDialogButtonBox.Cancel|QDialogButtonBox.Ok)
        self.apply=buttons.button(QDialogButtonBox.Ok)
        self.apply.setText('Apply bake');self.apply.setEnabled(False)
        buttons.addButton('Bake preview',QDialogButtonBox.ActionRole).clicked.connect(self.preview_mesh)
        buttons.accepted.connect(self.accept);buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        for field in self.fields.values():
            field.valueChanged.connect(self.invalidate)
        self.selection.toggled.connect(self.invalidate)

    def invalidate(self,*_):
        self.after=None; self.apply.setEnabled(False); self.scene.clear()
        self.info.setText('Bake to preview these settings.')

    def preview_mesh(self):
        self.invalidate()
        window=self.window
        ids=set(window.selected_entity_ids()) if self.selection.isChecked() else {e['id'] for e in window.scene['entities']}
        try:
            data=bake(window.project_path.parent,window.scene,ids,**{k:f.value() for k,f in self.fields.items()})
        except (ValueError,OSError,subprocess.SubprocessError) as error:
            self.info.setText(str(error))
            return
        vertices=np.array(data['vertices']).reshape(-1,3)
        pen=QPen(QColor('#90dfc7'));pen.setCosmetic(True)
        for polygon in data['polygons']:
            self.scene.addPolygon(QPolygonF([QPointF(float(vertices[i,0]),-float(vertices[i,2])) for i in polygon]),
                                  pen,QBrush(QColor('#286e64')))
        self.preview.fitInView(self.scene.itemsBoundingRect(),Qt.KeepAspectRatio)
        self.after=deepcopy(window.scene)
        self.after.setdefault('features',{}).setdefault('gameplay',{})['navmesh']=data
        self.apply.setEnabled(True)
        self.info.setText(f"{len(data['polygons'])} walkable polygons · {len(vertices)} vertices")
