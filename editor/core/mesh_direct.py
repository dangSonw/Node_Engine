"""Edit static NodeEngine triangle meshes without changing their source files."""
from contextlib import ExitStack
from copy import deepcopy
from hashlib import file_digest, sha256
from pathlib import Path
import json
import struct
import tempfile

import numpy as np

from .animation_clips import _buffer
from .assets import _commit_replacement, model_document
from .projects import project_child
from .scene import asset_path


def _geometry(path, doc):
    # The editor only changes the tightly packed streams emitted by mesh_document
    # and the built-in cube. Keep their UV/color streams and material verbatim.
    if (doc['asset'].get('generator') not in ('NodeEngine', 'Node_Engine snake template')
            or any(doc.get(key) for key in ('animations', 'skins', 'images', 'textures', 'extensionsUsed'))
            or len(doc['nodes']) != 1 or doc['nodes'][0].get('mesh') != 0
            or set(doc['nodes'][0]) - {'mesh', 'name'} or len(doc['meshes']) != 1
            or len(doc['meshes'][0]['primitives']) != 1 or len(doc['buffers']) != 1):
        raise ValueError('Choose a static NodeEngine primitive or baked mesh with a single surface.')
    primitive = doc['meshes'][0]['primitives'][0]
    attrs = primitive['attributes']
    if (primitive.get('mode', 4) != 4 or primitive.get('targets')
            or set(attrs) - {'POSITION', 'NORMAL', 'TEXCOORD_0', 'COLOR_0'}):
        raise ValueError('Expected a static triangle mesh.')
    buffer = doc['buffers'][0]
    size = buffer['byteLength']
    uri = buffer.get('uri', '')
    if not (uri.startswith('data:') or not uri and path.suffix.lower() == '.glb'):
        raise ValueError('Select an embedded mesh.')
    if type(size) is not int or not 0 < size <= 32 * 1024 * 1024:
        raise ValueError('Mesh buffer must fit in 32 MiB.')
    with ExitStack() as files:
        stream, start = _buffer(path, buffer, files)
        stream.seek(start)
        data = bytearray(stream.read(size))

    fields = []

    def read(index, kind):
        if type(index) is not int or index < 0:
            raise ValueError('Invalid mesh accessor.')
        source = doc['accessors'][index]
        view_index = source['bufferView']
        if type(view_index) is not int or view_index < 0:
            raise ValueError('Invalid mesh view.')
        view = doc['bufferViews'][view_index]
        count = source['count']
        offset = view.get('byteOffset', 0)
        components = {'VEC3': 3, 'VEC2': 2, 'SCALAR': 1}[kind]
        types = {5123: '<u2', 5125: '<u4'} if kind == 'SCALAR' else {5126: '<f4'}
        dtype = np.dtype(types[source['componentType']])
        if (source['type'] != kind or source.get('normalized') or 'sparse' in source
                or source.get('byteOffset', 0) or view['buffer'] != 0 or 'byteStride' in view
                or type(count) is not int or count <= 0 or type(offset) is not int or offset < 0
                or offset % dtype.itemsize or view['byteLength'] != count * components * dtype.itemsize
                or offset + view['byteLength'] > size):
            raise ValueError('Expected packed NodeEngine geometry data.')
        end = offset + view['byteLength']
        if any(offset < stop and begin < end for begin, stop in fields):
            raise ValueError('Mesh data streams overlap.')
        fields.append((offset, end))
        return np.ndarray((count, components), dtype=dtype, buffer=data, offset=offset)

    vertices = read(attrs['POSITION'], 'VEC3')
    normals = read(attrs['NORMAL'], 'VEC3')
    indices = read(primitive['indices'], 'SCALAR')
    if (len(vertices) > 100_000 or len(indices) > 600_000 or len(indices) % 3
            or indices.max() >= len(vertices) or not np.isfinite(vertices).all()
            or len(normals) != len(vertices) or not np.isfinite(normals).all()):
        raise ValueError('Use finite geometry with at most 100,000 vertices and 200,000 triangles.')
    for key, kind in (('TEXCOORD_0', 'VEC2'), ('COLOR_0', 'VEC3')):
        if key in attrs:
            values = read(attrs[key], kind)
            if len(values) != len(vertices) or not np.isfinite(values).all():
                raise ValueError('Invalid vertex attribute.')
    return data, vertices, normals, indices.reshape(-1, 3)


def open_mesh(root, relative):
    path = project_child(root, asset_path(relative))
    if not path.is_file():
        raise ValueError('Select an existing static mesh.')
    try:
        return DirectMesh(path)
    except (AttributeError, IndexError, KeyError, OverflowError, RecursionError, TypeError, struct.error) as error:
        raise ValueError('Expected a static NodeEngine triangle mesh.') from error


class DirectMesh:
    def __init__(self, path):
        self.path = path
        self.doc = model_document(path)
        with path.open('rb') as stream:
            self.digest = file_digest(stream, 'sha256').digest()
        self.data, self.vertices, self.normals, self.indices = _geometry(path, self.doc)
        self.attributes = self.doc['meshes'][0]['primitives'][0]['attributes']
        self.position = self.doc['accessors'][self.attributes['POSITION']]
        # The two ends of a parametric ring can differ by roundoff near zero.
        # Move coincident cap/UV/normal copies together, without merging indices.
        positions = self.vertices.astype(np.float64).round(12)
        _, first, self.groups = np.unique(positions, axis=0, return_index=True, return_inverse=True)
        self.points = self.vertices[first].copy()
        self.original = self.points.copy()
        self.faces = self.groups[self.indices]
        pairs = np.concatenate([self.faces[:, [i, (i + 1) % 3]] for i in range(3)])
        self.edges = np.unique(np.sort(pairs, axis=1), axis=0)
        self.elements = {'Vertex': np.arange(len(first))[:, None], 'Edge': self.edges, 'Face': self.faces}
        self._validate(self.points)

    def _validate(self, points):
        if not np.isfinite(points).all() or np.abs(points).max() > 1e6:
            raise ValueError('Use finite local coordinates within ±1,000,000.')
        a, b, c = points[self.faces].astype(np.float64).transpose(1, 0, 2)
        area = np.cross(b - a, c - a)
        if (np.linalg.norm(area, axis=1) < 1e-9).any():
            raise ValueError('The edit would collapse a triangle. Choose a different offset.')
        return area

    def translated(self, selection, offset):
        """Validate a move in float32 before recording it as an undo command."""
        candidate = self.points.copy()
        candidate[selection] += offset
        self._validate(candidate)
        return candidate[selection]

    def _update_normals(self, target, changed, area):
        # Shared UV seams need all incident triangles, including unchanged ones.
        # Keep distinct source normals at hard edges, such as a cylinder cap.
        touched = changed[self.faces].any(axis=1)
        nearby = np.zeros(len(self.points), dtype=bool)
        nearby[self.faces[touched]] = True
        copies = np.flatnonzero(nearby[self.groups])
        original = self.normals[copies].astype(np.float64).round(12)
        keys = np.column_stack((self.groups[copies], original))
        unique, groups = np.unique(keys, axis=0, return_inverse=True)
        by_vertex = np.full(len(self.vertices), -1, dtype=np.intp)
        by_vertex[copies] = groups
        affected = np.zeros(len(unique), dtype=bool)
        affected[by_vertex[self.indices[touched]]] = True
        normals = np.zeros((len(unique), 3), dtype=np.float64)
        for column in self.indices.T:
            group = by_vertex[column]
            included = group >= 0
            np.add.at(normals, group[included], area[included])
        lengths = np.linalg.norm(normals, axis=1)
        write = (affected & (lengths > 0))[groups]
        selected = groups[write]
        target[copies[write]] = normals[selected] / lengths[selected, None]

    def _glb(self):
        area = self._validate(self.points)
        changed = np.any(self.points != self.original, axis=1)
        if not changed.any():
            raise ValueError('Move a vertex, edge or face before saving.')
        # A failed save must be retryable after Undo. Patch a copy of the two
        # streams and keep the original normals everywhere outside the edit.
        doc = deepcopy(self.doc)
        doc['asset'] = {'version': '2.0', 'generator': 'NodeEngine'}
        doc['buffers'] = [{'byteLength': len(self.data)}]
        binary = bytearray(self.data)
        binary.extend(bytes(-len(binary) % 4))

        def stream(key):
            index = doc['accessors'][self.attributes[key]]['bufferView']
            start = doc['bufferViews'][index].get('byteOffset', 0)
            return np.ndarray(self.vertices.shape, dtype='<f4', buffer=binary, offset=start)

        mask = changed[self.groups]
        vertices = stream('POSITION')
        vertices[mask] = self.points[self.groups[mask]]
        position = doc['accessors'][self.attributes['POSITION']]
        position.update(min=vertices.min(axis=0).tolist(), max=vertices.max(axis=0).tolist())
        self._update_normals(stream('NORMAL'), changed, area)
        encoded = json.dumps(doc, separators=(',', ':'), allow_nan=False).encode()
        encoded += b' ' * (-len(encoded) % 4)
        header = struct.pack('<4sIII4s', b'glTF', 2, 28 + len(encoded) + len(binary), len(encoded), b'JSON')
        return header + encoded + struct.pack('<I4s', len(binary), b'BIN\0') + binary

    def save(self, root):
        with self.path.open('rb') as stream:
            if file_digest(stream, 'sha256').digest() != self.digest:
                raise ValueError('The source mesh changed. Reopen the editor.')
        content = self._glb()
        relative = f'assets/procedural/edited-{sha256(content).hexdigest()[:16]}.glb'
        target = Path(root).resolve() / relative
        if target.resolve() != target:
            raise ValueError('Choose a project with a local procedural asset directory.')
        if target.exists():
            if target.stat().st_size != len(content) or target.read_bytes() != content:
                raise ValueError(f'Generated mesh has been modified: {relative}')
            return relative
        with tempfile.TemporaryDirectory(dir=root, prefix='.mesh-') as directory:
            staged = Path(directory) / 'mesh.glb'
            staged.write_bytes(content)
            _commit_replacement({target: staged}, root, create_only=True)
        return relative
