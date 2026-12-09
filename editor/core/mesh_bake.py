"""Static mesh processing in the editor. Baked assets use the runtime glTF format."""
import math

import fast_simplification
import manifold3d
import numpy as np
import trimesh

from .assets import model_dependencies, model_document
from .physics import default_body
from .primitives import mesh_document, store_mesh
from .projects import project_child
from .scene import create_entity, entity, set_entity_property, validate_scene


def read_geometry(root, item):
    path = project_child(root, item['mesh'])
    doc = model_document(path)
    if doc.get('skins') or doc.get('animations') or any(
            primitive.get('targets') for mesh in doc['meshes'] for primitive in mesh['primitives']):
        raise ValueError('Bake a static mesh or a rest-pose copy first.')
    model_dependencies(path)
    mesh = trimesh.load_scene(path, process=False, skip_materials=True).to_geometry()
    if not isinstance(mesh, trimesh.Trimesh) or not len(mesh.faces) or not np.isfinite(mesh.vertices).all():
        raise ValueError('A finite triangle mesh is required.')
    if mesh.faces.min() < 0 or mesh.faces.max() >= len(mesh.vertices):
        raise ValueError('Mesh contains an invalid triangle index.')
    return mesh


def world_transform(scene, item):
    by_id = {row['id']: row for row in scene['entities']}
    result = np.eye(4)
    while item:
        x, y, z = map(math.radians, item['rotation'])
        local = trimesh.transformations.euler_matrix(y, x, z, 'ryxz')
        local[:3, :3] *= item['scale']
        local[:3, 3] = item['position']
        result = local @ result
        item = by_id.get(item.get('parent'))
    return result


def bake_geometry(root, name, vertices, faces):
    vertices = np.asarray(vertices, dtype=np.float64)
    faces = np.asarray(faces)
    if not len(faces) or not np.isfinite(vertices).all():
        raise ValueError('Operation produced no drawable mesh.')
    edges = vertices[faces[:, 1:]] - vertices[faces[:, 0, None]]
    face_normals = np.cross(edges[:, 0], edges[:, 1])
    normals = np.zeros_like(vertices)
    for column in faces.T:
        np.add.at(normals, column, face_normals)
    lengths = np.linalg.norm(normals, axis=1, keepdims=True)
    np.divide(normals, lengths, out=normals, where=lengths > 0)
    model = mesh_document(name, vertices.tolist(), normals, np.zeros((len(vertices), 2)), faces.ravel())
    return store_mesh(root, 'procedural', name.lower(), model)


def solid(root, scene, item):
    mesh = read_geometry(root, item)
    mesh.apply_transform(world_transform(scene, item))
    raw = manifold3d.Mesh64(np.array(mesh.vertices), np.array(mesh.faces, dtype=np.uint64))
    try:
        return manifold3d.Manifold(raw.merge())
    except manifold3d.ManifoldError as error:
        raise ValueError(f'{item["name"]} must be a closed, consistently wound solid ({error}).') from error


def bake_boolean(root, scene, left, right, operation, hide):
    if left == right:
        raise ValueError('Select two different mesh entities.')
    a = solid(root, scene, entity(scene, left))
    b = solid(root, scene, entity(scene, right))
    if operation == 'Union':
        result = a + b
    elif operation == 'Subtract':
        result = a - b
    elif operation == 'Intersect':
        result = a ^ b
    else:
        raise ValueError('Unknown solid operation.')
    if result.is_empty():
        raise ValueError('The result is empty. Check the operands and their positions.')
    geometry = result.to_mesh64()
    vertices = geometry.vert_properties[:, :3]
    center = (vertices.max(axis=0) + vertices.min(axis=0)) / 2
    asset = bake_geometry(root, operation, vertices - center, geometry.tri_verts)
    after, eid = create_entity(scene, operation, asset)
    output = entity(after, eid)
    output['position'] = center.tolist()
    if entity(after, left).get('material'):
        from copy import deepcopy
        output['material'] = deepcopy(entity(after, left)['material'])
    if hide:
        for operand in (left, right):
            after = set_entity_property(after, operand, 'visible', False)
    return validate_scene(after), eid


def simplified_asset(root, mesh, percent):
    if not 0 < percent < 100:
        raise ValueError('Choose a target below 100 percent.')
    # Weld position duplicates before edge collapses, including glTF UV seams.
    vertices, weld = np.unique(mesh.vertices, axis=0, return_inverse=True)
    faces = weld[mesh.faces].astype(np.int32)
    target = max(1, round(len(faces)*percent/100))
    points, reduced = fast_simplification.simplify(vertices, faces, target_count=target)
    if not len(reduced) or len(reduced) >= len(faces):
        raise ValueError('This mesh could not be reduced at the selected target.')
    return bake_geometry(root, 'LOD', points, reduced), len(reduced)


def box_proxy(mesh, old=None):
    low, high = mesh.bounds
    half = np.maximum((high-low)/2, .001).tolist()
    center = (high+low)/2
    body = dict(old or dict(default_body(), motion='static'))
    body.pop('parts', None)
    body.pop('character', None)
    body.update(shape='box', half_extents=half)
    if np.max(np.abs(center)) > 1e-8:
        body.update(shape='compound', parts=[dict(shape='box', position=center.tolist(),
                    rotation=[1,0,0,0], half_extents=half, radius=.5, half_height=.5, vertices=[], triangles=[])])
    return body
