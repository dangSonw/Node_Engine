"""Expand literal scene commands interleaved with ordinary graph expressions."""
import ast
import re
from editor.core.primitives import POLYHEDRA, SHAPES
from .graph_text import SCHEMA
from . import motion_sound, shape_edits

SHORTCUTS = {
    **{'mesh.' + shape.lower(): ('primitive.add', {'shape': shape}) for shape in SHAPES},
    'body.dynamic': ('body.put', {'motion': 'dynamic'}),
    'body.fixed': ('body.put', {'motion': 'static'}),
    'body.kinematic': ('body.put', {'motion': 'kinematic'}),
    'light.sun': ('light.put', {'kind': 'directional'}),
    'light.point': ('light.put', {'kind': 'point'}),
    'light.spot': ('light.put', {'kind': 'spot'}),
    'camera.iso': ('camera.put', {'preset': 'isometric'}),
    'camera.side': ('camera.put', {'preset': 'side'}),
    'camera.chase': ('camera.put', {'preset': 'chase'}),
    'camera.top': ('camera.put', {'preset': 'top'}),
    'assets.use': ('assets.import', {}),
}
POSITIONAL = {
    'node.mode': 'id type',
    **motion_sound.POSITIONAL,
    **shape_edits.POSITIONAL,
    'hud.bar': 'id value max', 'hud.hearts': 'id value max',
    'hud.timer': 'id value', 'hud.counter': 'id value',
    'hud.iconButton': 'id icon activeIcon',
    'hud.button': 'id text', 'hud.label': 'id text',
    'hud.input': 'id text', 'hud.check': 'id checked',
    'hud.patch': 'id',
    'primitive.add': 'id shape position scale material',
    'body.put': 'id shape', 'mesh.instances': 'id source count',
    'camera.put': 'id position target', 'light.put': 'id kind color intensity',
    'material.put': 'id color', 'surface.set': 'preset material',
    'assets.import': 'id source', 'assets.reimport': 'id source',
    'particles.put': 'id preset', 'water.put': 'id extent position',
    'parallax.set': 'id depth asset', 'sprite.add': 'id texture position',
    'geometry.set': 'id vertices indices',
}

REFERENCE = {
    **{shape + 'Geometry': (f"mesh.{shape.lower()}('gem',[0,1,0])", 'radius .5, flat faces, uniform scale for a regular solid')
       for shape in POLYHEDRA},
    'MeshStandardMaterial': ("material.put('gold','#ffbf36',metallic=.8,roughness=.24)", 'sRGB hex or linear RGB'),
    'BoxGeometry': ("mesh.box('box',[0,1,0],[2,2,2])", 'world units, full extents'),
    'Mesh': ("mesh.box('prop',[0,1,0],[2,2,2],'#f69743')", 'primitive mesh, position, scale and material'),
    'Scene': ('project.read', 'section=scene, select another scene with scene.select'),
    'WebGLRenderer': ('preview.play', 'native project renderer, use preview.capture for an image'),
    'MeshBasicMaterial': ("material.put('flat','#eb8450',unlit=true)", 'unlit base color'),
    'MeshLambertMaterial': ("material.put('matte','#eb8450',metallic=0,roughness=1)", 'rough dielectric approximation'),
    'Color': ("material.put('sunset','#ea8557')", 'sRGB hex or linear RGB array'),
    'FogExp2': ("atmosphere.set({'preset':'Sunset','fog':.15})", 'native sky fog, strength 0–8'),
    'Euler': ("rot('prop',[0,30,0])", 'local YXZ angles in degrees'),
    'Quaternion': ('n4101([0,1,0],90)', 'axis and angle in degrees'),
    'Matrix4': ('n4115([0,1,0],n4100([0,30,0]),[1,1,1])', 'TRS with quaternion rotation'),
    'Float32BufferAttribute': ("geometry.set('face',[[0,0,0],[1,0,0],[0,1,0]],[0,1,2],uv=[[0,0],[1,0],[0,1]])", 'positions, UVs, colors or normals in a complete indexed mesh'),
    'DoubleSide': ("geometry.set('flag',[[0,0,0],[1,0,0],[0,1,0]],[0,1,2],double_sided=true)", 'both faces of procedural geometry'),
    'BackSide': ("geometry.set('face',[[0,0,0],[1,0,0],[0,1,0]],[0,2,1])", 'reverse triangle winding when authoring the mesh'),
    'SphereGeometry': ("mesh.sphere('ball',[0,2,0],material='#ffba32',body='dynamic')", 'unit diameter, sRGB hex'),
    'CapsuleGeometry': ("mesh.capsule('runner',[0,1,0],body='kinematic')", 'unit height, radius .25'),
    'PlaneGeometry': ("mesh.plane('ground',[0,0,0],[20,1,20],body='fixed')", 'XZ plane, box collider'),
    'TorusGeometry': ("mesh.torus('ring',[0,2,0],segments=32)", 'major radius .35, tube radius .15'),
    'ConeGeometry': ("mesh.cone('roof',[0,3,0],[3,2,3])", 'unit height, base diameter 1'),
    'CylinderGeometry': ("mesh.cylinder('trunk',[0,1,0],[.4,2,.4])", 'unit height and diameter'),
    'BufferGeometry': ("geometry.set('face',[[0,0,0],[1,0,0],[0,1,0]],[0,1,2])", 'local vertices, zero-based indices'),
    'InstancedMesh': ("mesh.instances('row',shape='Box',count=8,step=[2,0,0])", 'editable entities sharing a mesh'),
    'DirectionalLight': ("light.sun('key','#fff4df',1.6)", 'linear intensity'),
    'PointLight': ("light.point('lamp','#ffb25b',3,position=[1,2,1])", 'world units'),
    'PerspectiveCamera': ("camera.put('cam',[0,2,6],[0,0,0],projection='perspective',fov=55)", 'degrees'),
    'OrthographicCamera': ("camera.put('cam',preset='orthographic',size=8)", 'world units'),
    'RigidBodyDesc.dynamic': ("body.dynamic('ball','sphere',radius=.5)", 'existing entity, world units'),
    'RigidBodyDesc.fixed': ("body.fixed('floor','box',half_extents=[8,.5,8])", 'half-extents in world units'),
    'ColliderDesc.ball': ("collider.add('ball','sphere',radius=.5)", 'local coordinates'),
    'ColliderDesc.cuboid': ("collider.add('box','box',half_extents=[1,.5,1])", 'half-extents in world units'),
    'castRay': ("castRay([0,5,0],[0,-10,0])", 'origin and displacement = direction × distance'),
    'castRayAndGetNormal': ("castRay([0,5,0],[0,-10,0])", 'read Normal after checking Hit'),
    'castShape': ('castSphere([0,5,0],.5,[0,-10,0])', 'sphere, box or capsule sweep using displacement'),
    'intersectionsWithShape': ('overlapSphere([0,1,0],2)', 'sphere, box or capsule query returns entity IDs'),
    'computeColliderMovement': ("n12004('hero',[0,0,1])", 'velocity command for an existing character'),
    'ColliderDesc.trimesh': ("collider.fit('terrain','mesh')", 'static triangulated surface from an existing mesh'),
    'ColliderDesc.heightfield': ("terrain.add('hill',24,3,solid=true)", 'seeded or image heightfield baked to a static triangle collider'),
    'setAngvel': ("setAngvel('ball',[0,1,0])", 'angular velocity in radians per second'),
    'setGravityScale': ("setGravityScale('ball',.5)", 'gravity multiplier'),
    'sleep': ("sleep('ball')", 'deactivate a dynamic body'),
    'wakeUp': ("wakeUp('ball')", 'activate a dynamic body'),
    'enableCcd': ("body.put('ball',continuous=true)", 'continuous collision detection'),
    'applyImpulse': ("impulse('ball',[0,5,0])", 'world impulse'),
    'setLinvel': ("setLinvel('ball',[0,2,0])", 'world units per second'),
    'AnimationMixer': ("motion.drive('hero','speed','Idle','Walk','Run')", 'clip names and speed in world units per second'),
    'AudioListener': ("audio.distance('motor','boat','camera',1,25)", 'distance-based gain using a scene listener'),
    'PositionalAudio': ("audio.spatial('motor','boat','camera',1,25,fade=.05)", 'existing voice ID, world units, fade in seconds'),
    'JointData.revolute': ("joint.hinge('pivot','wall','arm',[0,4,0],[0,0,1],[-45,45])", 'world anchor and axis, limits in degrees'),
    'JointData.prismatic': ("joint.slider('guide','wall','lift',[0,1,0],[-1,1])", 'world axis, limits in world units'),
    'removeImpulseJoint': ("joint.remove('pivot')", 'remove an authored joint by ID'),
    'SpriteMaterial': ("sprite.add('tree','assets/tree.png')", 'sprite units, PNG or JPEG'),
    'SpotLight': ("light.spot('spot','#fff4df',2,direction=[0,-1,0])", 'linear intensity'),
    'Vector3': ('v3(1,2,3)', 'inline [1,2,3] when constant'),
    'Vector2': ('v2(1,2)', 'inline [1,2] when constant'),
    'Object3D.lookAt': ("lookAt('camera',[0,0,0])", 'active camera target in world coordinates'),
    'EffectComposer': ('post.set(bloom=.2,fxaa=true)', 'native post-processing settings'),
    'ShaderMaterial': ("surface.set('water')", 'surface preset or editable shader graph'),
    'GLTFLoader': ("assets.use('hero','pack/model')", 'indexed GLB or glTF with dependencies'),
    'RigidBodyDesc.kinematicPositionBased': ("body.kinematic('lift','box')", 'existing entity'),
    'ColliderDesc.capsule': ("collider.add('actor','capsule',radius=.3,half_height=.5)", 'world units'),
    'setTranslation': ("pos('hero',[0,2,0])", 'entity local position'),
    'setRotation': ("rot('hero',[0,90,0])", 'local Euler angles in degrees'),
    'setCcdEnabled': ("body.put('ball',continuous=true)", 'continuous collision detection'),
    'setSensor': ("body.put('gate',sensor=true)", 'trigger volume'),
    'setRestitution': ("body.put('ball',restitution=.7)", 'coefficient'),
    'setFriction': ("body.put('crate',friction=.5)", 'coefficient'),
    'setLinearDamping': ("body.put('crate',linear_damping=.1)", 'body damping'),
    'setAngularDamping': ("body.put('crate',angular_damping=.1)", 'body damping'),
    'addForce': ("force('ball',[0,2,0])", 'world force'),
    'addTorque': ("torque('ball',[0,2,0])", 'world torque'),
    'setCollisionGroups': ("body.put('crate',mask=3)", 'NodeEngine collision mask'),
    'createCharacterController': ("body.put('hero',character={'step_height':.25})", 'kinematic capsule, world units'),
    'get_scene_info': ('project.read', 'section=scene'),
    'look': ('preview.views', 'up to six cameras on one paused tick'),
    'search_assets': ('assets.search', 'indexed local assets by query, kind, pack, license or author'),
    'import_asset': ("assets.use('tree','pack/title')", 'local catalog key, inspect dependencies first'),
    'open_viewport': ('preview.play', 'native game camera'),
    'viewport_latest': ('preview.capture', 'live preview frame'),
    'viewport_capture': ('preview.capture', 'live preview frame'),
    'viewport_pick': ('scene.pick', 'normalized screen coordinates while running'),
    'search_mentions': ('assets.search', 'local asset names and tags'),
    'get_object_info': ('scene.inspect', 'id=entity ID'),
    'get_viewport_screenshot': ('preview.capture', 'live preview'),
    'search_polyhaven_assets': ('assets.search', 'local indexed library, filter by query and license'),
}

LIMITS = {
    'HemisphereLight': 'Sky and directional lighting are available. Independent sky and ground light colors require a custom setup.',
    'applyImpulseAtPoint': 'The impulse node acts on the body. An offset impulse needs an additional angular impulse.',
    'World.createVehicleController': 'Dedicated vehicle suspension and tire controller unavailable.',
    'ColliderDesc.convexHull': 'Choose a compound proxy or fit a static triangle collider.',
    'JointData.spring': 'Joint recipes currently expose hinge and slider limits.',
    'generate_3d': 'Import an existing glTF model, or author a mesh with primitives and geometry.set.',
    'generate_gaussian_world': 'No Gaussian scene generator in NodeSCP.',
    'generate_image': 'Use an external artwork tool and import the resulting image.',
    'generate_video': 'Video creation uses a separate production tool.',
    'execute_blender_code': 'Run Blender authoring in Blender and exchange assets using glTF.',
    'get_addon_status': 'Blender add-on status belongs to the Blender integration.',
    'disable_telemetry': 'Blender integration setting.',
    'record_trajectory_feedback': 'Blender integration feedback tool.',
}


def _literal(expr):
    if isinstance(expr, ast.Name) and expr.id in ('true', 'false', 'null'):
        return {'true': True, 'false': False, 'null': None}[expr.id]
    if isinstance(expr, ast.List):
        return [_literal(item) for item in expr.elts]
    if isinstance(expr, ast.Dict):
        result = {}
        for key, value in zip(expr.keys, expr.values):
            if not isinstance(key, ast.Constant) or not isinstance(key.value, str) or key.value in result:
                raise ValueError('Use unique string keys')
            result[key.value] = _literal(value)
        return result
    value = ast.literal_eval(expr)
    if value is None or type(value) in (str, int, float, bool):
        return value
    raise ValueError('Use JSON values for scene commands')


def _command(call, schema):
    name = call.func.value.id + '.' + call.func.attr
    op, fixed = SHORTCUTS.get(name, (name, {}))
    if op not in schema or (op.startswith(('node.', 'wire.')) and op != 'node.mode'):
        raise ValueError(f'Unknown scene command {name}. Check describe.')
    fields = POSITIONAL.get(op, schema[op]).split()
    keys = [k.rstrip('?') for k in fields if k.rstrip('?') not in fixed]
    if len(call.args) > len(keys):
        raise ValueError(f'{name} positional parameters: {", ".join(keys)}')
    args = dict(op=op, **fixed)
    for key, expr in zip(keys, call.args):
        args[key] = _literal(expr)
    for param in call.keywords:
        if param.arg is None or param.arg in args:
            raise ValueError(f'Use unique named parameters for {name}')
        args[param.arg] = _literal(param.value)
    return args


def parse_edit(text, schema):
    try:
        return _parse_edit(text, schema)
    except (RecursionError, OverflowError) as exc:
        raise ValueError('Scene expression too complex') from exc


def _hud_flow(stmt, schema):
    """Lower a control at the head of an action chain to a normal event."""
    if not isinstance(stmt, (ast.Expr, ast.Assign)):
        return None
    flow = stmt.value
    if not isinstance(flow, ast.BinOp) or not isinstance(flow.op, ast.RShift):
        return None
    while isinstance(flow.left, ast.BinOp) and isinstance(flow.left.op, ast.RShift):
        flow = flow.left
    source = flow.left
    if not (isinstance(source, ast.Call) and isinstance(source.func, ast.Attribute)
            and isinstance(source.func.value, ast.Name) and source.func.value.id == 'hud'):
        return None
    events = {'button': 'click', 'iconButton': 'click', 'input': 'change', 'check': 'change'}
    if source.func.attr not in events:
        raise ValueError('Start a HUD action chain with a button, iconButton, input or check')
    control = _command(source, schema)
    if not isinstance(control.get('id'), str):
        raise ValueError('Expected a HUD control ID')
    widget = control.get('template', 'hud')
    if not isinstance(widget, str):
        raise ValueError('Expected a HUD template ID')
    flow.left = ast.Call(func=ast.Name(id=events[source.func.attr], ctx=ast.Load()),
                         args=[ast.Constant(widget), ast.Constant(control['id'])], keywords=[])
    return control


def _parse_edit(text, schema):
    """Never evaluate code. Reuse the graph parser for consecutive graph statements."""
    if len(text) > SCHEMA['max_chars']:
        raise ValueError('Expected up to 16384 characters of edit text')
    if not re.search(r'\.\w+\s*\(|\bvars\s*\(|\bdef\s+', text):
        return [dict(op='graph', code=text)]
    try:
        statements = ast.parse(text.strip()).body
    except SyntaxError as exc:
        raise ValueError(f'Line {exc.lineno}: {exc.msg}') from exc
    result, graph = [], []
    for stmt in statements:
        try:
            control = _hud_flow(stmt, schema)
        except (TypeError, ValueError) as exc:
            raise ValueError(f'Line {stmt.lineno}: {exc}') from exc
        if control:
            if graph:
                result.append(dict(op='graph', code='\n'.join(graph)))
                graph.clear()
            result.append(control)
        call = stmt.value if isinstance(stmt, ast.Expr) else None
        variables = (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                     and call.func.id == 'vars')
        if isinstance(stmt, ast.FunctionDef) or variables or (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                         and isinstance(call.func.value, ast.Name)):
            if graph:
                result.append(dict(op='graph', code='\n'.join(graph)))
                graph.clear()
            try:
                if isinstance(stmt, ast.FunctionDef):
                    if 'function.add' not in schema:
                        raise ValueError('Function definitions are unavailable here')
                    result.append(dict(op='function.add', code=ast.unparse(stmt)))
                elif variables:
                    names = {kw.arg for kw in call.keywords}
                    if call.args or not names or None in names or len(names) != len(call.keywords):
                        raise ValueError('Expected vars(score=0,lives=3)')
                    for kw in call.keywords:
                        value = _literal(kw.value)
                        if isinstance(value, (str, bool)):
                            value = dict(type='string' if isinstance(value, str) else 'bool', value=value)
                        result.append(dict(op='variable.set', name=kw.arg, value=value))
                else:
                    result.append(_command(call, schema))
            except (TypeError, ValueError) as exc:
                raise ValueError(f'Line {stmt.lineno}: {exc}') from exc
        else:
            graph.append(ast.unparse(stmt))
    if graph:
        result.append(dict(op='graph', code='\n'.join(graph)))
    return result
