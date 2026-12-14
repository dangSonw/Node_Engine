"""Transactional static geometry edits shared with the editor's mesh workshop."""
from pathlib import Path
from tempfile import TemporaryDirectory

from editor.core.assets import model_dependencies
from editor.core.physics import default_body, validate_body
from editor.core.scene import asset_path, entity, entity_text, finite_number, validate_scene
from .body_commands import _part
from .scene_assets import MESH_BATCH_BYTES
from .scene_commands import _coordinates, _write

OPERATIONS = {
    'transform.snap': 'id step? axes? origin?',
    'collider.fit': 'id shape?',
    'mesh.boolean': 'id left? right? operation? hide?',
    'mesh.pivot': 'id point?',
    'mesh.uv': 'id scale? rotation? offset? pivot? source?',
}
POSITIONAL = {op: fields.replace('?', '') for op, fields in OPERATIONS.items()}


def _stage_inputs(root, assets, items):
    """Resolve staged primitives, imports and existing glTF dependencies together."""
    staged = {key: data for key, data in assets.meshes.values()}
    staged.update(assets.library_files)
    for item in items:
        relative = asset_path(item.get('mesh'))
        source = assets.mesh_path(relative)
        if relative in assets.library_files:
            folder = Path(relative).parent
            names = [name for name in assets.library_files if Path(name).is_relative_to(folder)]
        elif relative in staged:
            names = [relative]
        else:
            names = [p.relative_to(assets.root).as_posix() for p in model_dependencies(source)]
        for name in names:
            target = root / name
            if target.exists():
                continue
            data = staged.get(name)
            if isinstance(data, str):
                data = data.encode('utf-8')
            path = assets.mesh_path(name)
            assets.mesh_input_bytes += len(data) if data is not None else path.stat().st_size
            if assets.mesh_input_bytes > MESH_BATCH_BYTES:
                raise ValueError('Limit static geometry inputs to 64 MiB per batch')
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data if data is not None else path.read_bytes())


def _stage_result(root, assets, relative):
    if relative not in assets.meshes:
        path = root / relative
        assets.mesh_output_bytes += path.stat().st_size
        if assets.mesh_output_bytes > MESH_BATCH_BYTES:
            raise ValueError('Limit generated geometry to 64 MiB per batch')
        assets.meshes[relative] = relative, path.read_bytes()


def _snap(scene, item, args):
    import numpy as np
    from editor.core.mesh_bake import world_transform

    axes = args.get('axes', 'xyz')
    if not isinstance(axes, str) or not axes or set(axes) - set('xyz'):
        raise ValueError('Choose grid axes from xyz')
    step = args.get('step', 1)
    if finite_number(step):
        step = [step] * 3
    if min(_coordinates(step)) < 1e-6:
        raise ValueError('Grid step must be at least 0.000001')
    origin = np.array(_coordinates(args.get('origin', [0, 0, 0])))
    world = world_transform(scene, item)[:3, 3].copy()
    snapped = origin + np.rint((world - origin) / step) * step
    for index, axis in enumerate('xyz'):
        if axis in axes:
            world[index] = snapped[index]
    local = world
    if item.get('parent'):
        parent = world_transform(scene, entity(scene, item['parent']))
        try:
            local = np.linalg.solve(parent[:3, :3], world - parent[:3, 3])
        except np.linalg.LinAlgError as exc:
            raise ValueError('The parent transform is singular') from exc
    _write(scene, item, position=local.tolist())
    return dict(id=item['id'], position=item['position'], world=world.tolist())


def _fit(scene, item, shape, root):
    from editor.core.mesh_bake import box_proxy, read_geometry

    previous = item.get('rigid_body') or {}
    if 'character' in previous:
        raise ValueError('A character requires its original capsule')
    mesh = read_geometry(root, item)
    if shape == 'box':
        body = box_proxy(mesh, previous)
    elif shape == 'mesh':
        if previous.get('motion', 'static') != 'static':
            raise ValueError('A triangle collider needs a static body')
        if len(mesh.vertices) > 100000 or len(mesh.faces) > 200000:
            raise ValueError('Reduce the mesh to 100000 vertices and 200000 faces or fit a box')
        part = _part(dict(shape='mesh', rotation=[1, 0, 0, 0],
                          vertices=mesh.vertices.tolist(), triangles=mesh.faces.tolist()))
        body = dict(previous or default_body(), motion='static', shape='mesh', parts=[part])
    else:
        raise ValueError('Fit a box or mesh collider')
    validate_body(body)
    _write(scene, item, rigid_body=body)
    return dict(id=item['id'], shape=body['shape'], bounds=mesh.bounds.tolist())


def _boolean(scene, args, assets, root):
    from editor.core.mesh_bake import bake_boolean

    key = args['id']
    existing = next((e for e in scene['entities'] if e['id'] == key), None)
    saved = (existing or {}).get('boolean_recipe', {})
    if existing and (not isinstance(saved, dict) or not saved or saved.get('mesh') != existing.get('mesh')
                     or existing.get('parent') or existing.get('rigid_body')
                     or existing['rotation'] != [0, 0, 0] or existing['scale'] != [1, 1, 1]
                     or existing['position'] != saved.get('position')):
        raise ValueError('Use a fresh ID or an unmodified Boolean result without a collider')
    left = args.get('left', saved.get('left'))
    right = args.get('right', saved.get('right'))
    operation = args.get('operation', saved.get('operation', 'subtract')).title()
    hide = args.get('hide', saved.get('hide', False))
    if type(hide) is not bool or not left or not right or key in (left, right):
        raise ValueError('Choose two mesh operands, a separate result ID and a boolean hide flag')
    if operation not in ('Union', 'Subtract', 'Intersect'):
        raise ValueError('Choose union, subtract or intersect')
    operands = [entity(scene, name) for name in (left, right)]
    _stage_inputs(root, assets, operands)
    baked, generated = bake_boolean(root, scene, left, right, operation, False)
    result = entity(baked, generated)
    relative = result['mesh']
    _stage_result(root, assets, relative)
    recipe = dict(left=left, right=right, operation=operation, hide=hide,
                  mesh=relative, position=list(result['position']))
    if existing:
        _write(scene, existing, mesh=relative, position=result['position'])
        existing['boolean_recipe'] = recipe
    else:
        result.update(id=key, name=key, boolean_recipe=recipe)
        scene['entities'].append(result)
    if hide:
        for operand in operands:
            _write(scene, operand, visible=False)
    return dict(id=key, **recipe)


def _pivot(scene, item, args, assets, root):
    import numpy as np
    from editor.core.mesh_bake import world_transform
    from editor.core.mesh_direct import open_mesh

    if item.get('boolean_recipe'):
        raise ValueError('Move the operands or create a separate static copy to edit the pivot')
    if item.get('rigid_body') or any(e.get('parent') == item['id'] for e in scene['entities']):
        raise ValueError('Move the pivot on a leaf before attaching children or a collider')
    mesh = open_mesh(root, item['mesh'])
    point = args.get('point', 'center')
    if point in ('center', 'base'):
        bounds = (mesh.points.min(axis=0), mesh.points.max(axis=0))
        offset = (bounds[0] + bounds[1]) / 2
        if point == 'base':
            offset[1] = bounds[0][1]
    else:
        offset = np.asarray(_coordinates(point))
    if np.any(offset):
        local = world_transform({'entities': [item]}, item)
        mesh.points[:] = mesh.translated(slice(None), -offset)
        relative = mesh.save(root)
        _stage_result(root, assets, relative)
        position = local[:3, 3] + local[:3, :3] @ offset
        _write(scene, item, mesh=relative, position=position.tolist())
    return dict(id=item['id'], mesh=item['mesh'], position=item['position'])


def _uv(scene, item, args, assets, root):
    from editor.core.mesh_direct import open_mesh

    if item.get('boolean_recipe'):
        raise ValueError('Use a static copy to keep UV edits independent of Boolean rebuilds')
    mesh = open_mesh(root, item['mesh'])
    if 'source' in args and mesh.digest.hex() != args['source']:
        raise ValueError('Model changed. Call mesh.read again.')
    settings = {key: args[key] for key in ('scale', 'rotation', 'offset', 'pivot') if key in args}
    mesh.set_uv_matrix(mesh.transformed_uv(**settings))
    if mesh.uv_changed():
        relative = mesh.save(root)
        _stage_result(root, assets, relative)
        _write(scene, item, mesh=relative)
    return dict(id=item['id'], mesh=item['mesh'], min=mesh.uv.min(axis=0).tolist(), max=mesh.uv.max(axis=0).tolist())


def apply_operation(scene, args, assets):
    if not entity_text(args['id'], 128):
        raise ValueError('Use a valid entity ID')
    # Mixed batches can introduce a parent cycle before the final compiler pass.
    validate_scene(scene)
    op = args['op']
    if op == 'transform.snap':
        return _snap(scene, entity(scene, args['id']), args)
    with TemporaryDirectory(prefix='nodescp-shape-') as temp:
        root = Path(temp)
        if op == 'mesh.boolean':
            return _boolean(scene, args, assets, root)
        item = entity(scene, args['id'])
        _stage_inputs(root, assets, [item])
        if op == 'collider.fit':
            return _fit(scene, item, args.get('shape', 'box'), root)
        if op == 'mesh.pivot':
            return _pivot(scene, item, args, assets, root)
        if op == 'mesh.uv':
            return _uv(scene, item, args, assets, root)
        raise ValueError(f'Unsupported static geometry command {op}')
