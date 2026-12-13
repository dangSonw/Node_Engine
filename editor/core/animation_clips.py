"""Read native clip names and end times without decoding meshes, images or poses."""
import base64
from contextlib import ExitStack
from dataclasses import dataclass
from io import BytesIO
import struct

from .assets import model_document, model_resource_paths
from .projects import project_child
from .scene import asset_path, finite_number


@dataclass(frozen=True)
class Clip:
    name: str
    duration: float
    model: str


def clip_names(doc):
    # Match the native glTF loader's fallback and duplicate names.
    clips = doc.get('animations', [])
    if not isinstance(clips, list) or len(clips) > 256:
        raise ValueError('Expected at most 256 glTF animations')
    names = set()
    for index, clip in enumerate(clips, 1):
        if not isinstance(clip, dict) or not isinstance(clip.get('name', ''), str):
            raise ValueError('Invalid glTF animation')
        base = clip.get('name') or f'Animation {index}'
        name = base
        suffix = 2
        while name in names:
            name = f'{base} ({suffix})'
            suffix += 1
        names.add(name)
        yield name


def _entry(entries, index):
    if type(index) is not int or not 0 <= index < len(entries) or not isinstance(entries[index], dict):
        raise ValueError('Invalid animation index')
    return entries[index]


def _buffer(path, buffer, files):
    uri = buffer.get('uri', '')
    if uri.startswith('data:'):
        header, separator, encoded = uri.partition(',')
        if not separator or not header.endswith(';base64'):
            raise ValueError('Expected a base64 animation buffer')
        stream = files.enter_context(BytesIO(base64.b64decode(encoded, validate=True)))
        start = 0
    elif uri:
        external = next(model_resource_paths(path, {'buffers': [buffer]}))
        stream = files.enter_context(external.open('rb'))
        start = 0
    else:
        stream = files.enter_context(path.open('rb'))
        stream.seek(12)
        json_size, = struct.unpack('<I', stream.read(4))
        stream.seek(20 + json_size)
        size, kind = struct.unpack('<I4s', stream.read(8))
        if kind != b'BIN\x00' or size < buffer['byteLength']:
            raise ValueError('Missing animation binary chunk')
        start = stream.tell()
    if stream.seek(0, 2) < start + buffer['byteLength']:
        raise ValueError('Truncated animation buffer')
    return stream, start


def check_buffers(doc):
    if len(doc['buffers']) > 256 or sum(b['byteLength'] for b in doc['buffers']) > 128 * 1024 * 1024:
        raise ValueError('Animation buffer limit exceeded')


def key_samples(path, doc, buffers, files, source, count, fmt, *, last_only=False):
    view = _entry(doc['bufferViews'], source['bufferView'])
    index = view['buffer']
    buffer = _entry(doc['buffers'], index)
    size = struct.calcsize(fmt)
    stride = view.get('byteStride', size)
    start = view.get('byteOffset', 0)
    offset = source.get('byteOffset', 0)
    if (not 1 <= count <= 1_000_000 or stride < size or min(start, offset) < 0 or
            offset + (count - 1) * stride + size > view['byteLength'] or
            start + view['byteLength'] > buffer['byteLength']):
        raise ValueError('Animation keys exceed their buffer')
    if index not in buffers:
        buffers[index] = _buffer(path, buffer, files)
    stream, base = buffers[index]
    position = base + start + offset
    if last_only:
        stream.seek(position + (count - 1) * stride)
        yield struct.unpack(fmt, stream.read(size))
        return
    # Time and value iterators share this file. Buffer dense ranges to avoid
    # seeking between two distant views for each key, especially cubic triplets.
    chunk = 65536 // size if stride == size else 1
    for key in range(0, count, chunk):
        stream.seek(position + key * stride)
        length = min(chunk, count - key) * size
        data = stream.read(length)
        if len(data) != length:
            raise ValueError('Truncated animation keys')
        yield from struct.iter_unpack(fmt, data)


def model_clips(path, relative):
    doc = model_document(path)
    names = list(clip_names(doc))
    if not names:
        return []
    check_buffers(doc)
    buffers = {}

    def last_value(source, count, fmt):
        return next(key_samples(path, doc, buffers, files, source, count, fmt, last_only=True))[0]

    def end_time(index):
        # The native loader requires strictly increasing float32 key times.
        # Read the last sample, even when accessor.max is absent or stale.
        accessor = _entry(doc['accessors'], index)
        if accessor['type'] != 'SCALAR' or accessor['componentType'] != 5126 or accessor.get('normalized'):
            raise ValueError('Expected scalar float animation keys')
        count = accessor['count']
        if type(count) is not int or not 1 <= count <= 1_000_000:
            raise ValueError('Invalid animation key count')
        if 'sparse' in accessor:
            sparse = accessor['sparse']
            fmt = {5121: '<B', 5123: '<H', 5125: '<I'}[sparse['indices']['componentType']]
            last = last_value(sparse['indices'], sparse['count'], fmt)
            if last >= count:
                raise ValueError('Sparse key exceeds animation length')
            if last == count - 1:
                return last_value(sparse['values'], sparse['count'], '<f')
        return last_value(accessor, count, '<f') if 'bufferView' in accessor else 0.

    clips = []
    with ExitStack() as files:
        for name, animation in zip(names, doc['animations']):
            inputs = {_entry(animation['samplers'], channel['sampler'])['input']
                      for channel in animation['channels']}
            times = [end_time(index) for index in inputs]
            if not times or any(not finite_number(time) or time < 0 for time in times):
                raise ValueError('Invalid animation key time')
            clips.append(Clip(name, max(times), relative))
    return clips


def project_clips(root, models, cancelled):
    clips, errors = [], []
    for relative in models:
        if cancelled.is_set():
            break
        try:
            path = project_child(root, asset_path(relative))
            clips.extend(model_clips(path, relative))
        except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError,
                RecursionError, OverflowError, struct.error) as error:
            errors.append(f'{relative} — {error}')
    return clips, errors
