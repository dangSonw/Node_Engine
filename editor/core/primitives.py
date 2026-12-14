"""Portable unit meshes for scene authoring and native glTF rendering."""
import base64
import hashlib
import json
from math import cos, sin, pi, tau
import struct

from .document import write_text_if_changed
from .projects import project_child
from .registry import ROOT


POLYHEDRA = ('Tetrahedron', 'Octahedron', 'Dodecahedron', 'Icosahedron')
FIXED_SHAPES = ('Box', 'Plane', 'Quad', *POLYHEDRA)
SHAPES = ('Box','Sphere','Cylinder','Cone','Capsule','Torus','Plane','Quad', *POLYHEDRA)


def _polyhedron(shape):
    """Generate a flat-shaded solid. Its dual supplies the face normals."""
    from itertools import product
    import numpy as np

    signs = (-1, 1)
    cube = np.array(list(product(signs, repeat=3)), dtype=float)
    if shape == 'Tetrahedron':
        vertices = cube[cube.prod(axis=1) > 0]
        directions = -vertices
    elif shape == 'Octahedron':
        vertices = np.vstack((np.eye(3), -np.eye(3)))
        directions = cube
    else:
        phi = (1 + 5**.5) / 2
        def rings(y, z):
            return np.array([np.roll([0, a*y, b*z], rotation)
                             for rotation in range(3) for a, b in product(signs, repeat=2)])
        vertices = np.vstack((cube, rings(1/phi, phi)))
        directions = rings(phi, 1)
        if shape == 'Icosahedron':
            vertices, directions = directions, vertices
    vertices *= .5 / np.linalg.norm(vertices[0])
    positions, normals, uv, indices = [], [], [], []
    for direction in directions:
        normal = direction / np.linalg.norm(direction)
        projection = vertices @ normal
        face = vertices[projection >= projection.max() - 1e-9]
        local = face - face.mean(axis=0)
        tangent = local[0] / np.linalg.norm(local[0])
        angles = np.arctan2(local @ np.cross(normal, tangent), local @ tangent)
        start = len(positions)
        for i in angles.argsort():
            positions.append(face[i].tolist())
            normals.append(normal.tolist())
            uv.append((.5 + .5*cos(angles[i]), .5 - .5*sin(angles[i])))
        for i in range(1, len(face)-1):
            indices.extend((start, start+i, start+i+1))
    return mesh_document(shape, positions, normals, uv, indices)


def _rings(shape, sides):
    """Return (radius, height, radial normal, vertical normal) from bottom to top."""
    if shape == 'Cylinder':
        return [(0,-.5,0,-1),(.5,-.5,0,-1),(.5,-.5,1,0),(.5,.5,1,0),(.5,.5,0,1),(0,.5,0,1)]
    if shape == 'Cone':
        return [(0,-.5,0,-1),(.5,-.5,0,-1),(.5,-.5,2/5**.5,1/5**.5),(0,.5,2/5**.5,1/5**.5)]
    if shape == 'Torus':
        steps=max(8,sides//2)
        return [(.35+.15*cos(tau*i/steps),.15*sin(tau*i/steps),cos(tau*i/steps),sin(tau*i/steps))
                for i in range(steps+1)]
    radius=.25 if shape=='Capsule' else .5
    rings=[]
    steps=max(4,sides//4)
    for sign in (-1,1):
        center=sign*.25 if shape=='Capsule' else 0.
        for i in range(steps+1):
            angle=(i/steps+(sign-1)/2)*pi/2
            rings.append((max(0,radius*cos(angle)),center+radius*sin(angle),cos(angle),sin(angle)))
    return rings


def primitive_gltf(shape,sides=32):
    if shape not in SHAPES or type(sides) is not int or not 3<=sides<=128:
        raise ValueError('Expected a built-in shape and 3–128 radial segments.')
    if shape in POLYHEDRA:
        return _polyhedron(shape)
    if shape=='Box':
        path=ROOT/'templates/games/isometric_snake_3d/assets/cube.gltf'
        return json.loads(path.read_text('utf-8'))
    positions=[]; normals=[]; uv=[]; indices=[]
    if shape in ('Plane','Quad'):
        positions=[(-.5,0,.5),(.5,0,.5),(.5,0,-.5),(-.5,0,-.5)]
        normal=(0,1,0)
        if shape=='Quad':
            positions=[(x,-z,0) for x,_,z in positions]
            normal=(0,0,1)
        normals=[normal]*4; uv=[(0,1),(1,1),(1,0),(0,0)]; indices=[0,1,2,0,2,3]
    else:
        rings=_rings(shape,sides)
        for row,(radius,y,nr,ny) in enumerate(rings):
            for i in range(sides+1):
                angle=tau*i/sides
                positions.append((radius*cos(angle),y,radius*sin(angle)))
                normals.append((nr*cos(angle),ny,nr*sin(angle)))
                uv.append((i/sides,1-row/(len(rings)-1)))
            if row==0: continue
            previous_radius,previous_y=rings[row-1][:2]
            if (radius,y)==(previous_radius,previous_y): continue
            for i in range(sides):
                low=(row-1)*(sides+1)+i
                high=low+sides+1
                if radius>1e-8: indices.extend((low,high,high+1))
                if previous_radius>1e-8: indices.extend((low,high+1,low+1))
    return mesh_document(shape,positions,normals,uv,indices,double_sided=shape in ('Plane','Quad'))


def mesh_document(name,positions,normals,uv,indices,*,double_sided=False,colors=None):
    blob=bytearray(); views=[]; accessors=[]
    def stream(rows,fmt,kind,component,target):
        start=len(blob)
        pack=struct.Struct('<'+fmt)
        for row in rows: blob.extend(pack.pack(*row))
        views.append(dict(buffer=0,byteOffset=start,byteLength=len(blob)-start,target=target))
        accessors.append(dict(bufferView=len(views)-1,componentType=component,count=(len(blob)-start)//pack.size,type=kind))
    stream(positions,'3f','VEC3',5126,34962)
    accessors[0].update(min=list(map(min,zip(*positions))),max=list(map(max,zip(*positions))))
    stream(normals,'3f','VEC3',5126,34962)
    stream(uv,'2f','VEC2',5126,34962)
    attributes=dict(POSITION=0,NORMAL=1,TEXCOORD_0=2)
    if colors is not None:
        attributes['COLOR_0']=len(accessors)
        stream(colors,'3f','VEC3',5126,34962)
    index_accessor=len(accessors)
    wide=len(positions)>65535
    stream(((i,) for i in indices),'I' if wide else 'H','SCALAR',5125 if wide else 5123,34963)
    uri='data:application/octet-stream;base64,'+base64.b64encode(blob).decode('ascii')
    return dict(asset=dict(version='2.0',generator='NodeEngine'),scene=0,scenes=[dict(nodes=[0])],
                nodes=[dict(mesh=0,name=name)],meshes=[dict(primitives=[dict(
                    attributes=attributes,indices=index_accessor,material=0)])],
                materials=[dict(doubleSided=double_sided)],buffers=[dict(uri=uri,byteLength=len(blob))],
                bufferViews=views,accessors=accessors)


def primitive_file(shape,sides=32):
    """Return the project path and glTF text without writing a file."""
    model=primitive_gltf(shape,sides)
    model['asset']['extras']={'shape':shape,'segments':32 if shape in FIXED_SHAPES else sides}
    return _mesh_file('primitives',shape.lower(),model)


def _mesh_file(folder,name,model):
    data=json.dumps(model,separators=(',',':'))
    digest=hashlib.sha256(data.encode()).hexdigest()[:16]
    return f'assets/{folder}/{name}-{digest}.gltf',data


def primitive_asset(root,shape,sides=32):
    return _write_mesh(root,*primitive_file(shape,sides))


def store_mesh(root,folder,name,model):
    return _write_mesh(root,*_mesh_file(folder,name,model))


def _write_mesh(root,relative,data):
    target=project_child(root,relative)
    if target.exists() and target.read_text('utf-8')!=data:
        raise ValueError(f'Generated primitive asset was modified: {relative}')
    write_text_if_changed(target,data)
    return relative


def primitive_settings(root,relative):
    if not relative.startswith('assets/primitives/'): return None
    path=project_child(root,relative)
    if not path.is_file() or path.stat().st_size>8*1024*1024: return None
    model=json.loads(path.read_text('utf-8'))
    shape=path.stem.split('-')[0].title()
    settings=model.get('asset',{}).get('extras',{})
    shape=settings.get('shape',shape)
    segments=settings.get('segments',32)
    if shape in SHAPES and type(segments) is int and 3<=segments<=128:
        return shape,segments


def setup_sandbox(path,manifest):
    from PySide6.QtGui import QColor,QImage
    from .camera import default_camera
    from .document import default_scene,save_json
    from .materials import new_asset
    from .physics import default_body
    scene=default_scene()
    cube=scene['entities'][0]
    mesh=primitive_asset(path.parent,'Box')
    material=new_asset('Turquoise')
    material['color']=[.08,.53,.65]
    scene['material_assets']=[material]
    cube.update(id='cube',name='Cube',mesh=mesh,position=[0,.5,0],
                material={'asset':material['id'],'overrides':{}},rigid_body=dict(default_body(),motion='static'))
    floor='assets/models/ground.gltf'
    grid=QImage(256,256,QImage.Format_RGB32)
    grid.fill(QColor('#374653'))
    for pixel in range(256):
        for line in range(0,256,32):
            grid.setPixelColor(pixel,line,QColor('#697784'))
            grid.setPixelColor(line,pixel,QColor('#697784'))
    if not grid.save(str(path.parent/'assets/models/grid.png')):
        raise OSError('Cannot write the sandbox grid texture.')
    ground=primitive_gltf('Plane')
    ground.update(images=[dict(uri='grid.png')],textures=[dict(source=0)])
    ground['materials'][0]['pbrMetallicRoughness']=dict(baseColorTexture=dict(index=0),metallicFactor=0.,roughnessFactor=1.)
    save_json(path.parent/floor,ground)
    scene['entities'].extend([
        dict(id='ground',name='Ground',mesh=floor,position=[0,0,0],scale=[8,1,8],rotation=[0,0,0]),
        dict(id='camera',name='Game camera',position=[3,2.5,4],rotation=[-22,37,0],scale=[1,1,1],camera=default_camera())])
    scene['active_camera']='camera'
    scene['features']={'3d':{'lights':[{'kind':'directional','intensity':1.5}]}}
    manifest['assets']=[mesh,floor,'assets/models/grid.png']
    save_json(path.parent/'scenes/main.json',scene)
