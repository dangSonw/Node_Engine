"""NodeSCP TRS track inspection and non-destructive, staged clip edits."""
from pathlib import Path
from tempfile import TemporaryDirectory

from editor.core.animation_clips import clip_names, model_clips
from editor.core.animation_keys import (
    DEFAULTS, INTERPOLATIONS, MAX_EDIT_KEYS, Track, editable_nodes, key_width, read_tracks, save_animated_copy,
    source_fingerprint,
)
from editor.core.assets import model_dependencies, model_document
from editor.core.prefabs import record_instance_write
from editor.core.projects import project_child
from editor.core.scene import asset_path, entity, entity_text, finite_number


MAX_BATCH_BYTES = 128 * 1024 * 1024
ANIMATION_SCHEMA = dict(properties=list(DEFAULTS), interpolation=list(INTERPOLATIONS),
                        key='seconds, value XYZ or XYZW',
                        cubic_key='seconds, value, incoming tangent, outgoing tangent (flat XYZ or XYZW per vector, slopes per second)',
                        track='node path keys interpolation?', max_keys=MAX_EDIT_KEYS,
                        max_batch_bytes=MAX_BATCH_BYTES)


def model_source(root, item):
    mesh = asset_path(item.get('mesh', ''))
    source = project_child(root, mesh)
    if not mesh.startswith('assets/') or not source.is_relative_to(root.resolve() / 'assets'):
        raise ValueError('Choose a model under assets/')
    return source


def fingerprint(source, destination=None):
    """Project revisions exclude model bytes. Hash the exact inputs used for editing."""
    return source_fingerprint(source, destination, max_bytes=MAX_BATCH_BYTES)


def clip_index(names, name):
    if name not in names:
        raise ValueError('Unknown clip. Use animation.read to list clips or create=true to add one.')
    return names.index(name)


def inspect_animation(root, scene, args):
    item = entity(scene, args['id'])
    source = model_source(root, item)
    stamp = fingerprint(source)
    doc = model_document(source)
    nodes = [dict(node=index, name=node.get('name', ''),
                  **{key: node.get(key, default) for key, default in DEFAULTS.items()})
             for index, node in editable_nodes(doc).items()]
    clips = [dict(name=clip.name, duration=clip.duration) for clip in model_clips(source, item['mesh'])]
    result = dict(id=item['id'], mesh=item['mesh'], source=stamp, nodes=nodes, clips=clips)
    if 'clip' in args:
        index = clip_index([clip['name'] for clip in clips], args['clip'])
        tracks = read_tracks(source, doc, index)
        result.update(clip=args['clip'], tracks=[
            dict(node=node, path=prop, interpolation=track.interpolation, keys=track.keys)
            for (node, prop), track in tracks.items()])
    return result


def update_tracks(tracks, edits):
    if not isinstance(edits, list) or not edits:
        raise ValueError('Supply a nonempty list of tracks')
    changed = set()
    for edit in edits:
        if (not isinstance(edit, dict) or edit.keys() - {'node', 'path', 'keys', 'interpolation'}
                or type(edit.get('node')) is not int or not isinstance(edit.get('path'), str)
                or edit['path'] not in DEFAULTS):
            raise ValueError('Expected a node index, TRS path, keys and optional interpolation')
        target = edit['node'], edit['path']
        if target in changed:
            raise ValueError('Supply each node and path once')
        changed.add(target)
        keys = edit.get('keys')
        previous = tracks[target].interpolation if target in tracks else 'LINEAR'
        mode = edit.get('interpolation', previous)
        width = key_width(edit['path'], mode)
        if not isinstance(keys, list) or any(
                not isinstance(row, list) or len(row) != width or not all(map(finite_number, row))
                for row in keys):
            raise ValueError(f'Each key must have {width} numbers including time')
        if not keys:
            if target not in tracks or 'interpolation' in edit:
                raise ValueError('Use empty keys only to remove an existing track')
            del tracks[target]
            continue
        tracks[target] = Track(mode, keys)


class AnimationEdits:
    def __init__(self, root):
        self.root = root
        self.copies = {}
        self.staged_clips = {}
        self.remaining = MAX_BATCH_BYTES

    def bind(self, scene, args):
        item = entity(scene, args['id'])
        if any(mesh == item.get('mesh') for mesh, _ in self.copies.values()):
            raise ValueError('Combine track edits for this model in one animation.set operation')
        source = model_source(self.root, item)
        name = args['clip']
        create = args.get('create', False)
        if not entity_text(name, 512) or type(create) is not bool:
            raise ValueError('Expected a clip name and boolean create flag')
        # Run the editor importer in an isolated project, including during preview.
        with TemporaryDirectory(prefix='nodescp-animation-') as directory:
            root = Path(directory)
            if fingerprint(source, root / 'input') != args['source']:
                raise ValueError('Model changed. Call animation.read again.')
            staged = root / 'input' / source.name
            doc = model_document(staged)
            index = None if create else clip_index(list(clip_names(doc)), name)
            tracks = {} if create else read_tracks(staged, doc, index)
            update_tracks(tracks, args['tracks'])
            relative, clips = save_animated_copy(root, staged, doc, index, name, tracks)
            clip = clips[-1] if create else clips[index]
            mesh = self.collect(root / relative)
            self.staged_clips[mesh] = {item.name: item.duration for item in clips}
        record_instance_write(scene, item['id'], 'mesh')
        item['mesh'] = mesh
        return dict(id=item['id'], mesh=mesh, clip=clip.name, duration=clip.duration,
                    keys=sum(len(track.keys) for track in tracks.values()))

    def collect(self, model):
        folder = Path('assets') / model.stem
        suffix = 2
        while (self.root / folder).exists() or folder in self.copies:
            folder = Path('assets') / f'{model.stem}-{suffix}'
            suffix += 1
        files = {}
        for path in model_dependencies(model):
            self.remaining -= path.stat().st_size
            if self.remaining < 0:
                raise ValueError('Split animation edits into batches of at most 128 MiB')
            files[(folder / path.relative_to(model.parent)).as_posix()] = path.read_bytes()
        mesh = (folder / model.name).as_posix()
        self.copies[folder] = mesh, files
        return mesh
