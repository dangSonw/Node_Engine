"""Bake independently editable copies of a mesh entity in its parent's space."""
from copy import deepcopy
from math import cos, sin, tau
from uuid import uuid4

from .scene import entity, finite_number, validate_scene


def array_offsets(pattern, count, rows, spacing, radius):
    if type(count) is not int or type(rows) is not int or count < 1 or rows < 1:
        raise ValueError('Array dimensions must be positive integers.')
    if len(spacing) != 3 or not all(finite_number(v) for v in spacing) or not finite_number(radius):
        raise ValueError('Array dimensions must be finite.')
    total = count * rows if pattern == 'Grid' else count
    if not 2 <= total <= 4096:
        raise ValueError('Choose between 2 and 4096 items including the source.')
    if pattern == 'Line':
        return [tuple(i*s for s in spacing) for i in range(1, count)]
    if pattern == 'Grid':
        return [(col*spacing[0], 0, row*spacing[2]) for row in range(rows)
                for col in range(count) if row or col]
    if pattern == 'Ring' and radius > 0:
        # Item zero stays where the author placed it, on the positive-X rim.
        return [(radius*(cos(tau*i/count)-1), 0, radius*sin(tau*i/count)) for i in range(1, count)]
    raise ValueError('Choose a line, grid or ring with a positive radius.')


def mesh_array(scene, eid, pattern, count, rows, spacing, radius):
    source = entity(scene, eid)
    if not source.get('mesh'):
        raise ValueError('Select a mesh entity to create an array.')
    offsets = array_offsets(pattern, count, rows, spacing, radius)
    if len(offsets) + len(scene['entities']) > 65536:
        raise ValueError('Array exceeds the scene entity limit.')
    result = deepcopy(scene)
    names = {e.get('name', e['id']) for e in scene['entities']}
    prefix = source.get('name', eid)
    suffix = 2
    for offset in offsets:
        name = f'{prefix} {suffix}'
        while name in names:
            suffix += 1
            name = f'{prefix} {suffix}'
        names.add(name)
        suffix += 1
        copy = deepcopy(source)
        copy.update(id=uuid4().hex, name=name, position=[p+d for p,d in zip(source['position'], offset)])
        result['entities'].append(copy)
        if eid in result.get('entity_variables', {}):
            result['entity_variables'][copy['id']] = deepcopy(scene['entity_variables'][eid])
    return validate_scene(result)
