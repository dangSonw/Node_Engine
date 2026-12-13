"""Layered vector sprite editing for the project Asset Inspector."""
from collections import deque
from dataclasses import replace

from PySide6.QtCore import QPointF, QSignalBlocker, Qt
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPen, QPixmap, QPolygonF, QShortcut
from PySide6.QtWidgets import (
    QColorDialog, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from editor.core import vector_art as art
from editor.core.scene import entity_text


MOVE = 'Move selected'


class VectorCanvas(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.setAccessibleName('Vector canvas')
        self.setFixedSize(448, 448)
        self.setCursor(Qt.CrossCursor)
        self.setMouseTracking(True)
        self.checker = QPixmap(20, 20)
        self.checker.fill(QColor('#e2e5e9'))
        with QPainter(self.checker) as painter:
            for offset in (0, 10):
                painter.fillRect(offset, offset, 10, 10, QColor('#c5cbd2'))
        self.cancel()

    def cancel(self):
        self.points = []
        self.preview = None
        self.update()

    def paintEvent(self, event):
        editor = self.editor
        with QPainter(self) as painter:
            painter.drawTiledPixmap(self.rect(), self.checker)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.scale(self.width() / art.CANVAS, self.height() / art.CANVAS)
            selected = None
            for index, layer in enumerate(editor.layers):
                if not layer.visible:
                    continue
                for number, shape in enumerate(layer.shapes):
                    if index == editor.current and editor.tool.currentText() == MOVE and number == editor.selected:
                        selected = shape = self.preview or shape
                    art.paint_shape(painter, shape)
                if index == editor.current and self.preview and editor.tool.currentText() != MOVE:
                    art.paint_shape(painter, self.preview)
            if selected:
                bounds = QPolygonF([QPointF(x, y) for x, y in selected.points]).boundingRect()
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor('#087be5'), 1.5, Qt.DashLine))
                painter.drawRect(bounds.adjusted(-4, -4, 4, 4))

    def position(self, event):
        def coord(n):
            return max(0, min(art.CANVAS, round(n * art.CANVAS / self.width())))
        return coord(event.position().x()), coord(event.position().y())

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton:
            self.cancel()
            self.editor.refresh_buttons()
            return
        if event.button() != Qt.LeftButton or not self.editor.layer.visible:
            return
        point = self.position(event)
        if self.editor.tool.currentText() == 'Polygon':
            if len(self.points) < art.MAX_POINTS and (not self.points or point != self.points[-1]):
                self.points.append(point)
        else:
            self.points = [point]
        self.editor.refresh_buttons()

    def mouseMoveEvent(self, event):
        if not self.points:
            return
        point = self.position(event)
        tool = self.editor.tool.currentText()
        if tool == MOVE:
            if self.editor.selected < 0:
                return
            shape = self.editor.layer.shapes[self.editor.selected]
            x, y = zip(*shape.points)
            dx = max(-min(x), min(art.CANVAS - max(x), point[0] - self.points[0][0]))
            dy = max(-min(y), min(art.CANVAS - max(y), point[1] - self.points[0][1]))
            self.preview = replace(shape, points=tuple((a + dx, b + dy) for a, b in shape.points))
        else:
            if tool == 'Freehand':
                if self.points[-1] != point and len(self.points) < art.MAX_POINTS:
                    self.points.append(point)
                points = self.points
            else:
                points = [*self.points, point]
            self.preview = art.Shape(tool, tuple(points), **self.editor.style_values())
        self.update()

    def mouseReleaseEvent(self, event):
        if not self.points or event.button() != Qt.LeftButton:
            return
        tool = self.editor.tool.currentText()
        if tool == 'Polygon':
            return
        self.mouseMoveEvent(event)
        shape = self.preview
        self.cancel()
        self.editor.refresh_buttons()
        if tool == MOVE:
            if shape:
                self.editor.replace_selected(shape)
        elif shape and len(shape.points) > 1:
            (x, y), (a, b) = shape.points[0], shape.points[-1]
            if tool == 'Freehand' or (x != a and y != b):
                self.editor.append_shape(shape)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton and self.editor.tool.currentText() == 'Polygon':
            self.mousePressEvent(event)
            self.finish_polygon()

    def finish_polygon(self):
        if len(self.points) >= 3:
            shape = art.Shape('Polygon', tuple(self.points), **self.editor.style_values())
            self.cancel()
            self.editor.append_shape(shape)


class VectorArtDialog(QDialog):
    def __init__(self, window, source=None, parent=None):
        super().__init__(parent or window)
        self.setWindowTitle('Edit Vector Art' if source else 'Draw Vector Art')
        self.root = window.project_path.parent
        self.scene = window.scene
        self.source = source
        drawing = art.load(self.root, source) if source else art.Drawing()
        self.layers = drawing.layers
        self.current = len(self.layers) - 1
        self.selected = len(self.layer.shapes) - 1
        self.history = deque(maxlen=64)
        self.future = []
        self.fill = '#ff2868ee'
        self.stroke = '#ff172036'
        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        layout.addLayout(header)
        self.name = QLineEdit(drawing.name)
        self.name.setAccessibleName('Sprite name')
        self.name.textChanged.connect(self.refresh_buttons)
        header.addWidget(QLabel('Name'))
        header.addWidget(self.name)
        self.size_box = QComboBox()
        self.size_box.setAccessibleName('PNG size')
        for size in art.SIZES:
            self.size_box.addItem(f'{size} × {size}', size)
        self.size_box.setCurrentIndex(self.size_box.findData(drawing.size))
        header.addWidget(QLabel('PNG'))
        header.addWidget(self.size_box)
        tools = QHBoxLayout()
        layout.addLayout(tools)
        self.tool = QComboBox()
        self.tool.setAccessibleName('Vector tool')
        self.tool.addItems([*art.TOOLS, MOVE])
        self.tool.currentTextChanged.connect(self.choose_tool)
        tools.addWidget(self.tool)
        self.fill_button = self.button(tools, 'Fill…', lambda: self.choose_color('fill'))
        self.stroke_button = self.button(tools, 'Stroke…', lambda: self.choose_color('stroke'))
        self.width_box = QSpinBox()
        self.width_box.setRange(0, 64)
        self.width_box.setValue(4)
        self.width_box.setAccessibleName('Stroke width')
        self.width_box.setKeyboardTracking(False)
        self.width_box.valueChanged.connect(self.style_changed)
        tools.addWidget(QLabel('Width'))
        tools.addWidget(self.width_box)
        tools.addStretch()
        self.undo = self.button(tools, 'Undo', self.undo_action)
        self.redo = self.button(tools, 'Redo', self.redo_action)
        QShortcut(QKeySequence(QKeySequence.Undo), self, activated=self.undo_action)
        QShortcut(QKeySequence(QKeySequence.Redo), self, activated=self.redo_action)
        body = QHBoxLayout()
        layout.addLayout(body)
        self.canvas = VectorCanvas(self)
        body.addWidget(self.canvas)
        side = QVBoxLayout()
        body.addLayout(side)
        side.addWidget(QLabel('Layers · double-click to rename'))
        self.list = QListWidget()
        self.list.setAccessibleName('Vector layers')
        self.list.currentRowChanged.connect(self.select_layer)
        self.list.itemChanged.connect(self.change_layer)
        side.addWidget(self.list)
        order = QHBoxLayout()
        side.addLayout(order)
        self.add_layer = self.button(order, 'Add', self.insert_layer)
        self.up = self.button(order, 'Up', lambda: self.move_layer(1))
        self.down = self.button(order, 'Down', lambda: self.move_layer(-1))
        self.remove = self.button(order, 'Remove', self.remove_layer)
        side.addWidget(QLabel('Shape to move or restyle'))
        self.shapes = QComboBox()
        self.shapes.setAccessibleName('Selected shape')
        self.shapes.activated.connect(self.select_shape)
        side.addWidget(self.shapes)
        self.delete = self.button(side, 'Delete Shape', self.delete_shape)
        self.finish = self.button(side, 'Finish Polygon', self.canvas.finish_polygon)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setMinimumHeight(60)
        side.addWidget(self.hint)
        self.error = QLabel()
        self.error.setTextFormat(Qt.PlainText)
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.save_button = buttons.button(QDialogButtonBox.Save)
        self.save_button.setText('Save Changes' if source else 'Add Sprite')
        self.save_button.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        if source:
            self.tool.setCurrentText(MOVE)
        self.refresh()

    @staticmethod
    def button(layout, text, slot):
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.clicked.connect(slot)
        layout.addWidget(button)
        return button

    @property
    def layer(self):
        return self.layers[self.current]

    def snapshot(self):
        return self.layers, self.current, self.selected

    def commit(self, layers, current, selected, *, rebuild=True):
        layers = tuple(layers)
        if self.layers != layers:
            self.history.append(self.snapshot())
            self.future.clear()
            self.layers, self.current, self.selected = layers, current, selected
        if rebuild:
            self.refresh()
        else:
            self.canvas.cancel()
            self.refresh_buttons()

    def undo_action(self):
        if self.canvas.points:
            self.refresh()
        elif self.history:
            self.future.append(self.snapshot())
            self.layers, self.current, self.selected = self.history.pop()
            self.refresh()

    def redo_action(self):
        if self.future:
            self.history.append(self.snapshot())
            self.layers, self.current, self.selected = self.future.pop()
            self.refresh()

    def insert_layer(self):
        layers = list(self.layers)
        layers.insert(self.current + 1, art.Layer(f'Layer {len(layers) + 1}'))
        self.commit(layers, self.current + 1, -1)

    def move_layer(self, step):
        layers = list(self.layers)
        target = self.current + step
        layers.insert(target, layers.pop(self.current))
        self.commit(layers, target, self.selected)

    def remove_layer(self):
        layers = list(self.layers)
        layers.pop(self.current)
        current = min(self.current, len(layers) - 1)
        self.commit(layers, current, len(layers[current].shapes) - 1)

    def select_layer(self, row):
        if row >= 0:
            self.current = len(self.layers) - 1 - row
            self.selected = len(self.layer.shapes) - 1
            self.refresh_shapes()

    def change_layer(self, item):
        layers = list(self.layers)
        index = len(layers) - 1 - self.list.row(item)
        name = item.text().strip()
        self.error.clear()
        if not entity_text(name, 128):
            with QSignalBlocker(self.list):
                item.setText(layers[index].name)
            self.error.setText('Enter a layer name of up to 128 UTF-8 bytes.')
            return
        with QSignalBlocker(self.list):
            item.setText(name)
        layers[index] = replace(layers[index], name=name, visible=item.checkState() == Qt.Checked)
        # Keep the live item intact during Qt's checkbox and rename callbacks.
        self.commit(layers, self.current, self.selected, rebuild=False)

    def set_shapes(self, shapes, selected):
        layers = list(self.layers)
        layers[self.current] = replace(self.layer, shapes=tuple(shapes))
        self.commit(layers, self.current, selected)

    def append_shape(self, shape):
        shapes = [s for layer in self.layers for s in layer.shapes]
        if (len(shapes) >= art.MAX_SHAPES or
                sum(len(s.points) for s in shapes) + len(shape.points) > art.MAX_POINTS):
            self.refresh_buttons()
            self.error.setText('Drawing limit reached (4,096 shapes or 65,536 points).')
            return
        self.set_shapes((*self.layer.shapes, shape), len(self.layer.shapes))

    def replace_selected(self, shape):
        shapes = list(self.layer.shapes)
        shapes[self.selected] = shape
        self.set_shapes(shapes, self.selected)

    def delete_shape(self):
        shapes = list(self.layer.shapes)
        shapes.pop(self.selected)
        self.set_shapes(shapes, min(self.selected, len(shapes) - 1))

    def select_shape(self, index):
        self.selected = index
        self.tool.setCurrentText(MOVE)
        self.choose_tool()

    def choose_tool(self):
        self.canvas.cancel()
        tool = self.tool.currentText()
        kind = tool
        with QSignalBlocker(self.width_box):
            if tool == MOVE and self.selected >= 0:
                shape = self.layer.shapes[self.selected]
                kind = shape.kind
                self.stroke, self.fill = shape.stroke, shape.fill
                self.width_box.setMinimum(0)
                self.width_box.setValue(shape.width)
            self.width_box.setMinimum(1 if kind == 'Freehand' else 0)
        self.fill_button.setEnabled(kind != 'Freehand')
        self.finish.setVisible(tool == 'Polygon')
        self.update_icons()
        self.refresh_buttons()

    def style_values(self):
        return dict(fill=self.fill, stroke=self.stroke, width=self.width_box.value())

    def choose_color(self, key):
        color = QColorDialog.getColor(QColor(getattr(self, key)), self, key.title(),
                                      QColorDialog.ShowAlphaChannel)
        if color.isValid():
            setattr(self, key, color.name(QColor.HexArgb))
            self.style_changed()

    def update_icons(self):
        for button, color in ((self.fill_button, self.fill), (self.stroke_button, self.stroke)):
            pixmap = QPixmap(16, 16)
            pixmap.fill(QColor(color))
            button.setIcon(QIcon(pixmap))

    def style_changed(self):
        self.update_icons()
        if self.tool.currentText() == MOVE and self.selected >= 0:
            self.replace_selected(replace(self.layer.shapes[self.selected], **self.style_values()))

    def refresh(self):
        self.error.clear()
        with QSignalBlocker(self.list):
            self.list.clear()
            for layer in reversed(self.layers):
                item = QListWidgetItem(layer.name, self.list)
                item.setFlags(item.flags() | Qt.ItemIsEditable)
                item.setCheckState(Qt.Checked if layer.visible else Qt.Unchecked)
            self.list.setCurrentRow(len(self.layers) - 1 - self.current)
        self.refresh_shapes()

    def refresh_shapes(self):
        self.shapes.clear()
        for index, shape in enumerate(self.layer.shapes, 1):
            self.shapes.addItem(f'{index} · {shape.kind}')
        self.shapes.setCurrentIndex(self.selected)
        self.choose_tool()

    def refresh_buttons(self):
        tool = self.tool.currentText()
        if not self.layer.visible:
            hint = 'Show this layer to draw on it.'
        elif tool == 'Polygon':
            hint = 'Click vertices, then double-click to close. Right-click to cancel.'
        elif tool == MOVE:
            hint = 'Choose a shape, then drag to move it or change its colors and width.'
        else:
            hint = 'Drag to draw. Choose a shape in the list to move or restyle it.'
        self.hint.setText(hint)
        self.finish.setEnabled(len(self.canvas.points) >= 3)
        self.add_layer.setEnabled(len(self.layers) < art.MAX_LAYERS)
        self.up.setEnabled(self.current < len(self.layers) - 1)
        self.down.setEnabled(self.current > 0)
        self.remove.setEnabled(len(self.layers) > 1)
        self.delete.setEnabled(self.selected >= 0)
        self.undo.setEnabled(bool(self.history or self.canvas.points))
        self.redo.setEnabled(bool(self.future and not self.canvas.points))
        self.save_button.setEnabled(not self.canvas.points and entity_text(self.name.text().strip(), 512)
                                    and any(layer.visible and layer.shapes for layer in self.layers))

    def accept(self):
        if not self.save_button.isEnabled():
            return
        drawing = art.Drawing(self.name.text().strip(), self.size_box.currentData(), self.layers)
        try:
            self.result_scene, self.saved_source = art.save(self.root, self.scene, drawing, self.source)
        except (ValueError, OSError) as error:
            self.error.setText(str(error))
            return
        super().accept()
