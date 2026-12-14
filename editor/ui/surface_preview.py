"""Small CPU swatch for the Surface Shader Graph editor."""
import numpy as np
from PySide6.QtCore import QSize
from PySide6.QtGui import QImage, QImageReader

from editor.core import sprites
from editor.core.surface_graph import OPERATIONS

SIZE = 128


def sprite_image(root, sprite):
    image = QImageReader(str(sprites.texture_file(root, sprite)))
    image.setScaledSize(QSize(SIZE, SIZE))
    pixels = image.read().convertToFormat(QImage.Format_RGBA8888)
    if pixels.isNull():
        raise ValueError(image.errorString())
    rgba = np.frombuffer(pixels.constBits(), np.uint8).reshape(SIZE, SIZE, 4).astype(np.float32) / 255.
    rgb = rgba[:, :, :3]
    rgba[:, :, :3] = np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)
    return rgba


def smooth(t):
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def noise(coords):
    def lattice(x, y):
        n = x * np.uint32(1597334677) + y * np.uint32(3812015801)
        n = (n ^ (n >> 16)) * np.uint32(2246822519)
        return ((n ^ (n >> 13)) & 65535).astype(np.float32) / 65535

    coords = np.clip(coords, -1e7, 1e7)
    cell = np.floor(coords)
    x, y = cell.astype(np.int32).view(np.uint32).transpose(2, 0, 1)
    u, v = smooth(coords - cell).transpose(2, 0, 1)
    low = lattice(x, y) * (1-u) + lattice(x+1, y) * u
    high = lattice(x, y+1) * (1-u) + lattice(x+1, y+1) * u
    return (low * (1-v) + high * v)[:, :, None]


def sample(image, coords):
    xy = np.clip(coords[:, :, :2], 0, 1) * (SIZE-1)
    i, j = xy.astype(np.int32).transpose(2, 0, 1)
    i1, j1 = np.minimum(i+1, SIZE-1), np.minimum(j+1, SIZE-1)
    u, v = xy[:, :, :1] - i[:, :, None], xy[:, :, 1:] - j[:, :, None]
    low = image[j, i, :3] * (1-u) + image[j, i1, :3] * u
    high = image[j1, i, :3] * (1-u) + image[j1, i1, :3] * u
    return low * (1-v) + high * v


def render(program, seconds, base, detail, tint, material=None):
    """Use a front-facing hemisphere for the normal and a unit plane for world coordinates."""
    y, x = np.mgrid[:SIZE, :SIZE].astype(np.float32) / (SIZE-1)
    uv = np.stack((x, y, x*0), axis=2)
    plane = np.stack((x*2-1, 1-y*2, x*0), axis=2)
    normal = plane.copy()
    normal[:, :, 2] = np.sqrt(np.maximum(0, 1 - np.sum(plane**2, axis=2)))
    normal /= np.maximum(np.linalg.norm(normal, axis=2, keepdims=True), 1e-6)
    values = []
    for (code, a, b, c), literal in program['instructions']:
        op = OPERATIONS[code]
        val = np.array(literal[:3], dtype=np.float32)
        if op == 'Color':
            result = val
        elif op in ('UV', 'LocalUV'):
            result = uv
        elif op == 'Normal':
            result = normal * .5 + .5
        elif op == 'Texture':
            result = base[:, :, :3] * tint[:3]
        elif op == 'Add':
            result = values[a] + values[b]
        elif op == 'Multiply':
            result = values[a] * values[b]
        elif op in ('Mix', 'MaskMix'):
            mask = values[c][:, :, :1] if op == 'MaskMix' else val[0]
            result = values[a] + (values[b] - values[a]) * np.clip(mask, 0, 1)
        elif op == 'Checker':
            result = np.floor(values[a][:, :, :2] * val[0]).sum(axis=2, keepdims=True) % 2
        elif op == 'Sine':
            result = .5 + .5 * np.sin(values[a] * val[0])
        elif op == 'Time':
            result = seconds * val
        elif op == 'PanUV':
            result = values[a] + seconds * val
        elif op == 'Noise':
            result = noise(values[a][:, :, :2] * val[:2] + val[2])
        elif op == 'DistortUV':
            result = values[a] + (values[b] - .5) * val
        elif op in ('SampleBase', 'SampleDetail'):
            result = sample(base if op == 'SampleBase' else detail, values[a])
        elif op == 'Smoothstep':
            result = smooth((values[a] - val[0]) / (val[1] - val[0]))
        elif op == 'Fresnel':
            result = np.maximum(0, 1-normal[:, :, 2:]) ** max(.001, val[0])
        elif op == 'Saturate':
            result = np.clip(values[a], 0, 1)
        elif op == 'Subtract':
            result = values[a] - values[b]
        elif op == 'OneMinus':
            result = 1-values[a]
        elif op == 'WorldPosition':
            result = plane
        elif op == 'Dot':
            result = (values[a] * val).sum(axis=2, keepdims=True)
        elif op == 'ScaleUV':
            result = values[a] * val
        elif op == 'Repeat':
            result = np.mod(values[a], 1)
        else:
            raise ValueError(f'No preview for {op}')
        if not np.isfinite(result).all():
            raise ValueError(f'{op} exceeds the numeric range')
        values.append(np.broadcast_to(result, uv.shape))
    rgb = np.clip(values[program['output']], 0, 1)
    alpha = base[:, :, 3:] * tint[3]
    if 'opacity' in program:
        alpha *= np.clip(values[program['opacity']][:, :, :1], 0, 1)
    if material and material['alpha_mode'] == 'opaque':
        alpha.fill(1)
    if material and material['alpha_mode'] == 'mask':
        alpha = (alpha >= material['alpha_cutoff']).astype(np.float32)
    grid = ((np.floor(x*12) + np.floor(y*12)) % 2)[:, :, None] * .08 + .13
    rgb = rgb * alpha + grid * (1-alpha)
    rgb = np.ascontiguousarray((rgb**(1/2.2)*255).astype(np.uint8))
    return QImage(rgb.data, SIZE, SIZE, SIZE*3, QImage.Format_RGB888).copy()
