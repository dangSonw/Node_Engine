"""Prepare NodeSCP scene assets without touching the open project during validation."""
from pathlib import Path
from tempfile import TemporaryDirectory

from editor.core import sprites
from editor.core.creator_package import _target as asset_target
from editor.core.physics import default_body
from editor.core.prefabs import record_instance_write
from editor.core.primitives import primitive_file
from editor.core.projects import project_child
from editor.core.scene import entity, finite_number
from .animation import AnimationEdits, model_source


MESH_BATCH_BYTES = 64 * 1024 * 1024
MESH_SCHEMA = dict(kinds=['Vertex', 'Edge', 'Face'], first_number=1, space='local',
                   max_batch_bytes=MESH_BATCH_BYTES)


def mesh_component(root, item, args):
    from editor.core.mesh_direct import open_mesh

    kind, number = args['kind'], args['number']
    if kind not in MESH_SCHEMA['kinds'] or type(number) is not int or number < 1:
        raise ValueError('Choose Vertex, Edge or Face and a component number starting at 1')
    mesh = open_mesh(root, item['mesh'])
    elements = mesh.elements[kind]
    if number > len(elements):
        raise ValueError(f'Choose a {kind} number from 1 to {len(elements)}')
    return mesh, elements[number - 1]


def inspect_mesh(root, scene, args):
    item = entity(scene, args['id'])
    model_source(root, item)
    mesh, selected = mesh_component(root, item, args)
    points = mesh.points[selected]
    return dict(id=item['id'], mesh=item['mesh'], source=mesh.digest.hex(),
                counts={kind: len(elements) for kind, elements in mesh.elements.items()},
                kind=args['kind'], number=args['number'], vertices=(selected + 1).tolist(),
                points=points.tolist(), center=points.mean(axis=0).tolist())


class SceneAssets:
    def __init__(self, root):
        self.root = root
        self.animations = AnimationEdits(root)
        self.meshes = {}
        self.mesh_input_bytes = self.mesh_output_bytes = 0
        self.checked_textures = set()
        self.library_files = {}
        self.library_bytes = 0
        self.library_ids = set()

    def move_mesh(self, scene, args):
        item = entity(scene, args['id'])
        offset = args['offset']
        if (not isinstance(offset, list) or len(offset) != 3
                or not all(finite_number(v) and abs(v) <= 2e6 for v in offset)):
            raise ValueError('Expected three finite local offsets within ±2,000,000')
        source = model_source(self.root, item)
        if item['mesh'] in self.meshes:
            raise ValueError('Apply the batch and call mesh.read before editing the generated mesh')
        self.mesh_input_bytes += source.stat().st_size
        if self.mesh_input_bytes > MESH_BATCH_BYTES:
            raise ValueError('Split mesh moves into batches of at most 64 MiB of source models')
        mesh, selected = mesh_component(self.root, item, args)
        if mesh.digest.hex() != args['source']:
            raise ValueError('Model changed. Call mesh.read again.')
        moved = mesh.translated(selected, offset)
        mesh.points[selected] = moved
        # Use the interactive editor's GLB writer. Only install the copy after
        # every operation has passed validation, including in mixed batches.
        with TemporaryDirectory(prefix='nodescp-mesh-') as folder:
            relative = mesh.save(folder)
            target = Path(folder) / relative
            if relative not in self.meshes:
                self.mesh_output_bytes += target.stat().st_size
                if self.mesh_output_bytes > MESH_BATCH_BYTES:
                    raise ValueError('Split mesh moves into batches of at most 64 MiB of generated meshes')
                self.meshes[relative] = relative, target.read_bytes()
        record_instance_write(scene, item['id'], 'mesh')
        item['mesh'] = relative
        return dict(id=item['id'], mesh=relative, points=moved.tolist(), center=moved.mean(axis=0).tolist())

    def primitive(self, entity, args):
        shape = args['shape']
        segments = args.get('segments', 32)
        if type(segments) is not int or type(args.get('solid', False)) is not bool:
            raise ValueError('Expected integer segments and boolean solid')
        scale = entity['scale']
        if (not isinstance(scale, list) or len(scale) != 3 or
                not all(finite_number(v) and .01 <= v <= 10000 for v in scale)):
            raise ValueError('Primitive scale needs three numbers from 0.01 to 10000')
        key = (shape, segments)
        if key not in self.meshes:
            self.meshes[key] = primitive_file(shape, segments)
        entity['mesh'] = self.meshes[key][0]
        if 'material' in args:
            entity['material'] = dict(asset=args['material'], overrides={})
        if args.get('solid') or 'body' in args:
            if args.get('solid') and 'body' in args:
                raise ValueError('Choose solid or body for a primitive')
            body = default_body()
            motion = args.get('body', 'static')
            if motion not in ('static', 'fixed', 'dynamic', 'kinematic'):
                raise ValueError('Choose a fixed, dynamic or kinematic body')
            body['motion'] = 'static' if motion == 'fixed' else motion
            # Legacy solid always uses the same box as Create Primitive.
            if 'body' in args and shape == 'Sphere':
                body['shape'] = 'sphere'
            elif 'body' in args and shape == 'Capsule':
                body.update(shape='capsule', radius=.25, half_height=.25)
            else:
                body['half_extents'] = {
                    'Capsule': [.25, .5, .25], 'Torus': [.5, .15, .5],
                    'Plane': [.5, .01, .5], 'Quad': [.5, .5, .01],
                }.get(shape, body['half_extents'])
            entity['rigid_body'] = body
        return dict(id=entity['id'], mesh=entity['mesh'])

    def sprite(self, scene, entity, args):
        if not isinstance(args['texture'], str) or not args['texture'].startswith('assets/'):
            raise ValueError('Choose a project texture under assets/')
        asset = sprites.new_asset(args['texture'], entity['name'])
        if 'asset' in args:
            asset['id'] = args['asset']
        for key in ('columns', 'rows', 'width', 'height', 'pivot', 'filter'):
            if key in args:
                asset[key] = args[key]
        sprites.validate_assets([asset])
        texture = (asset['texture'], asset['columns'], asset['rows'])
        if texture not in self.checked_textures:
            sprites.texture_file(self.root, asset)
            self.checked_textures.add(texture)
        binding = sprites.binding(asset['id'])
        for key in ('frame', 'flip_x', 'flip_y'):
            if key in args:
                binding[key] = args[key]
        sprites.validate_binding(binding, {asset['id']: asset})
        scene.setdefault('sprite_assets', []).append(asset)
        entity['sprite'] = binding
        return dict(id=entity['id'], asset=asset['id'])

    def mesh_path(self, relative):
        target = project_child(self.root, relative)
        if not target.is_relative_to(self.root / 'assets'):
            raise ValueError('Mesh escapes the assets directory')
        return target

    def pending_files(self, scene):
        """Check existing assets and collect the files a commit would create."""
        pending = {}
        for relative, data in self.library_files.items():
            target = asset_target(self.root, relative)
            if target.exists():
                if target.stat().st_size != len(data) or target.read_bytes() != data:
                    raise ValueError(f'Imported library file was modified: {relative}')
            else:
                pending[relative] = data
        if not self.meshes and not self.animations.copies:
            return pending
        referenced = {e.get('mesh') for e in scene['entities'] if e.get('mesh')}
        for mesh, files in self.animations.copies.values():
            if mesh in referenced:
                pending.update(files)
        for relative, content in self.meshes.values():
            if relative not in referenced or relative in pending:
                continue
            target = self.mesh_path(relative)
            data = content.encode('utf-8') if isinstance(content, str) else content
            if target.exists():
                if target.stat().st_size != len(data) or target.read_bytes() != data:
                    raise ValueError(f'Generated mesh asset was modified: {relative}')
            else:
                pending[relative] = data
        return pending

    def install(self, pending, rollback):
        for folder, (mesh, _) in self.animations.copies.items():
            if mesh in pending:
                target = self.mesh_path(folder)
                target.mkdir()
                rollback.callback(remove_empty_folder, target)
        for relative, data in pending.items():
            target = self.mesh_path(relative)
            missing = []
            for parent in target.parents:
                if parent.exists():
                    break
                missing.append(parent)
            for parent in reversed(missing):
                parent.mkdir()
                rollback.callback(remove_empty_folder, parent)
            with target.open('xb') as output:
                rollback.callback(target.unlink, missing_ok=True)
                output.write(data)


def remove_empty_folder(folder):
    if folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()
