"""NodeSCP scene recipes that produce editable native scene data and staged glTF assets."""
from copy import deepcopy
from hashlib import sha256
import math
import random
import re

from editor.core import materials, sprites
from editor.core.camera import default_camera, validate_camera
from editor.core.prefabs import record_instance_write
from editor.core.scene import entity, entity_text, finite_number
from editor.core.surface_graph import compile_surface, default_graph
from .scene_assets import MESH_BATCH_BYTES

OPERATIONS = {
    'material.put': 'id color? metallic? roughness? emission? name? opacity? alpha_mode? alpha_cutoff? unlit? bind?',
    'light.put': 'id kind? position? color? intensity? direction? range? angle? casts_shadow? budget?',
    'shadows.set': 'resolution? distance? soft_filter? bias? refresh_hz? debug?',
    'post.set': 'exposure? bloom? threshold? saturation? contrast? fxaa? taa? enabled?',
    'surface.set': 'preset? material? params? detail_sprite? vertex_wind? graph?',
    'particles.put': ('id preset? entity? position? kind? color? radius? opacity? rate? lifetime? speed? '
                      'gravity? softness? seed? density? burst? acceleration? size_curve? opacity_curve? floor_y? bounce? '
                      'sheet? grid? fps? field?'),
    'water.put': 'id extent? position? amplitude? speed? foam? period? mode? seed? draft? bodies? reflection? material? ripple_detail?',
    'mesh.instances': 'id source? count? positions? position? step? jitter? seed? scale? rotation? scale_range? yaw? parent? material? shape? segments? body?',
    'geometry.set': 'id vertices indices colors? uv? normals? double_sided? position? rotation? scale? parent? material?',
    'camera.put': 'id preset? position? target? rotation? fov? size? near? far? projection? active?',
    'parallax.set': 'id depth asset? camera? aspect? overscan? offset? material? sorting_order?',
    'parallax.stack': 'layers camera? aspect? overscan?',
    'terrain.add': 'id size? height? biome? steps? seed? image? position? scatter? count? slope? solid?',
}


def _features(scene):
    return scene.setdefault('features', {}).setdefault('3d', {})


def _coordinates(value, size=3):
    if (not isinstance(value, list) or len(value) != size
            or any(not finite_number(x) or abs(x) > 1e9 for x in value)):
        raise ValueError(f'Expected {size} finite coordinates in ±1e9')
    return value


def _color(value):
    # Explicit RGB arrays stay linear, including the HDR range for light and emission.
    if not isinstance(value, str):
        return _coordinates(value)
    if not re.fullmatch('#[0-9a-fA-F]{6}', value):
        raise ValueError('Color requires #RRGGBB or three linear channels')
    rgb = [int(value[i:i+2], 16) / 255 for i in (1, 3, 5)]
    return [v/12.92 if v <= .04045 else ((v + .055)/1.055)**2.4 for v in rgb]


def _find(items, key):
    return next((item for item in items if item.get('id') == key), None)


def _object(scene, key):
    item = _find(scene['entities'], key)
    if item is None:
        item = dict(id=key, name=key, position=[0, 0, 0], rotation=[0, 0, 0], scale=[1, 1, 1])
        scene['entities'].append(item)
    return item


def _write(scene, item, **changes):
    for key, value in changes.items():
        if item.get(key) != value:
            record_instance_write(scene, item['id'], key)
            item[key] = value


def _bind(scene, item, material):
    if material != (item.get('material') or {}).get('asset'):
        _write(scene, item, material=dict(asset=material, overrides={}))


def color_material(scene, color):
    rgb = _color(color)
    key = 'rgb_' + color[1:].lower()
    asset = dict(materials.new_asset(color.lower()), id=key, color=rgb)
    existing = _find(materials.scene_assets(scene), key)
    if existing is None:
        materials.store_asset(scene, asset)
    elif existing != asset:
        raise ValueError(f'Material {key} has custom settings. Pass its ID or choose a different color')
    return key


def _material(scene, args):
    mid = args['id']
    asset = _find(materials.scene_assets(scene), mid)
    if asset is None:
        asset = dict(materials.new_asset(mid), id=mid)
    for key in ('name', *materials.default_parameters()):
        if key in args:
            asset[key] = args[key]
    if 'color' in args:
        asset['color'] = _color(args['color'])
    if ('opacity' in args and args['opacity'] != 1 and 'alpha_mode' not in args
            and asset['alpha_mode'] == 'opaque'):
        asset['alpha_mode'] = 'blend'
    for key in ('roughness', 'metallic', 'emission'):
        if key in args:
            pbr = asset.setdefault('pbr', materials.default_pbr())
            pbr[key] = _color(args[key]) if key == 'emission' else args[key]
    materials.store_asset(scene, asset)
    targets = args.get('bind', [])
    if isinstance(targets, str):
        targets = [targets]
    if not isinstance(targets, list) or len(targets) > 65536:
        raise ValueError('bind must be an entity ID or an array of IDs')
    if targets:
        by_id = {item['id']: item for item in scene['entities']}
        for key in targets:
            _bind(scene, by_id[key], mid)
    return dict(id=mid, bound=len(targets), material=deepcopy(asset))


def _light(scene, args):
    features = _features(scene)
    lights = features.setdefault('lights', [])
    light = _find(lights, args['id'])
    if light is None:
        light = dict(id=args['id'], kind='point', position=[0, 2, 0], direction=[.3, .8, .5],
                     intensity=1, color=[1, 1, 1])
        lights.append(light)
    light.update({k: v for k, v in args.items() if k not in ('op', 'id', 'budget')})
    if 'color' in args:
        light['color'] = _color(args['color'])
    if 'budget' in args:
        features['light_budget'] = args['budget']
    if light['kind'] in ('spot', 'directional') and math.hypot(*_coordinates(light['direction'])) < .0001:
        raise ValueError('A spot or directional light needs a nonzero direction')
    if light['kind'] != 'directional' and light.get('casts_shadow'):
        raise ValueError('Shadow casting requires a directional light')
    result = deepcopy(light)
    # Native sky presets drive the first directional light, including its color and intensity.
    if features.get('atmosphere') and light is next((l for l in lights if l.get('kind') == 'directional'), None):
        result['sun_source'] = 'atmosphere'
    return result


def _particle_sheet(scene, assets, path, grid):
    if not isinstance(grid, list) or len(grid) != 2:
        raise ValueError('Use grid=[columns, rows] for a particle sheet')
    columns, rows = grid
    asset = sprites.new_asset(path, path.rsplit('/', 1)[-1])
    digest = sha256(f'{path}:{columns}:{rows}'.encode()).hexdigest()[:24]
    asset.update(id='fx_' + digest, columns=columns, rows=rows, filter='linear')
    sprites.validate_assets([asset])
    for current in sprites.scene_assets(scene):
        if (current['texture'], current['columns'], current['rows']) == (path, columns, rows):
            return current['id']
    sprites.texture_file(assets.root, asset)
    scene.setdefault('sprite_assets', []).append(asset)
    return asset['id']


def _particles(scene, args, assets):
    from editor.ui.effects import EMITTER_PRESETS
    effects = _features(scene).setdefault('effects', [])
    effect = _find(effects, args['id'])
    if effect is None:
        if 'position' in args and _find(scene['entities'], args['id']):
            raise ValueError('Use entity to attach to an existing object, or use a fresh effect ID')
        effect = dict(id=args['id'], kind='emitter', entity=args['id'])
        effects.append(effect)
    if 'preset' in args:
        preset = next((p for p in EMITTER_PRESETS if p.casefold() == args['preset'].casefold()), None)
        if not preset or args.get('kind', 'emitter') != 'emitter':
            raise ValueError(f'Choose an emitter preset from {list(EMITTER_PRESETS)}')
        effect.update(kind='emitter', **deepcopy(EMITTER_PRESETS[preset]))
    effect.update({k: v for k, v in args.items() if k not in ('op', 'preset', 'position', 'grid')})
    if effect['kind'] != 'emitter' and args.keys() & {
            'burst', 'acceleration', 'size_curve', 'opacity_curve', 'floor_y', 'bounce', 'sheet', 'fps', 'field'}:
        raise ValueError('Motion and lifetime profiles require an emitter')
    sheet = args.get('sheet')
    if isinstance(sheet, str) and sheet.startswith('assets/'):
        effect['sheet'] = _particle_sheet(scene, assets, sheet, args.get('grid', [1, 1]))
    elif 'grid' in args:
        raise ValueError('Use grid only with a project image path')
    if 'sheet' in args and sheet is None and 'fps' not in args:
        effect.pop('fps', None)
    if sheet and 'color' not in effect:
        effect['color'] = [1, 1, 1]
    if 'floor_y' in args and args['floor_y'] is None:
        del effect['floor_y']
        if 'bounce' not in args:
            effect.pop('bounce', None)
    for key in ('size_curve', 'opacity_curve', 'sheet', 'fps', 'field'):
        if key in args and args[key] is None:
            del effect[key]
    if 'color' in args:
        effect['color'] = _color(args['color'])
    anchor = effect['entity']
    if 'position' in args:
        if anchor != args['id']:
            raise ValueError('Use an existing entity or give the effect its own position')
        _write(scene, _object(scene, anchor), position=_coordinates(args['position']))
    elif anchor == args['id']:
        _object(scene, anchor)
    else:
        entity(scene, anchor)
    return deepcopy(effect)


def _ocean_graph():
    # Two independent noise scales break up the straight stripes of the crests.
    graph = default_graph()

    def layer(key, op, *inputs, value=None):
        graph['nodes'].append(dict(id=key, op=op, inputs=list(inputs), value=value or [1, 1, 1]))
        graph['edges'].extend([name, key] for name in inputs)

    layer('uv', 'LocalUV')
    layer('drift', 'PanUV', 'uv', value=[.014, .007, 0])
    layer('waves', 'Noise', 'drift', value=[12, 22, 0])
    layer('ripple', 'DistortUV', 'uv', 'waves', value=[.024, .016, 0])
    layer('current', 'PanUV', 'ripple', value=[-.012, .004, 0])
    layer('detail', 'Noise', 'current', value=[43, 178, .27])
    layer('crests', 'Smoothstep', 'detail', value=[.83, .99, 0])
    layer('deep', 'Color', value=[.005, .035, .07])
    layer('shallows', 'Color', value=[.04, .24, .235])
    layer('tide', 'MaskMix', 'deep', 'shallows', 'waves')
    layer('sky', 'Color', value=[.11, .25, .36])
    layer('rim', 'Fresnel', value=[3, 0, 0])
    layer('tint', 'MaskMix', 'tide', 'sky', 'rim')
    layer('foam', 'Color', value=[.26, .59, .58])
    layer('water', 'MaskMix', 'tint', 'foam', 'crests')
    graph['output'] = 'water'
    return graph


def _surface(scene, args):
    features = _features(scene)
    preset = args.get('preset', '').casefold()
    if preset and 'graph' in args:
        raise ValueError('Choose a preset or supply a custom graph')
    if preset == 'none':
        if args.keys() - {'op', 'preset'}:
            raise ValueError('Removing the surface graph takes no other parameters')
        features.pop('shader_graph', None)
        return dict(enabled=False)
    if 'graph' in args:
        graph = deepcopy(args['graph'])
    elif preset == 'base':
        graph = default_graph()
    elif preset == 'water' and not args.get('detail_sprite'):
        graph = _ocean_graph()
    elif preset in ('water', 'fog'):
        from editor.ui.surface_graph import template
        graph = template('Water reflection' if preset == 'water' else 'Drifting fog')
    elif not preset:
        graph = features.get('shader_graph')
    else:
        raise ValueError('Choose base, water, fog or none')
    if not isinstance(graph, dict) or graph.get('version') != 1:
        raise ValueError('Select a surface preset or supply a version 1 graph')
    for key in ('material', 'detail_sprite', 'vertex_wind'):
        if key in args:
            if args[key] is None:
                graph.pop(key, None)
            else:
                graph[key] = args[key]
    params = args.get('params', {})
    if not isinstance(params, dict):
        raise ValueError('Surface params must map node IDs to XYZ arrays')
    for key, value in params.items():
        node = _find(graph['nodes'], key)
        if not node:
            raise ValueError(f'Unknown surface node {key}')
        node['value'] = _coordinates(value)
    program = compile_surface(graph)
    features['shader_graph'] = graph
    return dict(output=graph['output'], instructions=len(program['instructions']),
                material=graph.get('material'), params={n['id']: n.get('value', [1, 1, 1]) for n in graph['nodes']})


def _camera(scene, args):
    item = _object(scene, args['id'])
    camera = dict(item.get('camera') or default_camera())
    preset = args.get('preset', '').casefold()
    views = {
        'perspective': ([0, 2, 6], [0, 0, 0], 'perspective'),
        'orthographic': ([0, 0, 10], [0, 0, 0], 'orthographic'),
        'side': ([0, 0, 10], [0, 0, 0], 'perspective'),
        'isometric': ([8, 8, 8], [0, 0, 0], 'orthographic'),
        'top': ([0, 10, 0], [0, 0, 0], 'orthographic'),
        'chase': ([0, 4, 8], [0, 1, -4], 'perspective'),
    }
    changes = {}
    if preset:
        if preset not in views:
            raise ValueError(f'Choose a camera preset from {list(views)}')
        position, target, camera['projection'] = views[preset]
        changes['position'] = position
    if 'position' in args:
        changes['position'] = _coordinates(args['position'])
    if 'rotation' in args:
        if 'target' in args:
            raise ValueError('Specify a camera rotation or target')
        changes['rotation'] = _coordinates(args['rotation'])
    elif preset or 'target' in args:
        position = changes.get('position', item['position'])
        target = _coordinates(args['target']) if 'target' in args else target
        x, y, z = (t - p for t, p in zip(target, position))
        if math.hypot(x, y, z) < 1e-9:
            raise ValueError('Camera and target must differ')
        yaw = math.degrees(math.atan2(-x, -z)) if x or z else 0.
        changes['rotation'] = [math.degrees(math.atan2(y, math.hypot(x, z))), yaw, 0]
    camera.update({k: args[k] for k in camera if k in args})
    validate_camera(camera)
    _write(scene, item, camera=camera, **changes)
    if type(args.get('active', True)) is not bool:
        raise ValueError('Camera active flag must be boolean')
    if args.get('active', True):
        scene['active_camera'] = item['id']
    elif scene.get('active_camera') == item['id']:
        scene.pop('active_camera')
    return dict(id=item['id'], camera=camera, position=item['position'], rotation=item['rotation'])


def _layer_asset(scene, assets, texture):
    from editor.core.creator_package import _target
    key = 'layer_' + sha256(texture.encode()).hexdigest()[:24]
    existing = _find(sprites.scene_assets(scene), key)
    if existing is not None:
        if existing['texture'] != texture:
            raise ValueError(f'Layer asset ID conflict: {key}')
        return key
    asset = sprites.new_asset(texture, texture.rsplit('/', 1)[-1])
    width, height = sprites.inspect_texture(_target(assets.root, texture))
    asset.update(id=key, width=width/height, filter='trilinear')
    sprites.validate_assets([asset])
    scene.setdefault('sprite_assets', []).append(asset)
    return key


def _parallax(scene, args, assets):
    camera = entity(scene, args.get('camera', scene.get('active_camera')))
    lens = camera.get('camera') or {}
    if camera.get('parent') or any(camera['rotation']) or lens.get('projection') != 'perspective':
        raise ValueError('Parallax requires a root perspective camera facing -Z. Use camera.put with preset side.')
    item = _object(scene, args['id'])
    if item.get('parent') or any(item['rotation']) or item.get('camera') or item.get('mesh'):
        raise ValueError('Parallax requires an unrotated root sprite')
    source = args.get('asset')
    if isinstance(source, str) and source.startswith('assets/'):
        source = _layer_asset(scene, assets, source)
    binding = sprites.binding(source) if 'asset' in args else item.get('sprite')
    asset = _find(sprites.scene_assets(scene), (binding or {}).get('asset'))
    if not asset:
        raise ValueError('Select a sprite asset for the parallax layer')
    depth, aspect, extra = args['depth'], args.get('aspect', 16/9), args.get('overscan', 1.05)
    if (not finite_number(depth) or not lens['near'] < depth < lens['far']
            or not finite_number(aspect) or not .1 <= aspect <= 10
            or not finite_number(extra) or not 1 <= extra <= 10):
        raise ValueError('Layer depth must be within camera clips, aspect 0.1–10, overscan 1–10')
    height = 2 * depth * math.tan(math.radians(lens['fov']) / 2)
    scale = max(height / asset['height'], height * aspect / asset['width']) * extra
    dx, dy = _coordinates(args.get('offset', [0, 0]), 2)
    x, y, z = camera['position']
    u, v = asset['pivot']
    position = [x + dx + (u-.5)*asset['width']*scale, y + dy + (v-.5)*asset['height']*scale, z-depth]
    changes = dict(sprite=binding, position=position, scale=[scale, scale, 1])
    if 'sorting_order' in args:
        changes['sorting_order'] = args['sorting_order']
    _write(scene, item, **changes)
    if 'material' in args:
        _bind(scene, item, args['material'])
    return dict(id=item['id'], depth=depth, position=position, scale=scale)


def _stack(scene, args, assets):
    layers = args['layers']
    if not isinstance(layers, dict) or not 1 <= len(layers) <= 128:
        raise ValueError('Choose 1–128 layers by ID')
    shared = {k: v for k, v in args.items() if k in ('camera', 'aspect', 'overscan')}
    result = []
    for key, layer in layers.items():
        if not entity_text(key, 128):
            raise ValueError('Use a layer ID up to 128 bytes')
        if finite_number(layer):
            settings = dict(depth=layer, asset=key)
        elif isinstance(layer, list) and len(layer) == 2:
            settings = dict(depth=layer[0], asset=layer[1])
        else:
            raise ValueError('Use a depth or [depth, sprite ID or texture path] per layer')
        result.append(_parallax(scene, dict(shared, id=key, **settings), assets))
    return result


def _instances(scene, args, assets):
    if ('source' in args) == ('shape' in args):
        raise ValueError('Select one source entity or a primitive shape')
    if 'source' in args:
        if 'body' in args:
            raise ValueError('Choose a primitive shape to generate instance colliders')
        prototype = entity(scene, args['source'])
        if not prototype.get('mesh') or 'segments' in args:
            raise ValueError('Instances need a mesh source. Set segments only for a primitive shape.')
    else:
        prototype = dict(id=args['id'], scale=[1, 1, 1])
        assets.primitive(prototype, args)
    positions = args.get('positions')
    if 'positions' in args:
        if not isinstance(positions, list) or args.keys() & {'count', 'position', 'step'}:
            raise ValueError('Use a positions array or count, position and step')
        count = len(positions)
    else:
        count = args.get('count')
    if type(count) is not int or not 1 <= count <= 4096 or len(scene['entities']) + count > 65536:
        raise ValueError('Use 1–4096 instances and at most 65536 entities in the scene')
    seed = args.get('seed', 42)
    if type(seed) is not int or not 0 <= seed <= 1000000:
        raise ValueError('Instance seed must be an integer in 0–1000000')
    rng = random.Random(seed)
    origin = _coordinates(args.get('position', [0, 0, 0]))
    step = _coordinates(args.get('step', [1, 0, 0]))
    jitter = _coordinates(args.get('jitter', [0, 0, 0]))
    rotation = _coordinates(args.get('rotation', prototype.get('rotation', [0, 0, 0])))
    scale = _coordinates(args.get('scale', prototype['scale']))
    scales = _coordinates(args.get('scale_range', [1, 1]), 2)
    yaw = _coordinates(args.get('yaw', [0, 0]), 2)
    if min(jitter) < 0 or not 0 < scales[0] <= scales[1] or yaw[0] > yaw[1]:
        raise ValueError('Use nonnegative jitter, ordered yaw and positive ordered scale_range')
    ids = {item['id'] for item in scene['entities']}
    prefix = args['id']
    template = {k: prototype[k] for k in ('mesh', 'material', 'sorting_order') if k in prototype}
    if 'body' in args:
        template['rigid_body'] = prototype['rigid_body']
    if 'parent' in args:
        template['parent'] = args['parent']
    if 'material' in args:
        template['material'] = dict(asset=args['material'], overrides={})
    for i in range(count):
        key = f'{prefix}_{i + 1}'
        if key in ids:
            raise ValueError(f'Instance ID already in use: {key}')
        point = (_coordinates(positions[i]) if positions is not None else
                 [base + i * delta for base, delta in zip(origin, step)])
        size = rng.uniform(*scales)
        item = dict(deepcopy(template), id=key, name=key,
                    position=[x + rng.uniform(-j, j) for x, j in zip(point, jitter)],
                    rotation=[rotation[0], rotation[1] + rng.uniform(*yaw), rotation[2]],
                    scale=[size * s for s in scale])
        scene['entities'].append(item)
    return dict(count=count, first=f'{prefix}_1', last=key, mesh=prototype['mesh'])


def _stage_mesh(scene, assets, item, name, model):
    from editor.core.primitives import _mesh_file
    path, data = _mesh_file('procedural', name, model)
    if path not in assets.meshes:
        assets.mesh_output_bytes += len(data.encode('utf-8'))
        if assets.mesh_output_bytes > MESH_BATCH_BYTES:
            raise ValueError('Split generated meshes into batches of at most 64 MiB')
        assets.meshes[path] = path, data
    _write(scene, item, mesh=path)


def _geometry(scene, args, assets):
    from PySide6.QtGui import QVector3D
    from editor.core.primitives import mesh_document
    from editor.core.profile_mesh import indexed_mesh
    item = _object(scene, args['id'])
    points, faces = args['vertices'], args['indices']
    if item.get('sprite') or item['id'] == _features(scene).get('water', {}).get('entity'):
        raise ValueError('Use a new entity or an ordinary mesh for geometry')
    if not isinstance(points, list) or not 3 <= len(points) <= 100000:
        raise ValueError('Use 3–100000 vertices')
    if (not isinstance(faces, list) or not 3 <= len(faces) <= 600000 or len(faces) % 3
            or any(type(i) is not int or not 0 <= i < len(points) for i in faces)):
        raise ValueError('Supply 1–200000 triangles as flat zero-based vertex indices')
    for point in points:
        _coordinates(point)
    for field, size in (('colors', 3), ('normals', 3), ('uv', 2)):
        if field not in args:
            continue
        rows = args[field]
        if not isinstance(rows, list) or len(rows) != len(points):
            raise ValueError(f'Expected one {field} entry per vertex')
        for row in rows:
            _coordinates(row, size)
            if field == 'colors' and (min(row) < 0 or max(row) > 1):
                raise ValueError('Vertex RGB values must be between 0 and 1')
            if field == 'normals' and math.hypot(*row) < 1e-9:
                raise ValueError('Normals must be nonzero')
    uv = args.get('uv') or [(0., 0.)] * len(points)
    if 'normals' in args:
        normals = [QVector3D(*row).normalized().toTuple() for row in args['normals']]
        model = mesh_document('Geometry', points, normals, uv, faces, colors=args.get('colors'))
    else:
        model = indexed_mesh('Geometry', [QVector3D(*p) for p in points], uv, faces, args.get('colors'))
    if type(args.get('double_sided', False)) is not bool:
        raise ValueError('double_sided must be boolean')
    model['materials'][0]['doubleSided'] = args.get('double_sided', False)
    _stage_mesh(scene, assets, item, 'geometry', model)
    _write(scene, item, **{k: args[k] for k in ('position', 'rotation', 'scale', 'parent') if k in args})
    if 'material' in args:
        _bind(scene, item, args['material'])
    return dict(id=item['id'], mesh=item['mesh'], vertices=len(points), triangles=model['accessors'][-1]['count']//3)


def _terrain(scene, args, assets):
    from editor.core.creator_package import _target
    from editor.core.terrain import terrain_mesh
    from .shape_edits import apply_operation as edit_mesh

    key = args['id']
    if _find(scene['entities'], key):
        raise ValueError(f'Duplicate terrain ID: {key}')
    if ('scatter' in args) != ('count' in args):
        raise ValueError('Supply a mesh entity and count together to scatter objects')
    steps, seed, count = args.get('steps', 32), args.get('seed', 42), args.get('count', 0)
    if type(seed) is not int or not 0 <= seed <= 1000000:
        raise ValueError('Terrain seed must be an integer in 0–1000000')
    if type(steps) is not int or type(count) is not int:
        raise ValueError('Use integer steps (2–192) and count (0–1024)')
    size, height, slope = args.get('size', 20), args.get('height', 2), args.get('slope', 30)
    if not all(finite_number(v) for v in (size, height, slope)) or size < .01:
        raise ValueError('Choose finite terrain dimensions and slope, size at least .01')
    if type(args.get('solid', False)) is not bool:
        raise ValueError('Expected a boolean solid option')
    image = _target(assets.root, args['image']) if 'image' in args else None
    if image and (not image.is_file() or image.stat().st_size > 64*1024*1024):
        raise ValueError('Select a heightmap file up to 64 MiB')
    model, scatter = terrain_mesh(seed, size, height, steps, args.get('biome', 'Meadow'),
                                  count, slope, image)
    item = _object(scene, key)
    _stage_mesh(scene, assets, item, 'terrain', model)
    item['position'] = _coordinates(args.get('position', [0, 0, 0]))
    if args.get('solid'):
        edit_mesh(scene, dict(op='collider.fit', id=key, shape='mesh'), assets)
    if 'scatter' in args:
        source = entity(scene, args['scatter'])
        if source is item or not source.get('mesh'):
            raise ValueError('Select a different mesh entity to scatter')
        if scatter:
            _instances(scene, dict(id=key+'_prop', parent=key, source=source['id'],
                                   positions=[point for point, yaw in scatter]), assets)
            for child, (_, yaw) in zip(scene['entities'][-len(scatter):], scatter):
                child['rotation'][1] += yaw
    return dict(id=key, mesh=item['mesh'], vertices=(steps+1)**2, triangles=2*steps**2,
                placed=len(scatter), solid=args.get('solid', False))


def _water(scene, args, assets):
    from editor.core.feature_pipeline import validate_feature_document
    from editor.core.terrain import terrain_mesh
    item = _object(scene, args['id'])
    features = _features(scene)
    current = features.get('water', {})
    if current and current['entity'] != item['id']:
        raise ValueError('This scene already has a water surface. Edit its ID.')
    if not current and (item.get('mesh') or item.get('sprite')):
        raise ValueError('Use an empty entity for the water surface')
    defaults = dict(mode='Gerstner', extent=20, period=8, amplitude=.18, speed=1, foam=.065,
                    draft=.35, seed=42, bodies=[], ripple_detail=.65)
    settings = dict(defaults, entity=item['id'])
    settings.update(current)
    settings.update({k: args[k] for k in defaults if k in args})
    # Existing surfaces predate ripple detail. Editing their speed should preserve the old look.
    if current and 'ripple_detail' not in current and 'ripple_detail' not in args:
        settings['ripple_detail'] = 0
    if not finite_number(settings['ripple_detail']) or not 0 <= settings['ripple_detail'] <= 2:
        raise ValueError('Water ripple detail must be between 0 and 2')
    features['water'] = settings
    if 'reflection' in args:
        reflection = features.setdefault('reflections', dict(entity=item['id'], water_fresnel=True))
        if reflection['entity'] != item['id']:
            raise ValueError('A different entity already owns the reflection plane')
        options = args['reflection']
        if finite_number(options):
            options = dict(strength=options)
        allowed = {'enabled', 'strength', 'temporal', 'thickness', 'planar', 'ssr', 'water_fresnel', 'mirror_divisor', 'refresh_hz'}
        if not isinstance(options, dict) or options.keys() - allowed:
            raise ValueError('Use a reflection strength or a reflection settings object')
        if type(options.get('enabled', True)) is not bool:
            raise ValueError('Reflection enabled must be boolean')
        reflection.update(options)
    validate_feature_document(scene)
    if 'bodies' in args:
        dynamic = {e['id'] for e in scene['entities'] if (e.get('rigid_body') or {}).get('motion') == 'dynamic'}
        if len(set(settings['bodies'])) != len(settings['bodies']) or set(settings['bodies']) - dynamic:
            raise ValueError('Floating bodies must be distinct dynamic rigid body IDs')
    if not item.get('mesh') or settings['extent'] != current.get('extent'):
        model, _ = terrain_mesh(0, settings['extent'], 0, 64, 'Meadow')
        model['meshes'][0]['primitives'][0]['attributes'].pop('COLOR_0', None)
        settings.pop('bed_depth_range', None)
        _stage_mesh(scene, assets, item, 'water', model)
    if 'position' in args:
        _write(scene, item, position=_coordinates(args['position']))
    if 'material' in args:
        _bind(scene, item, args['material'])
    return dict(id=item['id'], mesh=item['mesh'], water=settings)


def apply_operation(scene, args, assets):
    """Edit the batch's private scene. The caller compiles and commits once."""
    op = args['op']
    if 'id' in args and not entity_text(args['id'], 128):
        raise ValueError('Use a non-empty ID of at most 128 UTF-8 bytes')
    if op == 'material.put':
        return _material(scene, args)
    if op == 'light.put':
        return _light(scene, args)
    if op == 'particles.put':
        return _particles(scene, args, assets)
    if op == 'surface.set':
        return _surface(scene, args)
    if op == 'camera.put':
        return _camera(scene, args)
    if op == 'parallax.set':
        return _parallax(scene, args, assets)
    if op == 'parallax.stack':
        return _stack(scene, args, assets)
    if op in ('post.set', 'shadows.set'):
        key = 'post_process' if op == 'post.set' else 'shadows'
        settings = _features(scene).setdefault(key, {})
        if op == 'post.set':
            settings.setdefault('enabled', True)
        settings.update({k: v for k, v in args.items() if k != 'op'})
        return deepcopy(settings)
    if op == 'mesh.instances':
        return _instances(scene, args, assets)
    if op == 'geometry.set':
        return _geometry(scene, args, assets)
    if op == 'water.put':
        return _water(scene, args, assets)
    if op == 'terrain.add':
        return _terrain(scene, args, assets)
    raise ValueError(f'Unexpected scene operation: {op}')
