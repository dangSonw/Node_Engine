"""Editor-only graph organization. Routes use stable domain endpoints."""
from copy import deepcopy
import math
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainterPath, QPen, QUndoCommand
from PySide6.QtWidgets import QInputDialog
from NodeGraphQt.qgraphics.pipe import PipeItem


def coordinates(point):
    return [point.x(), point.y()]


def read_layout(value):
    """Discard unrecognized optional view metadata in older or hand-edited graphs."""
    if not isinstance(value, dict):
        return {}
    def point(p):
        return isinstance(p, list) and len(p) == 2 and all(
            type(x) in (int, float) and abs(x) <= 1e12 for x in p)
    def address(a):
        return isinstance(a, list) and len(a) == 2 and all(isinstance(s, str) for s in a)
    marks = value.get('marks', [])
    routes = value.get('routes', [])
    marks = [m for m in marks if isinstance(m, dict) and m.get('kind') in ('Group', 'Comment', 'Bookmark')
             and isinstance(m.get('title'), str) and point(m.get('position')) and isinstance(m.get('nodes'), list)
             and all(isinstance(n, str) for n in m['nodes'])] if isinstance(marks, list) else []
    routes = [r for r in routes if isinstance(r, dict) and isinstance(r.get('ends'), list) and len(r['ends']) == 2
              and all(address(a) for a in r['ends']) and isinstance(r.get('points'), list) and r['points']
              and all(point(p) for p in r['points'])] if isinstance(routes, list) else []
    return {k:v for k,v in {'marks':marks, 'routes':routes}.items() if v}


class LayoutChange(QUndoCommand):
    def __init__(self, layout, data, title):
        super().__init__(title)
        self.layout = layout
        self.before = deepcopy(layout.data)
        self.after = data

    def undo(self):
        self.layout.restore(self.before)

    def redo(self):
        self.layout.restore(self.after)


class RoutedPipe(PipeItem):
    def paint(self, painter, option, widget):
        super().paint(painter, option, widget)
        layout = getattr(self.viewer(), 'organization', None)
        route = layout.route(self) if layout and self.input_port and self.output_port else None
        if route:
            painter.save()
            painter.setBrush(QColor('#162332'))
            painter.setPen(QPen(QColor('#a9c2da'), 1.5))
            for xy in route['points']:
                painter.drawEllipse(QPointF(*xy), 4, 4)
            painter.restore()

    def draw_path(self, start_port, end_port=None, cursor_pos=None):
        super().draw_path(start_port, end_port, cursor_pos)
        viewer = self.viewer()
        layout = getattr(viewer, 'organization', None)
        if not layout or not self.input_port or not self.output_port:
            return
        route = layout.route(self)
        if not route:
            return
        pins = [port.sceneBoundingRect().center() for port in (self.output_port, self.input_port)]
        path = QPainterPath(pins[0])
        for point in [QPointF(*xy) for xy in route['points']] + [pins[1]]:
            start = path.currentPosition()
            tangent = QPointF(min(95, abs(point.x()-start.x())*.45), 0)
            path.cubicTo(start+tangent, point-tangent, point)
        self.setPath(path)
        self._draw_direction_pointer()


class GraphLayout:
    def __init__(self, adapter):
        self.adapter = adapter
        self.graph = adapter.graph
        self.viewer = self.graph.viewer()
        self.viewer.organization = self
        self.data = {}

    def restore(self, data):
        self.data = deepcopy(data)
        for pipe in self.viewer.all_pipes():
            if isinstance(pipe, RoutedPipe):
                pipe.draw_path(pipe.input_port, pipe.output_port)
        self.viewer.viewport().update()

    def endpoints(self, pipe):
        def address(port):
            node = self.graph.get_node_by_id(port.node.id)
            return [node.get_property('stable_id'), port.name] if node else []
        return [address(pipe.output_port), address(pipe.input_port)]

    def route(self, pipe):
        if not self.data.get('routes'):
            return None
        ends = self.endpoints(pipe)
        return next((r for r in self.data['routes'] if r['ends'] == ends), None)

    def edit_bend(self, pipe, point, *, remove=False):
        ends = self.endpoints(pipe)
        data = deepcopy(self.data)
        routes = data.setdefault('routes', [])
        route = next((r for r in routes if r['ends'] == ends), None)
        if route is None:
            if remove:
                return
            route = {'ends': ends, 'points': []}
            routes.append(route)
        points = route['points']
        if remove:
            index = min(range(len(points)), key=lambda i: math.dist(points[i], coordinates(point)))
            points.pop(index)
            if not points:
                routes.remove(route)
        else:
            # Insert along the closest segment even for backwards-running wires.
            via = [pipe.output_port.sceneBoundingRect().center(), *map(lambda p: QPointF(*p), points),
                   pipe.input_port.sceneBoundingRect().center()]
            def distance(index):
                start, end = via[index:index+2]
                delta, offset = end-start, point-start
                t = max(0., min(1., QPointF.dotProduct(delta, offset)/max(1., QPointF.dotProduct(delta, delta))))
                return math.dist(coordinates(start+delta*t), coordinates(point))
            points.insert(min(range(len(via)-1), key=distance), coordinates(point))
        self.change(data, 'Edit wire route')

    def change(self, data, title):
        self.graph.undo_stack().push(LayoutChange(self, {k:v for k,v in data.items() if v}, title))

    def document(self, nodes, links):
        ids = {n['id'] for n in nodes}
        edges = [(link['from'], link['to']) for link in links]
        data = deepcopy(self.data)
        for entry in data.get('marks', []):
            entry['nodes'] = [nid for nid in entry['nodes'] if nid in ids]
        return {key: value for key, value in {
            'marks': [m for m in data.get('marks', []) if m['nodes'] or m['kind'] != 'Group'],
            'routes': [r for r in data.get('routes', []) if tuple(r['ends']) in edges],
        }.items() if value}

    def add_mark(self, kind, title=None):
        selected = self.graph.selected_nodes()
        if kind == 'Group' and not selected:
            self.adapter.diagnostic.emit('Select nodes to create a group.')
            return
        if title is None:
            title, ok = QInputDialog.getText(self.viewer, kind, 'Text' if kind == 'Comment' else 'Name')
            if not ok:
                return
        if not title.strip():
            return
        position = self.viewer.mapToScene(self.viewer.viewport().rect().center())
        data = deepcopy(self.data)
        data.setdefault('marks', []).append({'title': title.strip(), 'kind': kind,
            'nodes': [n.get_property('stable_id') for n in selected], 'position': coordinates(position)})
        self.change(data, 'Add '+kind.lower())

    def choose_mark(self, remove=False):
        marks = self.data.get('marks', [])
        if not marks:
            self.adapter.diagnostic.emit('Add a bookmark, comment or group first.')
            return
        labels = [f"{i+1}. {m['kind']} · {m['title']}" for i, m in enumerate(marks)]
        label, ok = QInputDialog.getItem(self.viewer, 'Graph locations', 'Location', labels, editable=False)
        if not ok:
            return
        index = labels.index(label)
        if remove:
            data = deepcopy(self.data)
            data['marks'].pop(index)
            self.change(data, 'Remove graph location')
        else:
            self.focus(marks[index])

    def members(self, mark):
        return [n for n in self.graph.all_nodes() if n.get_property('stable_id') in mark['nodes']]

    def focus(self, mark):
        nodes = self.members(mark)
        self.adapter.clear_selection()
        if nodes:
            for node in nodes:
                node.set_property('selected', True, push_undo=False)
            self.graph.fit_to_selection()
        else:
            self.viewer.centerOn(QPointF(*mark['position']))

    def draw(self, painter):
        painter.save()
        for mark in self.data.get('marks', []):
            if mark['kind'] == 'Bookmark':
                continue
            rect = QRectF()
            for node in self.members(mark):
                rect = rect.united(node.view.sceneBoundingRect())
            if rect.isEmpty():
                rect = QRectF(QPointF(*mark['position']), QPointF(*mark['position']))
            rect = rect.adjusted(-12, -34, 12, 10)
            width = painter.fontMetrics().horizontalAdvance(mark['title']) + 28
            rect.setWidth(max(rect.width(), width))
            accent = QColor('#729fc4' if mark['kind'] == 'Group' else '#d1ae71')
            painter.setPen(QPen(accent, 1))
            painter.setBrush(QColor(39, 52, 68, 100))
            painter.drawRoundedRect(rect, 5, 5)
            painter.drawText(rect.adjusted(10, 5, -6, -4), Qt.AlignLeft | Qt.AlignTop, mark['title'])
        painter.restore()

    def align(self, vertical=False):
        nodes = self.graph.selected_nodes()
        if len(nodes) < 2:
            self.adapter.diagnostic.emit('Select at least two nodes to align.')
            return
        axis = 0 if vertical else 1
        anchor = min(node.pos()[axis] for node in nodes)
        self.graph.begin_undo('Align nodes')
        try:
            for node in nodes:
                position = list(node.pos())
                position[axis] = anchor
                node.set_pos(*position)
        finally:
            self.graph.end_undo()
