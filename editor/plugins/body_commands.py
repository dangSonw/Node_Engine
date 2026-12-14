"""Physics recipes for existing entities, using native scene validation."""
from copy import deepcopy
import math

from editor.core.physics import SURFACE_PRESETS, default_body, default_character, edit_joint, joint_settings, validate_body
from editor.core.prefabs import record_instance_write
from editor.core.scene import entity, entity_text, finite_number, validate_scene

OPERATIONS = {
    'body.put': 'id ' + ' '.join(k + '?' for k in (*default_body(), 'character', 'parts', 'surface', 'density')),
    'body.weld': 'id children mass? density? surface?',
    'joint.hinge': 'id first second anchor? axis? limits? collide? friction?',
    'joint.slider': 'id first second axis? limits? anchor? collide? friction?',
    'joint.remove': 'id',
    'collider.add': 'id shape position? rotation? half_extents? radius? half_height? vertices? triangles?',
}


def _part(spec):
    return dict(shape=spec['shape'], position=spec.get('position', [0, 0, 0]),
                rotation=spec.get('rotation', [1, 0, 0, 0]),
                half_extents=spec.get('half_extents', [.5, .5, .5]),
                radius=spec.get('radius', .5), half_height=spec.get('half_height', .5),
                vertices=spec.get('vertices', []), triangles=spec.get('triangles', []))


def _volume(shape):
    if shape['shape'] == 'box':
        return 8 * math.prod(shape['half_extents'])
    if shape['shape'] == 'compound':
        return sum(_volume(part) for part in shape['parts'])
    if shape['shape'] == 'mesh':
        raise ValueError('Density requires box, sphere or capsule parts')
    radius = shape['radius']
    length = 2 * shape['half_height'] if shape['shape'] == 'capsule' else 0
    return math.pi * radius**2 * (length + 4 * radius / 3)


def _weld(obj, body, children, entities):
    """Bake direct child primitives into the parent's compound collider."""
    from trimesh.transformations import quaternion_from_euler

    if not isinstance(children, list) or not 1 <= len(children) <= 256 or not all(
            entity_text(cid, 128) for cid in children) or len(set(children)) != len(children):
        raise ValueError('Supply 1 to 256 unique child IDs')
    if body['shape'] == 'mesh' or 'character' in body:
        raise ValueError('Mesh and character bodies require a standalone collider')
    if body['shape'] != 'compound':
        body['parts'] = [_part(body)] if obj.get('rigid_body') else []
        body['shape'] = 'compound'
    if not obj.get('rigid_body'):
        body['mass'] = 0.
    for cid in children:
        child = entities.get(cid)
        if not child or child.get('parent') != obj['id']:
            raise ValueError(f'{cid}: expected a direct child of {obj["id"]}')
        source = child.get('rigid_body')
        if not source or 'character' in source or source['shape'] not in ('box', 'sphere', 'capsule'):
            raise ValueError(f'{cid}: weld requires a primitive rigid body')
        if not child.get('active', True) or not source['enabled'] or source['sensor'] != body['sensor']:
            raise ValueError(f'{cid}: expected an active collider with matching sensor mode')
        x, y, z = map(math.radians, child['rotation'])
        part = _part(source)
        part['position'] = list(child['position'])
        part['rotation'] = quaternion_from_euler(y, x, z, 'ryxz').tolist()
        scale = child['scale']
        if source['shape'] == 'box':
            part['half_extents'] = [a * b for a, b in zip(source['half_extents'], scale)]
        else:
            part['radius'] *= scale[0]
            if source['shape'] == 'capsule':
                part['half_height'] *= scale[1]
        body['parts'].append(part)
        body['mass'] += source['mass']


def _add_collider(body, old, args):
    if not old:
        body['shape'] = 'mesh' if args['shape'] == 'mesh' else 'compound'
        body['parts'] = []
        if body['shape'] == 'mesh':
            body['motion'] = 'static'
    elif body['shape'] != 'compound':
        if body['shape'] == 'mesh' or 'character' in body:
            raise ValueError('Mesh and character bodies require a standalone collider')
        body['parts'] = [_part(body)]
        body['shape'] = 'compound'
    body['parts'].append(_part(args))


def _put_body(body, old, args):
    body.update({k: v for k, v in args.items() if k not in ('op', 'id', 'surface', 'density')})
    if 'parts' in args:
        if not isinstance(args['parts'], list) or not all(isinstance(p, dict) for p in args['parts']):
            raise ValueError('Supply a list of collider parts')
        body['parts'] = [_part(p) for p in args['parts']]
        body['shape'] = args.get('shape', 'compound')
    elif 'shape' in args and body['shape'] not in ('mesh', 'compound'):
        body.pop('parts', None)
    if 'character' in args:
        settings = args['character']
        if settings is None:
            body.pop('character', None)
        else:
            if not isinstance(settings, dict):
                raise ValueError('Expected character settings')
            base = (old or {}).get('character')
            body['character'] = {**default_character(), **(base or {}), **settings}
            body['shape'] = args.get('shape', 'capsule')
            body['motion'] = args.get('motion', 'kinematic')
            if 'parts' not in args:
                body.pop('parts', None)


def _set_density(obj, body, args, entities):
    density = args['density']
    if 'mass' in args or not finite_number(density) or density <= 0:
        raise ValueError('Supply a positive density in kg/m³ or an explicit mass')
    body['mass'] = 1.
    validate_body(body)
    volume = _volume(body)
    current = obj
    while current:
        volume *= math.prod(current['scale'])
        current = entities.get(current.get('parent'))
    body['mass'] = density * volume


def apply_operation(scene, args):
    if args['op'].startswith('joint.'):
        kind = args['op'].split('.')[1]
        if kind == 'remove':
            edit_joint(scene, args['id'], None)
            return dict(removed=args['id'])
        joint = joint_settings(kind, **{key: value for key, value in args.items() if key != 'op'})
        edit_joint(scene, args['id'], joint)
        return joint
    obj = entity(scene, args['id'])
    old = obj.get('rigid_body')
    body = deepcopy(old) if old else default_body()
    welding = args['op'] == 'body.weld'
    if welding or 'density' in args:
        # Validate parent chains and child dimensions before baking world scale.
        validate_scene(scene)
        entities = {item['id']: item for item in scene['entities']}
    if 'surface' in args:
        preset = args['surface']
        if not isinstance(preset, str) or preset not in SURFACE_PRESETS:
            raise ValueError(f'Choose a surface from {", ".join(SURFACE_PRESETS)}')
        body.update(SURFACE_PRESETS[preset])
    if welding:
        _weld(obj, body, args['children'], entities)
        if 'mass' in args:
            body['mass'] = args['mass']
    elif args['op'] == 'collider.add':
        _add_collider(body, old, args)
    else:
        _put_body(body, old, args)
    if 'density' in args:
        _set_density(obj, body, args, entities)
    validate_body(body)
    if welding:
        for cid in args['children']:
            record_instance_write(scene, cid, 'rigid_body')
            entities[cid].pop('rigid_body')
    record_instance_write(scene, args['id'], 'rigid_body')
    obj['rigid_body'] = body
    return dict(id=args['id'], motion=body['motion'], shape=body['shape'], mass=body['mass'],
                parts=len(body.get('parts', [])))
