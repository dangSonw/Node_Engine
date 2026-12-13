"""Scene-space vegetation stamps and collision authoring for static geometry."""
from copy import deepcopy
from hashlib import file_digest, sha256
from math import cos, pi, radians, sin
from random import Random
from uuid import uuid4

import numpy as np

from .assets import model_dependencies
from .mesh_bake import box_proxy, read_geometry, world_transform
from .projects import project_child
from .scene import entity, validate_scene


def mesh_signature(root, path):
    digest = sha256(path.encode())
    for file in model_dependencies(project_child(root, path)):
        with file.open('rb') as stream:
            digest.update(file_digest(stream, 'sha256').digest())
    return digest.hexdigest()


def batch_colliders(root, scene, ids):
    after = deepcopy(scene)
    cache = {}
    for eid in ids:
        item = entity(after, eid)
        mesh = item.get('mesh')
        if not mesh:
            raise ValueError('Select mesh instances to fit their colliders.')
        if mesh not in cache:
            shape = box_proxy(read_geometry(root, item))
            shape['mask'] = 2
            cache[mesh] = shape, mesh_signature(root, mesh)
        item['layer'] = 1
        item['rigid_body'], item['collider_source'] = deepcopy(cache[mesh])
    return validate_scene(after)


def paint(root, scene, surface, model, center, *, radius, density, seed, slope, low, high):
    if low > high or radius <= 0 or density <= 0:
        raise ValueError('Check brush radius, density and elevation range.')
    count = max(1, round(pi * radius**2 * density))
    if count > 1024:
        raise ValueError('Reduce brush radius or density to at most 1024 samples per stamp.')
    item = entity(scene, surface)
    mesh = read_geometry(root, item)
    mesh.apply_transform(world_transform(scene, item))
    tri = np.asarray(mesh.triangles)
    a, b, c = tri[:, 0], tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    normals = np.cross(b, c)
    mask = (np.abs(normals[:, 1]) > 1e-10) & (np.abs(normals[:, 1]) >= np.linalg.norm(normals, axis=1)*cos(radians(slope)))
    a, b, c = a[mask], b[mask], c[mask]
    det = b[:, 0]*c[:, 2] - b[:, 2]*c[:, 0]
    rng = Random(seed)
    group = uuid4().hex
    made = []
    for _ in range(count):
        angle, r = rng.random()*2*pi, radius*rng.random()**.5
        x, z = center[0]+r*cos(angle), center[2]+r*sin(angle)
        dx, dz = x-a[:, 0], z-a[:, 2]
        u = (dx*c[:, 2]-dz*c[:, 0])/det
        v = (b[:, 0]*dz-b[:, 2]*dx)/det
        valid = (u >= 0) & (v >= 0) & (u+v <= 1)
        if not np.any(valid):
            continue
        heights = (a[:, 1]+u*b[:, 1]+v*c[:, 1])[valid]
        y = float(heights[np.argmin(abs(heights-center[1]))])
        if low <= y <= high:
            made.append(dict(id=uuid4().hex, name=f'{model.rsplit("/",1)[-1]} {len(made)+1}', mesh=model,
                             parent=group, position=[x,y,z], rotation=[0,rng.random()*360,0], scale=[1,1,1], tags=[scene.get('features',{}).get('3d',{}).get('wind',{}).get('tag','wind')]))
    if not made:
        raise ValueError('No terrain samples matched the slope and elevation limits.')
    after = deepcopy(scene)
    after['entities'].append(dict(id=group, name='Vegetation stamp', position=[0,0,0], rotation=[0,0,0],
                                  scale=[1,1,1], brush_seed=seed))
    after['entities'].extend(made)
    return validate_scene(after), group


def terrain_edges(body):
    edges = []
    for part in (body or {}).get('parts', []):
        if part['shape'] != 'mesh':
            continue
        import trimesh
        pose = np.eye(4)
        if body['shape'] == 'compound':
            pose = trimesh.transformations.quaternion_matrix(part['rotation'])
            pose[:3, 3] = part['position']
        vertices = trimesh.transform_points(part['vertices'], pose).tolist()
        faces = part['triangles']
        stride = max(1, (len(faces)+4095)//4096)
        seen = set()
        for a,b,c in faces[::stride]:
            for i,j in ((a,b),(b,c),(c,a)):
                key = tuple(sorted((i,j)))
                if key not in seen:
                    seen.add(key)
                    edges.append([vertices[i],vertices[j]])
    return edges
