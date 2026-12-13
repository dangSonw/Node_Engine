"""Edit a profile directly in its JSON document, one undo step per gesture."""
import json
from bisect import bisect_left
from math import ceil, floor, log10

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPen, QPolygonF, QTextCursor
from PySide6.QtWidgets import QSizePolicy, QWidget

from editor.core.profile_mesh import points
from .theme import COLORS


class ProfileCanvas(QWidget):
    changed = Signal()

    def __init__(self, profile):
        super().__init__()
        self.profile = profile
        self.revolve = False
        self.vertices = []
        self.closed_explicitly = False
        self.selected = 0
        self.drag_start = None
        self.message = ''
        self.setMinimumSize(350, 230)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName('Profile vertices')
        self.setToolTip('Drag a vertex to move it. Double-click to insert. '
                        'Use ← / → to select and Delete to remove.')
        profile.textChanged.connect(self.read_profile)

    def read_profile(self):
        self.drag_start = None
        self.message = ''
        self.closed_explicitly = False
        try:
            self.vertices = points(json.loads(self.profile.toPlainText()), 2, 2 if self.revolve else 3)
            if not self.revolve and self.vertices[0] == self.vertices[-1]:
                self.closed_explicitly = True
                self.vertices.pop()
        except (ValueError, RecursionError) as error:
            self.message = str(error)
            self.vertices = []
        self.select(min(self.selected, max(0, len(self.vertices) - 1)))

    def select(self, index):
        self.selected = index
        self.changed.emit()
        self.update()

    def commit(self, vertices, index):
        if self.closed_explicitly:
            vertices.append(vertices[0])
        self.selected = index
        cursor = self.profile.textCursor()
        cursor.beginEditBlock()
        cursor.select(QTextCursor.Document)
        cursor.insertText(json.dumps(vertices))
        cursor.endEditBlock()
        self.setFocus()

    def can_add(self):
        return bool(self.vertices) and len(self.vertices) < (127 if self.closed_explicitly else 128)

    def can_remove(self):
        return len(self.vertices) > (2 if self.revolve else 3)

    def add_after(self):
        if not self.can_add():
            return
        index = self.selected + 1
        a = self.vertices[self.selected]
        if self.revolve and index == len(self.vertices):
            point = (a[0], min(10000, a[1] + (a[1] - self.vertices[-2][1]) / 2))
            if point == a:
                index -= 1
                b = self.vertices[index - 1]
                point = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        else:
            b = self.vertices[index % len(self.vertices)]
            point = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        self.insert(index, point)

    def insert(self, index, point):
        if point in self.vertices:
            return
        vertices = self.vertices.copy()
        vertices.insert(index, point)
        self.commit(vertices, index)

    def remove(self):
        if self.can_remove():
            vertices = self.vertices.copy()
            vertices.pop(self.selected)
            self.commit(vertices, min(self.selected, len(vertices) - 1))

    def transform(self):
        # Keep the origin visible and the scale uniform throughout the drag.
        xs, ys = zip((0, 0), *self.vertices)
        width = max(max(xs) - min(xs), 1e-6)
        height = max(max(ys) - min(ys), 1e-6)
        scale = min((self.width() - 96) / width, (self.height() - 80) / height)
        center = QPointF((max(xs) + min(xs)) / 2, -(max(ys) + min(ys)) / 2)
        return QPointF(self.width() / 2, self.height() / 2) - center * scale, scale

    def handles(self):
        origin, scale = self.transform()
        return [origin + QPointF(x, -y) * scale for x, y in self.vertices]

    def coordinate(self, pos):
        origin, scale = self.transform()
        delta = (pos - origin) / scale
        precision = max(3, ceil(log10(scale)) + 1)
        x = max(0 if self.revolve else -10000, min(10000, round(delta.x(), precision)))
        y = max(-10000, min(10000, round(-delta.y(), precision)))
        return x, y

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton or not self.vertices:
            return
        handles = self.handles()
        distances = [(handle - event.position()).manhattanLength() for handle in handles]
        if min(distances) <= 14:
            self.select(distances.index(min(distances)))
            self.drag_start = event.position()
            self.preview = self.vertices[self.selected]

    def mouseMoveEvent(self, event):
        if self.drag_start is None:
            return
        offset = event.position() - self.drag_start
        index = self.selected
        self.preview = self.vertices[index]
        if offset.manhattanLength() >= 2:
            point = self.coordinate(self.handles()[index] + offset)
            if point not in self.vertices and self.allowed_height(index, point[1]):
                self.preview = point
        self.changed.emit()
        self.update()

    def allowed_height(self, index, height):
        if not self.revolve:
            return True
        lower = self.vertices[index - 1][1] if index else -float('inf')
        upper = self.vertices[index + 1][1] if index + 1 < len(self.vertices) else float('inf')
        return lower < height < upper

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or self.drag_start is None:
            return
        self.mouseMoveEvent(event)
        self.drag_start = None
        if self.preview != self.vertices[self.selected]:
            vertices = self.vertices.copy()
            vertices[self.selected] = self.preview
            self.commit(vertices, self.selected)
        self.update()

    def mouseDoubleClickEvent(self, event):
        self.drag_start = None
        if event.button() != Qt.LeftButton or not self.can_add():
            return
        handles = self.handles()
        if any((handle - event.position()).manhattanLength() <= 14 for handle in handles):
            return
        point = self.coordinate(event.position())
        if self.revolve:
            heights = [height for _, height in self.vertices]
            if point[1] in heights:
                return
            index = bisect_left(heights, point[1])
        else:
            def distance(i):
                start, end = handles[i - 1], handles[i]
                edge = end - start
                delta = event.position() - start
                fraction = QPointF.dotProduct(delta, edge) / max(1e-12, QPointF.dotProduct(edge, edge))
                gap = delta - edge * min(1, max(0, fraction))
                return QPointF.dotProduct(gap, gap)

            index = min(range(len(handles)), key=distance) or len(handles)
        self.insert(index, point)

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.Undo):
            self.profile.undo()
        elif event.matches(QKeySequence.Redo):
            self.profile.redo()
        elif event.key() == Qt.Key_Delete:
            self.remove()
        elif self.vertices and event.key() in (Qt.Key_Left, Qt.Key_Right):
            step = 1 if event.key() == Qt.Key_Right else -1
            self.drag_start = None
            self.select((self.selected + step) % len(self.vertices))
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.fillRect(self.rect(), QColor(COLORS['canvas']))
            if not self.vertices:
                painter.setPen(QColor(COLORS['error']))
                painter.drawText(self.rect().adjusted(12, 12, -12, -12),
                                 Qt.AlignCenter | Qt.TextWordWrap, self.message)
                return
            origin, scale = self.transform()
            grid = 10 ** floor(log10(64 / scale)) * scale
            if grid < 16:
                grid *= 5
            elif grid < 32:
                grid *= 2
            painter.setPen(QColor(COLORS['panel']))
            for i in range(ceil(self.width() / grid)):
                x = round(origin.x() % grid + grid * i)
                painter.drawLine(x, 0, x, self.height())
            for i in range(ceil(self.height() / grid)):
                y = round(origin.y() % grid + grid * i)
                painter.drawLine(0, y, self.width(), y)
            painter.setPen(QColor(COLORS['muted']))
            x, y = round(origin.x()), round(origin.y())
            painter.drawLine(0, y, self.width(), y)
            painter.drawLine(x, 0, x, self.height())
            painter.drawText(x + 6, 16, 'Height (Y)' if self.revolve else 'Y')
            painter.drawText(self.width() - (48 if self.revolve else 16), y - 6,
                             'Radius' if self.revolve else 'X')
            painter.setRenderHint(QPainter.Antialiasing)
            handles = self.handles()
            if self.drag_start is not None:
                handles[self.selected] = origin + QPointF(self.preview[0], -self.preview[1]) * scale
            painter.setPen(QPen(QColor(COLORS['accent']), 2))
            if self.revolve:
                painter.drawPolyline(QPolygonF(handles))
            else:
                painter.setBrush(QColor(101, 215, 197, 36))
                painter.drawPolygon(QPolygonF(handles))
            for i, handle in enumerate(handles):
                selected = i == self.selected
                color = QColor('#ffca70' if selected else COLORS['text'])
                painter.setPen(QPen(QColor(COLORS['canvas']), 1.5))
                painter.setBrush(color)
                radius = 7 if selected else 5
                painter.drawEllipse(handle, radius, radius)
                painter.setPen(color)
                painter.drawText(handle + QPointF(8, -8), str(i + 1))
