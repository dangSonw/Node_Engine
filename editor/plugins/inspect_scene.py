"""Authoring-space object data and same-tick native capture requests."""
from editor.core import sprites
from editor.core.scene import entity, finite_number, entity_text


VIEWS = {'game': None, 'front': (0, 0), 'layers': (56, 14), 'side': (90, 0),
         'top': (0, 89.9), 'iso': (45, 35.264)}


def capture_plan(folder, views):
    if not isinstance(views, list) or not 1 <= len(views) <= 6:
        raise ValueError('Choose between 1 and 6 views')
    result = []
    for index, view in enumerate(views):
        path = str(folder / f'{index}.bmp')
        if view == 'game':
            result.append(dict(game=True, path=path))
            continue
        if isinstance(view, str):
            view = dict(preset=view)
        if not isinstance(view, dict) or view.keys() - {'preset', 'focus', 'yaw', 'pitch', 'distance'}:
            raise ValueError('Use an orbit preset, focus, yaw, pitch and distance')
        pose = VIEWS.get(view.get('preset', 'iso'))
        if not pose:
            raise ValueError(f'Use game or one of the orbit presets {list(VIEWS)[1:]}')
        config = dict(yaw=view.get('yaw', pose[0]), pitch=view.get('pitch', pose[1]), path=path)
        if not finite_number(config['yaw']) or not finite_number(config['pitch']) or abs(config['pitch']) >= 90:
            raise ValueError('Use finite angles in degrees, pitch between -90 and 90')
        if 'focus' in view:
            if not entity_text(view['focus'], 128):
                raise ValueError('Use an entity ID to focus')
            config['focus'] = view['focus']
        if 'distance' in view:
            value = view['distance']
            if not finite_number(value) or not .01 <= value <= 1e9:
                raise ValueError('Use an orbit distance from .01 to 1e9')
            config['distance'] = value
        result.append(config)
    return result


def inspect_entity(root, scene, key):
    """World AABB for authored static meshes and sprite rectangles, before simulation."""
    from editor.core.mesh_bake import read_geometry, world_transform
    import numpy as np
    item = entity(scene, key)
    matrix = world_transform(scene, item)
    info = dict(entity=item, world_matrix=matrix.tolist(), bounds=None,
                children=[e['id'] for e in scene['entities'] if e.get('parent') == key])
    if item.get('mesh'):
        try:
            points = read_geometry(root, item).vertices
        except (ValueError, OSError) as error:
            info['bounds_error'] = str(error)
            return info
    elif item.get('sprite'):
        asset = sprites.validate_assets(sprites.scene_assets(scene))[item['sprite']['asset']]
        u, v = asset['pivot']
        points = np.array([[(x-u)*asset['width'], (y-v)*asset['height'], 0]
                           for x in (0, 1) for y in (0, 1)])
    else:
        return info
    world = points @ matrix[:3, :3].T + matrix[:3, 3]
    info['bounds'] = dict(min=world.min(axis=0).tolist(), max=world.max(axis=0).tolist())
    return info
