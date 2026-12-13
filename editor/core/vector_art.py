"""Editable sprite drawings. Each revision pairs a vector source with a runtime PNG."""
from contextlib import ExitStack
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re
from uuid import uuid4

from PySide6.QtCore import QBuffer, QIODevice, QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF

from . import sprites
from .scene import entity_text


CANVAS = 512
SIZES = (128, 256, 512, 1024, 2048)
TOOLS = ('Rectangle', 'Ellipse', 'Polygon', 'Freehand')
MAX_LAYERS = 64
MAX_POINTS = 65536
MAX_SHAPES = 4096
SOURCE_SUFFIX = '.vector.json'


@dataclass(frozen=True)
class Shape:
    kind: str
    points: tuple[tuple[int, int], ...]
    fill: str
    stroke: str
    width: int


@dataclass(frozen=True)
class Layer:
    name: str
    visible: bool = True
    shapes: tuple[Shape, ...] = ()


@dataclass(frozen=True)
class Drawing:
    name: str = 'Vector sprite'
    size: int = CANVAS
    layers: tuple[Layer, ...] = (Layer('Layer 1'),)


def paint_shape(painter, shape):
    points = QPolygonF([QPointF(x, y) for x, y in shape.points])
    painter.setBrush(Qt.NoBrush if shape.kind == 'Freehand' else QColor(shape.fill))
    painter.setPen(QPen(QColor(shape.stroke), shape.width, Qt.SolidLine,
                        Qt.RoundCap, Qt.RoundJoin) if shape.width else Qt.NoPen)
    if shape.kind == 'Rectangle':
        painter.drawRect(points.boundingRect())
    elif shape.kind == 'Ellipse':
        painter.drawEllipse(points.boundingRect())
    elif shape.kind == 'Polygon':
        painter.drawPolygon(points)
    else:
        painter.drawPolyline(points)


def render(drawing):
    image = QImage(drawing.size, drawing.size, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    with QPainter(image) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.scale(drawing.size / CANVAS, drawing.size / CANVAS)
        for layer in drawing.layers:
            if layer.visible:
                for shape in layer.shapes:
                    paint_shape(painter, shape)
    return image


def _parse_shape(value):
    if not isinstance(value, dict) or value.keys() != {'kind', 'points', 'fill', 'stroke', 'width'}:
        raise ValueError('Invalid vector shape fields')
    kind, points, width = value['kind'], value['points'], value['width']
    if (kind not in TOOLS or not isinstance(points, list) or len(points) < 2
            or (kind in ('Rectangle', 'Ellipse') and len(points) != 2)
            or (kind == 'Polygon' and len(points) < 3)):
        raise ValueError('Invalid vector geometry')
    for point in points:
        if (not isinstance(point, list) or len(point) != 2 or
                any(type(n) is not int or not 0 <= n <= CANVAS for n in point)):
            raise ValueError('Invalid vector coordinates')
    minimum = 1 if kind == 'Freehand' else 0
    if type(width) is not int or not minimum <= width <= 64:
        raise ValueError('Invalid stroke width')
    for color in (value['fill'], value['stroke']):
        if not isinstance(color, str) or not re.fullmatch(r'#[0-9a-fA-F]{8}', color):
            raise ValueError('Expected #AARRGGBB colors')
    return Shape(kind, tuple(map(tuple, points)), value['fill'], value['stroke'], width)


def load(root, relative):
    root = Path(root).resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root / 'assets') or not path.name.endswith(SOURCE_SUFFIX):
        raise ValueError('Choose a .vector.json source inside project assets')
    if path.stat().st_size > 4 * 1024 * 1024:
        raise ValueError('Vector source exceeds 4 MiB')
    try:
        data = json.loads(path.read_text('utf-8'))
    except RecursionError as error:
        raise ValueError('Invalid vector source nesting') from error
    return _parse_drawing(data)


def _parse_drawing(data):
    if (not isinstance(data, dict) or data.keys() != {'version', 'name', 'size', 'layers'}
            or type(data['version']) is not int or data['version'] != 1
            or not entity_text(data['name'], 512) or type(data['size']) is not int
            or data['size'] not in SIZES or not isinstance(data['layers'], list)
            or not 1 <= len(data['layers']) <= MAX_LAYERS):
        raise ValueError('Invalid or unsupported vector source')
    layers = []
    point_count = shape_count = 0
    for layer in data['layers']:
        if (not isinstance(layer, dict) or layer.keys() != {'name', 'visible', 'shapes'}
                or not entity_text(layer['name'], 128) or type(layer['visible']) is not bool
                or not isinstance(layer['shapes'], list)):
            raise ValueError('Invalid vector layer')
        shape_count += len(layer['shapes'])
        if shape_count > MAX_SHAPES:
            raise ValueError('Too many vector shapes')
        shapes = tuple(_parse_shape(value) for value in layer['shapes'])
        point_count += sum(len(shape.points) for shape in shapes)
        if point_count > MAX_POINTS:
            raise ValueError('Too many vector points')
        layers.append(Layer(layer['name'], layer['visible'], shapes))
    return Drawing(data['name'], data['size'], tuple(layers))


def save(root, scene, drawing, source=None):
    """Revise an unambiguous sprite in this scene or add a new sprite for a loose source."""
    relative = f'assets/sprites/{uuid4().hex}'
    texture = relative + '.png'
    encoded = json.dumps(dict(version=1, **asdict(drawing)), ensure_ascii=False).encode('utf-8')
    _parse_drawing(json.loads(encoded))
    previous = source.removesuffix(SOURCE_SUFFIX) + '.png' if source else None
    matches = [asset for asset in sprites.scene_assets(scene) if asset['texture'] == previous]
    if len(matches) == 1:
        asset = dict(matches[0], texture=texture, name=drawing.name)
    else:
        asset = dict(sprites.new_asset(texture, drawing.name), filter='linear')
    after = sprites.put_asset(scene, asset)
    root = Path(root).resolve()
    directory = (root / 'assets/sprites').resolve()
    if not directory.is_relative_to(root / 'assets'):
        raise ValueError('Vector destination escapes project assets directory')
    directory.mkdir(parents=True, exist_ok=True)
    buffer = QBuffer()
    if not buffer.open(QIODevice.WriteOnly) or not render(drawing).save(buffer, 'PNG'):
        raise OSError('Cannot encode vector sprite PNG')
    with ExitStack() as rollback:
        for path, content in ((root / (relative + SOURCE_SUFFIX), encoded), (root / texture, buffer.data())):
            with path.open('xb') as output:
                rollback.callback(path.unlink, missing_ok=True)
                output.write(content)
        sprites.texture_file(root, asset)
        rollback.pop_all()
    return after, relative + SOURCE_SUFFIX
