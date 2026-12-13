"""Read editable TRS tracks and import a new model with the authored animation."""
import base64
from contextlib import ExitStack, nullcontext
from dataclasses import dataclass
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import tempfile

from .animation_clips import _entry, check_buffers, clip_names, key_samples, model_clips
from .assets import _link_or_copy, import_model, model_dependencies, model_document
from .scene import entity_text

DEFAULTS = {'translation': (0, 0, 0), 'rotation': (0, 0, 0, 1), 'scale': (1, 1, 1)}
INTERPOLATIONS = ('LINEAR', 'STEP', 'CUBICSPLINE')
# Keep the editable table bounded even for baked motion capture assets.
MAX_EDIT_KEYS = 16384


def source_fingerprint(source, destination=None, *, max_bytes=None):
    """Hash model bytes, paths and dependencies, optionally staging the exact bytes read."""
    digest = sha256()
    total = 0
    for path in model_dependencies(source):
        size = path.stat().st_size
        total += size
        if max_bytes is not None and total > max_bytes:
            raise ValueError('Animation source and dependencies exceed 128 MiB')
        relative = path.relative_to(source.parent)
        digest.update(relative.as_posix().encode() + b'\0' + size.to_bytes(8))
        output = nullcontext()
        if destination is not None:
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            output = target.open('xb')
        with output as staged, path.open('rb') as stream:
            while chunk := stream.read(256 * 1024):
                digest.update(chunk)
                if staged is not None:
                    staged.write(chunk)
            if stream.tell() != size:
                raise ValueError('Model changed while reading. Reload the animation.')
    return digest.hexdigest()


@dataclass
class Track:
    interpolation: str
    # All rows begin with time and value. Cubic rows append incoming and outgoing slopes.
    keys: list


def _vectors_per_key(mode):
    if mode not in INTERPOLATIONS:
        raise ValueError('Choose LINEAR, STEP or CUBICSPLINE interpolation.')
    return 3 if mode == 'CUBICSPLINE' else 1


def key_width(prop, mode):
    return 1 + len(DEFAULTS[prop]) * _vectors_per_key(mode)


def editable_nodes(doc):
    nodes = doc.get('nodes', [])
    if not 1 <= len(nodes) <= 1024:
        raise ValueError('Animation requires between 1 and 1024 nodes.')
    targets = {index: node for index, node in enumerate(nodes) if 'matrix' not in node}
    if not targets:
        raise ValueError('This model only has matrix nodes. Export with TRS transforms to animate it.')
    return targets


def read_tracks(path, doc, index):
    check_buffers(doc)
    nodes = editable_nodes(doc)
    animation = _entry(doc['animations'], index)
    tracks, buffers = {}, {}
    total = 0
    with ExitStack() as files:
        def samples(accessor, kind, width):
            if (accessor['type'] != kind or accessor['componentType'] != 5126 or
                    accessor.get('normalized') or 'sparse' in accessor):
                raise ValueError('Editing requires dense float32 TRS tracks.')
            return key_samples(path, doc, buffers, files, accessor, accessor['count'], f'<{width}f')

        for channel in animation['channels']:
            target = channel['target']
            node, prop = target['node'], target['path']
            if node not in nodes or prop not in DEFAULTS or (node, prop) in tracks:
                raise ValueError('Expected a unique TRS track per node and property.')
            sampler = _entry(animation['samplers'], channel['sampler'])
            mode = sampler.get('interpolation', 'LINEAR')
            times = _entry(doc['accessors'], sampler['input'])
            values = _entry(doc['accessors'], sampler['output'])
            count = times['count']
            vectors_per_key = _vectors_per_key(mode)
            cubic = mode == 'CUBICSPLINE'
            if type(count) is not int or count < 1 or total + count > MAX_EDIT_KEYS:
                raise ValueError(f'Expected nonempty tracks with up to {MAX_EDIT_KEYS} keys per edit.')
            total += count
            if cubic and count < 2:
                raise ValueError('CUBICSPLINE needs at least two keys.')
            if type(values['count']) is not int or values['count'] != count * vectors_per_key:
                raise ValueError(f'Animation output count does not match {mode} key times.')
            width = len(DEFAULTS[prop])
            vectors = samples(values, f'VEC{width}', width)
            keys = []
            for time, in samples(times, 'SCALAR', 1):
                if cubic:
                    incoming, value, outgoing = next(vectors), next(vectors), next(vectors)
                    keys.append((time, *value, *incoming, *outgoing))
                else:
                    keys.append((time, *next(vectors)))
            tracks[node, prop] = Track(mode, keys)
    return tracks


def _validated_keys(track, prop):
    width = len(DEFAULTS[prop])
    columns = key_width(prop, track.interpolation)
    if track.interpolation == 'CUBICSPLINE' and len(track.keys) < 2:
        raise ValueError('CUBICSPLINE needs at least two keys.')
    if not track.keys:
        raise ValueError('Each track needs at least one key.')
    fmt = struct.Struct(f'<{columns}f')
    keys = []
    for row, key in enumerate(track.keys, 1):
        try:
            time, *value = map(float, key)
            if len(value) != columns - 1 or time < 0 or not all(map(math.isfinite, (time, *value))):
                raise ValueError
            if prop == 'rotation':
                # Cubic tangents are quaternion derivatives. Their magnitudes control speed.
                length = math.hypot(*value[:width])
                if not length or not math.isfinite(length):
                    raise ValueError
                value[:width] = [component / length for component in value[:width]]
            # Compare the actual times that the native sampler will receive.
            packed = fmt.unpack(fmt.pack(time, *value))
            if not all(map(math.isfinite, packed)):
                raise ValueError
        except (ValueError, OverflowError, TypeError) as error:
            raise ValueError(f'Key {row} needs {columns} numbers, nonnegative time, finite values and a nonzero rotation.') from error
        keys.append(packed)
    keys.sort()
    if any(a[0] == b[0] for a, b in zip(keys, keys[1:])):
        raise ValueError('Two keys have the same float32 time.')
    return keys


def _encode_tracks(doc, tracks, buffer_index, start):
    nodes = editable_nodes(doc)
    data = bytearray()
    views = doc.setdefault('bufferViews', [])
    accessors = doc.setdefault('accessors', [])
    animation = {'channels': [], 'samplers': []}

    def accessor(rows, kind, count):
        offset = len(data)
        for row in rows:
            data.extend(struct.pack(f'<{len(row)}f', *row))
        views.append(dict(buffer=buffer_index, byteOffset=start + offset, byteLength=len(data) - offset))
        entry = dict(bufferView=len(views) - 1, componentType=5126, count=count, type=kind)
        if kind == 'SCALAR':
            entry.update(min=list(rows[0]), max=list(rows[-1]))
        accessors.append(entry)
        return len(accessors) - 1

    for (node, prop), track in tracks.items():
        if node not in nodes or prop not in DEFAULTS:
            raise ValueError('Choose a TRS node and transform property.')
        try:
            keys = _validated_keys(track, prop)
        except ValueError as error:
            raise ValueError(f'Node {node} · {prop} — {error}') from error
        width = len(DEFAULTS[prop])
        # glTF stores each cubic triplet in incoming, value, outgoing order.
        offsets = (1 + width, 1, 1 + 2 * width) if track.interpolation == 'CUBICSPLINE' else (1,)
        vectors = (key[offset:offset + width] for key in keys for offset in offsets)
        animation['channels'].append(dict(sampler=len(animation['samplers']), target=dict(node=node, path=prop)))
        animation['samplers'].append(dict(
            input=accessor([key[:1] for key in keys], 'SCALAR', len(keys)),
            output=accessor(vectors, f'VEC{width}', len(keys) * len(offsets)),
            interpolation=track.interpolation))
    return animation, data


def _copy_bytes(source, target, count):
    while count:
        block = source.read(min(count, 256 * 1024))
        if not block:
            raise ValueError('Truncated GLB while copying animation.')
        target.write(block)
        count -= len(block)


def _write_model(source, target, doc, index, name, tracks):
    names = list(clip_names(doc))
    animations = doc.setdefault('animations', [])
    if index is None:
        if not entity_text(name, 512) or name in names or len(names) >= 256:
            raise ValueError('Use a unique clip name of up to 512 UTF-8 bytes. Models support 256 clips.')
        animations.append({'name': name, 'channels': []})
        index = len(names)
    elif index < 0 or index >= len(names) or names[index] != name:
        raise ValueError('The source clip changed. Reopen the editor.')
    total = sum(len(track.keys) for track in tracks.values())
    if not 1 <= total <= MAX_EDIT_KEYS:
        raise ValueError(f'Enter between 1 and {MAX_EDIT_KEYS} keys.')
    for other_index, animation in enumerate(animations):
        if other_index != index:
            for channel in animation['channels']:
                sampler = _entry(animation['samplers'], channel['sampler'])
                total += _entry(doc['accessors'], sampler['input'])['count']
    if total > 1_000_000:
        raise ValueError('Animation assets support one million keys across all clips.')

    buffers = doc.setdefault('buffers', [])
    glb = source.suffix.lower() == '.glb'
    append_bin = glb and bool(buffers) and not buffers[0].get('uri')
    with (source.open('rb') if glb else nullcontext()) as stream:
        if glb:
            source_size = stream.seek(0, 2)
            stream.seek(12)
            json_size, = struct.unpack('<I', stream.read(4))
            tail_size = source_size - stream.seek(20 + json_size)
            if tail_size < 0:
                raise ValueError('Invalid GLB JSON chunk.')
        if append_bin:
            # Append after the original BIN padding to keep every existing offset.
            size, kind = struct.unpack('<I4s', stream.read(8))
            if kind != b'BIN\0' or size % 4 or not buffers[0]['byteLength'] <= size <= tail_size - 8:
                raise ValueError('Invalid GLB binary chunk.')
            animation, data = _encode_tracks(doc, tracks, 0, size)
            buffers[0]['byteLength'] = size + len(data)
            tail_size += len(data)
        else:
            animation, data = _encode_tracks(doc, tracks, len(buffers), 0)
            uri = 'data:application/octet-stream;base64,' + base64.b64encode(data).decode('ascii')
            buffers.append(dict(byteLength=len(data), uri=uri))
        check_buffers(doc)
        animations[index].update(animation)
        encoded = json.dumps(doc, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()
        with target.open('xb') as output:
            if glb:
                encoded += b' ' * (-len(encoded) % 4)
                length = 20 + len(encoded) + tail_size
                output.write(struct.pack('<4sIII4s', b'glTF', 2, length, len(encoded), b'JSON'))
            output.write(encoded)
            if append_bin:
                output.write(struct.pack('<I4s', size + len(data), kind))
                _copy_bytes(stream, output, size)
                output.write(data)
            if glb:
                # Preserve extension chunks following the BIN, or all chunks for external buffers.
                _copy_bytes(stream, output, source_size - stream.tell())


def save_animated_copy(root, source, original, index, name, tracks, *, expected_source=None, original_tracks=None):
    """Stage the full dependency set and let import_model allocate a fresh asset folder."""
    source = source.resolve()
    if not source.is_relative_to(root.resolve()):
        raise ValueError('Choose a model inside this project.')
    with tempfile.TemporaryDirectory(prefix='.animation-', dir=root) as temp:
        directory = Path(temp)
        if expected_source is not None:
            # Isolate both the GLB tail and external buffers from in-place exporter writes.
            inputs = directory / 'input'
            if source_fingerprint(source, inputs) != expected_source:
                raise ValueError('The model or its dependencies changed. Reopen the editor.')
            source = inputs / source.name
            directory = directory / 'output'
            directory.mkdir()
        doc = model_document(source)
        if doc != original:
            raise ValueError('The model changed. Reopen the editor to load its current nodes.')
        # A clip may have been selected while an exporter temporarily replaced the buffer.
        if original_tracks is not None and read_tracks(source, doc, index) != original_tracks:
            raise ValueError('The source keys changed. Reopen the editor.')
        target = directory / (source.stem.removesuffix('-animated') + '-animated' + source.suffix)
        for dependency in model_dependencies(source)[1:]:
            staged = directory / dependency.relative_to(source.parent)
            if staged == target:
                raise ValueError('The output filename conflicts with a model dependency.')
            staged.parent.mkdir(parents=True, exist_ok=True)
            _link_or_copy(dependency, staged)
        _write_model(source, target, doc, index, name, tracks)
        clips = model_clips(target, '')
        relative = import_model(target, root)
    return relative, clips
