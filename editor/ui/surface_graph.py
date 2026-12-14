from copy import deepcopy
import json
from pathlib import Path

import numpy as np
from PySide6.QtCore import QIODevice, QSaveFile, QSignalBlocker, QTimer, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFileDialog, QHBoxLayout, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from editor.core import materials, sprites
from editor.core.surface_graph import LIMIT, OPERATIONS, compile_surface, default_graph
from .surface_preview import SIZE, render, sprite_image


DEFAULTS = {
    'PanUV': [.1, 0, 0], 'Noise': [8, 8, 0], 'DistortUV': [.04, .04, 0],
    'Smoothstep': [.3, .7, 0], 'Mix': [.5, 0, 0], 'Dot': [.2126, .7152, .0722],
    'Fresnel': [3, 0, 0], 'Checker': [8, 0, 0], 'Sine': [6.283, 0, 0]
}
HINTS = {
    'PanUV': 'A + seconds × XYZ',
    'ScaleUV': 'Multiply A by XYZ',
    'Noise': 'A coordinates · XY frequency · Z offset',
    'DistortUV': 'A coordinates + (B − 0.5) × XYZ',
    'SampleBase': 'Sample the original texture at A · LocalUV stays inside one sprite frame',
    'SampleDetail': 'Sample the detail sprite at A',
    'MaskMix': 'Mix A and B using the red channel of C',
    'Mix': 'Mix A and B using X',
    'Smoothstep': 'Smooth A between X and Y',
    'Time': 'Game seconds × XYZ',
    'Fresnel': 'Rim intensity · X exponent',
    'Dot': 'Sum of A × XYZ'
}


def template(name):
    graph = default_graph()
    if name == 'Base texture':
        return graph

    def add(node_id, op, *inputs, value=None):
        graph['nodes'].append(dict(id=node_id, op=op, inputs=list(inputs),
                                   value=value or DEFAULTS.get(op, [1, 1, 1])))
        graph['edges'].extend([source, node_id] for source in inputs)
        graph['output'] = node_id

    add('uv', 'LocalUV')
    add('drift', 'PanUV', 'uv', value=[.025, .015, 0])
    if name == 'Drifting fog':
        add('field', 'Noise', 'drift', value=[5, 3, 0])
        add('veil', 'Smoothstep', 'field')
        add('mist', 'Color', value=[.42, .57, .62])
        add('fog', 'MaskMix', 'base', 'mist', 'veil')
        graph['opacity'] = 'veil'
    elif name == 'Water reflection':
        add('waves', 'Noise', 'drift', value=[4, 95, .2])
        add('flipped', 'ScaleUV', 'uv', value=[1, -1, 0])
        add('offset', 'Color', value=[0, 1, 0])
        add('mirror', 'Add', 'flipped', 'offset')
        add('ripple', 'DistortUV', 'mirror', 'waves', value=[.04, .025, 0])
        add('reflection', 'SampleDetail', 'ripple')
        add('water', 'Mix', 'base', 'reflection', value=[.38, 0, 0])
    return graph


class SurfaceGraphDialog(QDialog):
    """Named ports remain editable while the graph is temporarily disconnected."""
    def __init__(self, window):
        super().__init__(window)
        self.scene = window.scene
        self.root = window.project_path.parent if window.project_path else Path.cwd()
        self.images = {}
        self.sprites = {a['id']: a for a in sprites.scene_assets(self.scene)}
        self.materials = {a['id']: a for a in materials.scene_assets(self.scene)}
        current = self.scene.get('features', {}).get('3d', {}).get('shader_graph', {})
        self.setWindowTitle('Surface Shader Graph')
        self.resize(990, 490)
        layout = QVBoxLayout(self)
        self.status = QLabel()
        self.status.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.apply_button = buttons.button(QDialogButtonBox.Ok)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        if current and current.get('version') != 1:
            self.status.setText('This legacy graph has no surface operation definitions.')
            self.apply_button.setEnabled(False)
            layout.addWidget(self.status)
            layout.addWidget(buttons)
            return

        bindings = QHBoxLayout()
        self.material = QComboBox()
        self.material.addItem('All surfaces', '')
        for asset in self.materials.values():
            self.material.addItem(asset['name'], asset['id'])
        self.detail = QComboBox()
        self.detail.addItem('None', '')
        for asset in self.sprites.values():
            if asset['rows'] == asset['columns'] == 1:
                self.detail.addItem(asset['name'], asset['id'])
        self.wind = QCheckBox('Vertex wind')
        self.wind.setToolTip('Bend vertices above local Y = 0 using the scene wind settings.')
        for label, widget in [('Material', self.material), ('Detail sprite', self.detail)]:
            bindings.addWidget(QLabel(label))
            bindings.addWidget(widget, 1)
        bindings.addWidget(self.wind)
        layout.addLayout(bindings)

        row = QHBoxLayout()
        self.operation = QComboBox()
        self.operation.addItems(OPERATIONS)
        add, remove = QPushButton('Add node'), QPushButton('Remove node')
        for widget in (self.operation, add, remove):
            row.addWidget(widget)
        self.output = QComboBox()
        self.opacity = QComboBox()
        for label, widget in [('RGB', self.output), ('Alpha mask', self.opacity)]:
            row.addWidget(QLabel(label))
            widget.setEditable(True)
            row.addWidget(widget, 1)
        layout.addLayout(row)
        body = QHBoxLayout()
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(['Node ID', 'Operation', 'Input A', 'Input B', 'Value (XYZ)', 'Input C'])
        self.table.setColumnWidth(4, 145)
        body.addWidget(self.table, 1)
        swatch = QVBoxLayout()
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(SIZE, SIZE)
        self.seconds = QDoubleSpinBox()
        self.seconds.setRange(0., 3600.)
        self.seconds.setSingleStep(.1)
        self.seconds.setSuffix(' s')
        self.animate = QCheckBox('Animate preview')
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.advance)
        self.animate.toggled.connect(lambda enabled: self.timer.start() if enabled else self.timer.stop())
        swatch.addWidget(self.preview)
        swatch.addWidget(self.seconds)
        swatch.addWidget(self.animate)
        swatch.addStretch()
        body.addLayout(swatch)
        layout.addLayout(body)
        self.hint = QLabel()
        layout.addWidget(self.hint)
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        self.templates = QComboBox()
        self.templates.addItems(['Base texture', 'Drifting fog', 'Water reflection'])
        actions.addWidget(self.templates)
        for label, fn in [('Replace nodes', self.replace_nodes), ('Import…', self.import_graph), ('Export…', self.export_graph)]:
            button = QPushButton(label)
            button.clicked.connect(fn)
            actions.addWidget(button)
        actions.addStretch()
        actions.addWidget(buttons)
        layout.addLayout(actions)
        self.table.itemChanged.connect(self.refresh)
        self.table.currentCellChanged.connect(self.show_hint)
        self.operation.currentTextChanged.connect(self.show_hint)
        for combo in (self.material, self.detail):
            combo.currentIndexChanged.connect(self.refresh)
        self.output.editTextChanged.connect(self.refresh)
        self.opacity.editTextChanged.connect(self.refresh)
        self.wind.toggled.connect(self.refresh)
        self.seconds.valueChanged.connect(self.refresh)
        add.clicked.connect(self.new_node)
        remove.clicked.connect(self.remove_node)
        self.load_graph(current or default_graph())
        self.show_hint()

    def show_hint(self, *args):
        op = self.operation.currentText()
        if self.sender() != self.operation and self.table.currentRow() >= 0:
            op = self.table.item(self.table.currentRow(), 1).text()
        self.hint.setText(HINTS.get(op, 'Enter node IDs in input columns. Alpha mask multiplies the original alpha.'))

    def load_graph(self, graph):
        with QSignalBlocker(self.table), QSignalBlocker(self.material), QSignalBlocker(self.detail), QSignalBlocker(self.wind):
            self.table.setRowCount(0)
            for node in graph['nodes']:
                self.add_row(node)
            for key, combo in [('material', self.material), ('detail_sprite', self.detail)]:
                asset_id = graph.get(key, '')
                if combo.findData(asset_id) == -1:
                    combo.addItem(f'Missing · {asset_id}', asset_id)
                combo.setCurrentIndex(combo.findData(asset_id))
            self.wind.setChecked(graph.get('vertex_wind', False))
        self.sync_outputs(graph['output'], graph.get('opacity', ''))
        self.refresh()

    def sync_outputs(self, output, opacity):
        ids = [self.table.item(row, 0).text().strip() for row in range(self.table.rowCount())]
        for combo, value in [(self.output, output), (self.opacity, opacity)]:
            with QSignalBlocker(combo):
                combo.clear()
                if combo == self.opacity:
                    combo.addItem('')
                combo.addItems(ids)
                combo.setCurrentText(value)

    def add_row(self, node):
        row = self.table.rowCount()
        self.table.insertRow(row)
        inputs = node.get('inputs', []) + ['', '', '']
        value = ', '.join(map(str, node.get('value', [1, 1, 1])))
        for col, item in enumerate([node['id'], node['op'], *inputs[:2], value, inputs[2]]):
            self.table.setItem(row, col, QTableWidgetItem(item))

    def new_node(self):
        ids = {self.table.item(i,0).text() for i in range(self.table.rowCount())}
        suffix = 1
        while f'n{suffix}' in ids:
            suffix += 1
        name = f'n{suffix}'
        op = self.operation.currentText()
        with QSignalBlocker(self.table):
            self.add_row({'id': name, 'op': op, 'value': DEFAULTS.get(op, [1, 1, 1])})
        self.table.setCurrentCell(self.table.rowCount()-1, 2)
        self.sync_outputs(self.output.currentText(), self.opacity.currentText())
        self.refresh()

    def remove_node(self):
        row = self.table.currentRow()
        if row >= 0:
            with QSignalBlocker(self.table):
                self.table.removeRow(row)
            self.sync_outputs(self.output.currentText(), self.opacity.currentText())
            self.refresh()

    def graph(self):
        nodes, edges = [], []
        for row in range(self.table.rowCount()):
            name, op, a, b, text, c = [self.table.item(row,col).text().strip() for col in range(6)]
            try:
                value = [float(v.strip()) for v in text.split(',')]
            except ValueError as e:
                raise ValueError(f'{name}: enter three numeric values') from e
            inputs = [i for i in (a,b,c) if i]
            if [a,b,c][:len(inputs)] != inputs:
                raise ValueError(f'{name}: fill inputs in order from A to C')
            nodes.append({'id': name, 'op': op, 'inputs': inputs, 'value': value})
            edges.extend([[i,name] for i in inputs])
        graph = {'version': 1, 'nodes': nodes, 'edges': edges, 'output': self.output.currentText()}
        if self.opacity.currentText():
            graph['opacity'] = self.opacity.currentText()
        if self.material.currentData():
            graph['material'] = self.material.currentData()
        if self.detail.currentData():
            graph['detail_sprite'] = self.detail.currentData()
        if self.wind.isChecked():
            graph['vertex_wind'] = True
        return graph

    def advance(self):
        self.seconds.setValue((self.seconds.value() + .1) % self.seconds.maximum())

    def image(self, sprite_id):
        if sprite_id not in self.images:
            self.images[sprite_id] = sprite_image(self.root, self.sprites[sprite_id])
        return self.images[sprite_id]

    def refresh(self, item=None):
        if isinstance(item, QTableWidgetItem):
            if item.column() == 0:
                self.sync_outputs(self.output.currentText(), self.opacity.currentText())
            self.show_hint()
        try:
            program = compile_surface(self.graph())
            mid = self.material.currentData()
            if mid and mid not in self.materials:
                raise ValueError('Choose a replacement for the missing material')
            detail_id = self.detail.currentData()
            if detail_id:
                detail_asset = self.sprites.get(detail_id)
                if not detail_asset or detail_asset['rows'] * detail_asset['columns'] != 1:
                    raise ValueError('Choose a replacement single-frame detail sprite')
            tint = np.ones(4, dtype=np.float32)
            sid = None
            asset = self.materials.get(mid)
            if mid:
                tint[:3], tint[3] = asset['color'], asset['opacity']
                sid = next((e['sprite']['asset'] for e in self.scene['entities']
                            if (e.get('material') or {}).get('asset') == mid and e.get('sprite')), None)
            sprite = self.sprites.get(sid)
            if sprite and sprite['rows'] == sprite['columns'] == 1:
                base = self.image(sid)
                label = sprite['name']
            else:
                base = np.ones((SIZE, SIZE, 4), dtype=np.float32)
                label = 'white base'
            detail = self.image(detail_id) if detail_id else None
            with np.errstate(over='ignore', invalid='ignore'):
                image = render(program, self.seconds.value(), base, detail, tint, asset)
        except (ValueError, OSError) as error:
            self.status.setText(str(error))
            self.preview.clear()
            self.apply_button.setEnabled(False)
            return
        self.preview.setPixmap(QPixmap.fromImage(image))
        if 'opacity' in program and asset and asset['alpha_mode'] == 'opaque':
            label += ' · Opaque ignores alpha. Use Blend or Mask in Materials.'
        self.status.setText(f"{len(program['instructions'])} active nodes · {self.table.rowCount()}/{LIMIT} authored · {label}")
        self.apply_button.setEnabled(True)

    def replace_nodes(self):
        graph = template(self.templates.currentText())
        if self.material.currentData():
            graph['material'] = self.material.currentData()
        if self.detail.currentData():
            graph['detail_sprite'] = self.detail.currentData()
        if self.wind.isChecked():
            graph['vertex_wind'] = True
        self.load_graph(graph)

    def import_graph(self):
        filename, _ = QFileDialog.getOpenFileName(self, 'Import surface graph', str(self.root), 'Surface graph (*.json)')
        if not filename:
            return
        try:
            graph = json.loads(Path(filename).read_text('utf-8-sig'))
            compile_surface(graph)
            if graph.get('version') != 1:
                raise ValueError('Unsupported surface graph version')
            self.load_graph(graph)
        except (ValueError, OSError) as error:
            self.status.setText(str(error))

    def export_graph(self):
        if not self.apply_button.isEnabled():
            return
        filename, _ = QFileDialog.getSaveFileName(self, 'Export surface graph', str(self.root/'surface.json'), 'Surface graph (*.json)')
        if not filename:
            return
        data = json.dumps(self.graph(), ensure_ascii=False, indent=2).encode('utf-8')
        target = QSaveFile(filename)
        if not target.open(QIODevice.WriteOnly) or target.write(data) != len(data) or not target.commit():
            self.status.setText(target.errorString())

    def result_scene(self):
        scene = deepcopy(self.scene)
        scene.setdefault('features', {}).setdefault('3d', {})['shader_graph'] = self.graph()
        return scene
