from copy import deepcopy

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from editor.core.surface_graph import OPERATIONS, compile_surface, default_graph


class SurfaceGraphDialog(QDialog):
    """Named ports remain editable while the graph is temporarily disconnected."""
    def __init__(self, window):
        super().__init__(window)
        self.scene = window.scene
        current = self.scene.get('features', {}).get('3d', {}).get('shader_graph', {})
        self.setWindowTitle('Surface Shader Graph')
        self.resize(750, 420)
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        self.operation = QComboBox()
        self.operation.addItems(OPERATIONS)
        add, remove = QPushButton('Add node'), QPushButton('Remove node')
        for widget in (self.operation, add, remove):
            row.addWidget(widget)
        row.addStretch()
        row.addWidget(QLabel('Surface output'))
        self.output = QComboBox()
        self.output.setEditable(True)
        row.addWidget(self.output)
        layout.addLayout(row)
        body = QHBoxLayout()
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(['Node ID', 'Operation', 'Input A', 'Input B', 'Value (RGB)'])
        body.addWidget(self.table, 1)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        body.addWidget(self.preview)
        layout.addLayout(body)
        self.status = QLabel()
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        layout.addWidget(buttons)
        self.apply_button = buttons.button(QDialogButtonBox.Ok)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        if current and current.get('version') != 1:
            self.table.setEnabled(False)
            self.status.setText('This legacy graph has no surface operation definitions.')
            self.apply_button.setEnabled(False)
            add.setEnabled(False)
            remove.setEnabled(False)
            return
        initial = current or default_graph()
        for n in initial['nodes']:
            self.add_row(n)
        self.output.addItems([n['id'] for n in initial['nodes']])
        self.output.setCurrentText(initial['output'])
        self.table.itemChanged.connect(self.refresh)
        self.output.currentTextChanged.connect(self.refresh)
        add.clicked.connect(self.new_node)
        remove.clicked.connect(self.remove_node)
        self.refresh()

    def add_row(self, node):
        row = self.table.rowCount()
        self.table.insertRow(row)
        inputs = node.get('inputs', []) + ['', '']
        for col, value in enumerate([node['id'], node['op'], *inputs[:2], ', '.join(map(str,node['value']))]):
            self.table.setItem(row, col, QTableWidgetItem(value))

    def new_node(self):
        ids = {self.table.item(i,0).text() for i in range(self.table.rowCount())}
        suffix = 1
        while f'n{suffix}' in ids:
            suffix += 1
        name = f'n{suffix}'
        self.table.blockSignals(True)
        self.add_row({'id': name, 'op': self.operation.currentText(), 'value': [1, 1, 1]})
        self.table.blockSignals(False)
        self.output.addItem(name)
        self.refresh()

    def remove_node(self):
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)
            self.refresh()

    def graph(self):
        nodes, edges = [], []
        for row in range(self.table.rowCount()):
            name, op, a, b, text = [self.table.item(row,col).text().strip() for col in range(5)]
            try:
                value = [float(v.strip()) for v in text.split(',')]
            except ValueError as e:
                raise ValueError(f'{name}: enter three numeric values') from e
            inputs = [i for i in (a,b) if i]
            nodes.append({'id': name, 'op': op, 'inputs': inputs, 'value': value})
            edges.extend([[i,name] for i in inputs])
        return {'version': 1, 'nodes': nodes, 'edges': edges, 'output': self.output.currentText()}

    def refresh(self):
        try:
            program = compile_surface(self.graph())
        except ValueError as e:
            self.status.setText(str(e))
            self.preview.clear()
            self.apply_button.setEnabled(False)
            return
        y, x = np.mgrid[0:128,0:128]/127
        uv = np.stack((x,y,x*0),axis=2)
        normal = np.stack((x*2-1,1-y*2,np.sqrt(np.maximum(0,1-(x*2-1)**2-(1-y*2)**2))),axis=2)
        normal /= np.maximum(np.linalg.norm(normal,axis=2,keepdims=True),1e-6)
        values = []
        for (code,a,b,_), literal in program['instructions']:
            val = np.array(literal[:3])
            if code == 0: result = np.broadcast_to(val,uv.shape)
            elif code == 1: result = uv
            elif code == 2: result = normal*.5+.5
            elif code == 3: result = np.ones_like(uv)
            elif code == 4: result = values[a] + values[b]
            elif code == 5: result = values[a] * values[b]
            elif code == 6: result = values[a]+(values[b]-values[a])*np.clip(val[0],0,1)
            elif code == 7:
                cell = np.floor(values[a][...,:2]*val[0]).sum(axis=2)%2
                result = np.repeat(cell[:,:,None],3,axis=2)
            else: result = .5+.5*np.sin(values[a]*val[0])
            values.append(result)
        rgb = np.ascontiguousarray((np.clip(values[program['output']],0,1)**(1/2.2)*255).astype(np.uint8))
        self.preview.setPixmap(QPixmap.fromImage(QImage(rgb.data,128,128,384,QImage.Format_RGB888).copy()))
        self.status.setText(f"{len(values)} nodes · material preview uses a white base texture")
        self.apply_button.setEnabled(True)

    def result_scene(self):
        scene = deepcopy(self.scene)
        scene.setdefault('features', {}).setdefault('3d', {})['shader_graph'] = self.graph()
        return scene
