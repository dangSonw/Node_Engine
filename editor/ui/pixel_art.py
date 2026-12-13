"""Draw a sprite or revise a PNG atlas at its native pixel resolution."""
from collections import deque

import numpy as np
from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QIcon, QImage, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QColorDialog, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QScrollArea, QToolButton, QVBoxLayout, QWidget,
)

from editor.core.scene import entity_text


def pixel_bounds(a, b):
    """Include both endpoints even on reverse drags (QRect.normalized drops them)."""
    return QRect(min(a.x(), b.x()), min(a.y(), b.y()),
                 abs(a.x() - b.x()) + 1, abs(a.y() - b.y()) + 1)


def flood_fill(image, point, ink, frame):
    """Fill matching four-connected ARGB pixels, with one pending seed per run."""
    width, height = frame.width(), frame.height()
    pixels = np.frombuffer(image.bits(), np.uint32).reshape(image.height(), image.width())
    pixels = pixels[frame.top():frame.bottom()+1, frame.left():frame.right()+1]
    point = point - frame.topLeft()
    source = pixels[point.y(), point.x()]
    if source == ink.rgba():
        return QRect()
    matches = pixels == source
    if matches.all():
        pixels.fill(ink.rgba())
        return frame
    pending = [(point.x(), point.y())]
    bounds = QRect()
    while pending:
        x, y = pending.pop()
        if not matches[y, x]:
            continue
        row = matches[y].tobytes()
        start = row.rfind(b'\0', 0, x) + 1
        end = row.find(b'\0', x)
        if end < 0:
            end = width
        pixels[y, start:end] = ink.rgba()
        matches[y, start:end] = False
        bounds = bounds.united(QRect(start, y, end - start, 1))
        for adjacent in (y - 1, y + 1):
            if 0 <= adjacent < height:
                span = matches[adjacent, start:end]
                if span[0]:
                    pending.append((start, adjacent))
                for offset in np.flatnonzero(span[1:] & ~span[:-1]):
                    pending.append((start + 1 + int(offset), adjacent))
    return bounds.translated(frame.topLeft())


class PixelCanvas(QWidget):
    changed = Signal()
    sampled = Signal(QColor)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAccessibleName('Pixel canvas')
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.color = QColor('#2868ee')
        self.eraser = False
        self.tool = 'Pencil'
        self.history = deque()
        self.future = []
        self._last = None
        self.reset(16)

    def reset(self, size):
        image = QImage(size, size, QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.transparent)
        self.load(image)

    def load(self, image, columns=1, rows=1):
        self.image = image.convertToFormat(QImage.Format.Format_ARGB32)
        self.frame_width = self.image.width() // columns
        self.frame_height = self.image.height() // rows
        self.history.clear()
        self.future.clear()
        self._last = self._before = None
        self.zoom(max(1, 384 // max(image.width(), image.height())))
        self.changed.emit()

    def zoom(self, cell):
        self.cell = cell
        self.setFixedSize(self.image.size() * self.cell)
        half = max(3, self.cell // 2)
        checker = QPixmap(2 * half, 2 * half)
        checker.fill(QColor('#e2e5e9'))
        painter = QPainter(checker)
        shade = QColor('#c5cbd2')
        painter.fillRect(0, 0, half, half, shade)
        painter.fillRect(half, half, half, half, shade)
        painter.end()
        self.checker = QBrush(checker)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        area = event.rect()
        painter.fillRect(area, self.checker)
        painter.drawImage(self.rect(), self.image, self.image.rect())
        if self.cell >= 5:
            painter.setPen(QColor(0, 0, 0, 54))
            self._grid(painter, area, self.cell, self.cell)
        if self.frame_width < self.image.width() or self.frame_height < self.image.height():
            painter.setPen(QColor(38, 125, 241, 200))
            self._grid(painter, area, self.frame_width * self.cell, self.frame_height * self.cell)
        painter.end()

    def _grid(self, painter, area, step_x, step_y):
        for x in range(area.left() // step_x * step_x, area.right() + 1, step_x):
            painter.drawLine(x, area.top(), x, area.bottom())
        for y in range(area.top() // step_y * step_y, area.bottom() + 1, step_y):
            painter.drawLine(area.left(), y, area.right(), y)

    def _repaint_pixels(self, bounds):
        self.update(QRect(bounds.topLeft() * self.cell, bounds.size() * self.cell))

    def _pixel(self, event):
        pos = event.position()
        x = min(self.width() - 1, max(0, int(pos.x())))
        y = min(self.height() - 1, max(0, int(pos.y())))
        return QPoint(x // self.cell, y // self.cell)

    def mousePressEvent(self, event):
        if self._last is not None or event.button() not in (Qt.LeftButton, Qt.RightButton):
            return
        self._button = event.button()
        point = self._pixel(event)
        self._active = 'Eraser' if self.eraser or self._button == Qt.RightButton else self.tool
        if self._active == 'Pick color':
            self.sampled.emit(self.image.pixelColor(point))
            return
        ink = QColor('transparent') if self._active == 'Eraser' else self.color
        if self._active == 'Fill':
            frame = QRect(point.x() // self.frame_width * self.frame_width,
                          point.y() // self.frame_height * self.frame_height,
                          self.frame_width, self.frame_height)
            if self.image.pixel(point) != ink.rgba():
                before = self.image.copy(frame)
                bounds = flood_fill(self.image, point, ink, frame)
                patch = before if bounds == frame else before.copy(bounds.translated(-frame.topLeft()))
                self._record(bounds, patch)
            return
        # A solid Qt pen rounds semitransparent channels via premultiplication.
        # A one-pixel ARGB texture preserves the exact sampled color.
        swatch = QImage(1, 1, QImage.Format_ARGB32)
        swatch.fill(ink)
        self._pen = QPen(QBrush(swatch), 1)
        self._start = self._last = point
        self._bounds = QRect(point, point)
        self._start_color = self.image.pixel(point)
        self.image.setPixelColor(point, ink)
        self._repaint_pixels(self._bounds)

    def mouseMoveEvent(self, event):
        if self._last is None:
            return
        point = self._pixel(event)
        if point == self._last:
            return
        # Single-pixel clicks do not need a full-size before image.
        if self._before is None:
            self.image.setPixel(self._start, self._start_color)
            self._before = QImage(self.image)
        painter = QPainter(self.image)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.setPen(self._pen)
        if self._active in ('Pencil', 'Eraser'):
            dirty = pixel_bounds(self._last, point)
            painter.drawLine(self._last, point)
            self._bounds = self._bounds.united(dirty)
        else:
            # Restore the previous shape preview before drawing its new outline.
            painter.drawImage(self._bounds, self._before, self._bounds)
            current = pixel_bounds(self._start, point)
            dirty = self._bounds.united(current)
            self._bounds = current
            if self._active == 'Line' or current.width() == 1 or current.height() == 1:
                painter.drawLine(self._start, point)
            elif self._active == 'Rectangle':
                painter.drawRect(current.adjusted(0, 0, -1, -1))
            else:
                painter.drawEllipse(current.adjusted(0, 0, -1, -1))
        painter.end()
        self._last = point
        self._repaint_pixels(dirty)

    def mouseReleaseEvent(self, event):
        if self._last is None or event.button() != self._button:
            return
        self.mouseMoveEvent(event)
        self._last = None
        before, self._before = self._before, None
        if before is None:
            if self._start_color == self.image.pixel(self._start):
                return
            patch = QImage(1, 1, QImage.Format_ARGB32)
            patch.setPixel(0, 0, self._start_color)
        elif self.image != before:
            patch = before if self._bounds == before.rect() else before.copy(self._bounds)
        else:
            return
        self._record(self._bounds, patch)

    def _record(self, bounds, patch):
        # Keep a single patch per action. One oversized patch remains undoable.
        self.history.append((bounds, patch))
        used = sum(image.sizeInBytes() for _, image in self.history)
        while len(self.history) > 64 or (len(self.history) > 1 and used > 16 * 1024 * 1024):
            used -= self.history.popleft()[1].sizeInBytes()
        self.future.clear()
        self._repaint_pixels(bounds)
        self.changed.emit()

    def _swap_patch(self, source, destination):
        if not source or self._last is not None:
            return
        bounds, patch = source.pop()
        if bounds == self.image.rect():
            destination.append((bounds, self.image))
            self.image = patch
        else:
            destination.append((bounds, self.image.copy(bounds)))
            painter = QPainter(self.image)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            painter.drawImage(bounds, patch, patch.rect())
            painter.end()
        self._repaint_pixels(bounds)
        self.changed.emit()

    def undo(self):
        self._swap_patch(self.history, self.future)

    def redo(self):
        self._swap_patch(self.future, self.history)


class PixelArtDialog(QDialog):
    def __init__(self, parent=None, *, image=None, asset=None):
        super().__init__(parent)
        self.original = None
        self.setWindowTitle('Draw Pixel Art' if image is None else 'Edit Pixels — ' + asset['name'])
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        details = QHBoxLayout()
        self.canvas = PixelCanvas()
        if image is None:
            self.name = QLineEdit('Pixel sprite')
            self.name.setAccessibleName('Sprite name')
            self.name.selectAll()
            details.addWidget(QLabel('Name'))
            details.addWidget(self.name)
            self.resolution = QComboBox()
            self.resolution.setAccessibleName('Canvas size')
            self.resolution.setToolTip('Choose the size while the canvas is empty.')
            for size in (8, 16, 32, 64):
                self.resolution.addItem(f'{size} × {size}', size)
            self.resolution.setCurrentIndex(1)
            self.resolution.currentIndexChanged.connect(
                lambda: self.canvas.reset(self.resolution.currentData()))
            self.name.textChanged.connect(self.refresh)
            details.addWidget(self.resolution)
        else:
            self.canvas.load(image, asset['columns'], asset['rows'])
            self.original = QImage(self.canvas.image)
            details.addWidget(QLabel(f'{image.width()} × {image.height()} px'))
            details.addStretch()
            details.addWidget(QLabel('Zoom'))
            self.zoom = QComboBox()
            self.zoom.setAccessibleName('Canvas zoom')
            # Keep widget coordinates within Qt's raster paint range.
            for cell in sorted({1, 2, 4, 8, 12, 16, 24, 32, self.canvas.cell}):
                if max(image.width(), image.height()) * cell <= 32767:
                    self.zoom.addItem(f'{cell}×', cell)
            self.zoom.setCurrentIndex(self.zoom.findData(self.canvas.cell))
            self.zoom.currentIndexChanged.connect(lambda: self.canvas.zoom(self.zoom.currentData()))
            details.addWidget(self.zoom)
        layout.addLayout(details)

        if image is None:
            layout.addWidget(self.canvas, alignment=Qt.AlignmentFlag.AlignCenter)
        else:
            scroll = QScrollArea()
            scroll.setMinimumSize(410, 410)
            scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
            scroll.setWidget(self.canvas)
            layout.addWidget(scroll)
            note = QLabel('All uses of this sprite update together. Edits save to a new PNG.')
            note.setWordWrap(True)
            layout.addWidget(note)
        palette = QHBoxLayout()
        for hex_color in ('#172036', '#ffffff', '#e34055', '#ff963d', '#ffd956',
                          '#30bf76', '#2868ee', '#8c51d9'):
            button = QToolButton()
            button.setToolTip(hex_color)
            button.setAccessibleName('Paint ' + hex_color)
            button.setIcon(self.color_icon(QColor(hex_color)))
            button.clicked.connect(lambda checked, color=hex_color: self.select_color(QColor(color)))
            palette.addWidget(button)
        self.custom = QPushButton('Color…')
        self.custom.clicked.connect(self.choose_color)
        palette.addWidget(self.custom)
        layout.addLayout(palette)

        tools = QHBoxLayout()
        self.tool = QComboBox()
        self.tool.setAccessibleName('Drawing tool')
        self.tool.addItems(['Pencil', 'Line', 'Rectangle', 'Ellipse', 'Fill', 'Pick color'])
        self.tool.currentTextChanged.connect(self.choose_tool)
        self.canvas.sampled.connect(self.pick_color)
        tools.addWidget(self.tool)
        self.eraser = QPushButton('Eraser')
        self.eraser.setCheckable(True)
        self.eraser.toggled.connect(self.toggle_eraser)
        tools.addWidget(self.eraser)
        self.undo = QPushButton('Undo')
        self.redo = QPushButton('Redo')
        for button, action, key in (
            (self.undo, self.canvas.undo, QKeySequence.StandardKey.Undo),
            (self.redo, self.canvas.redo, QKeySequence.StandardKey.Redo),
        ):
            button.clicked.connect(action)
            QShortcut(QKeySequence(key), self, activated=action)
            tools.addWidget(button)
        layout.addLayout(tools)
        layout.addWidget(QLabel('Drag to paint. Right-drag to erase.'))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.add = buttons.button(QDialogButtonBox.Ok)
        self.add.setText('Add Sprite' if image is None else 'Save Changes')
        self.add.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.canvas.changed.connect(self.refresh)
        self.select_color(self.canvas.color)
        self.refresh()

    @staticmethod
    def color_icon(color):
        swatch = QPixmap(16, 16)
        swatch.fill(color)
        return QIcon(swatch)

    def select_color(self, color):
        if color.isValid():
            self.eraser.setChecked(False)
            self.canvas.color = color
            self.custom.setIcon(self.color_icon(color))

    def choose_color(self):
        self.select_color(QColorDialog.getColor(self.canvas.color, self, 'Paint Color',
                                                QColorDialog.ColorDialogOption.ShowAlphaChannel))

    def choose_tool(self, tool):
        self.eraser.setChecked(False)
        self.canvas.tool = tool

    def pick_color(self, color):
        self.select_color(color)
        self.tool.setCurrentText('Pencil')

    def toggle_eraser(self, enabled):
        self.canvas.eraser = enabled

    def refresh(self):
        self.undo.setEnabled(bool(self.canvas.history))
        self.redo.setEnabled(bool(self.canvas.future))
        image = self.canvas.image
        if self.original is not None:
            self.add.setEnabled(image != self.original)
            return
        visible = bool(np.frombuffer(image.constBits(), np.uint32).max() >= 0x01000000)
        self.resolution.setEnabled(not visible)
        self.add.setEnabled(visible and entity_text(self.name.text().strip(), 512))
