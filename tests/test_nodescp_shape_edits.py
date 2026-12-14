"""Atomic geometry recipes through the actual editor plugin."""
from copy import deepcopy

import numpy as np
import pytest

from editor.core.document import load_project
from editor.core.mesh_bake import read_geometry, world_transform
from editor.core.mesh_direct import open_mesh
from editor.core.scene import entity
from tests.test_nodescp import request
from tests.test_nodescp_scene_commands import editor


CUT = """
mesh.box('wall',[0,1,0],[3,2,1])
mesh.box('door',[.05,.7,0],[1,1.6,2])
transform.snap('door',.25,'xz')
mesh.boolean('cut','wall','door','subtract',hide=true)
"""


def test_boolean_rebuild_native_and_undo(editor, app):
    window, service = editor
    root = window.project_path.parent
    args = dict(revision=service.revision(), operations=CUT)
    preview = request(app, service.endpoint, 'edit.preview', **args)['result']
    paths = preview['changes']['files']['added']
    assert len(paths) == 2 and all(not (root / name).exists() for name in paths)
    result = request(app, service.endpoint, 'edit.apply', **args)['result']
    assert result['elements'] == preview['elements']
    assert not entity(window.scene, 'wall')['visible']
    old = entity(window.scene, 'cut')['mesh']
    assert read_geometry(root, entity(window.scene, 'cut')).volume == pytest.approx(4.5)
    window.actions['Undo'].trigger()
    assert service.revision() == args['revision']
    window.actions['Redo'].trigger()
    assert service.dispatch('project.save', dict(revision=service.revision()))['saved']
    assert window.open_project(window.project_path)
    assert entity(window.scene, 'cut')['boolean_recipe']['left'] == 'wall'
    updated = service.dispatch('edit.apply', dict(revision=service.revision(),
        operations="entity.put('door',{'position':[.25,.7,0]});mesh.boolean('cut')"))
    assert entity(window.scene, 'cut')['mesh'] != old and (root / old).is_file()
    window.actions['Undo'].trigger()
    assert entity(window.scene, 'cut')['mesh'] == old
    window.actions['Redo'].trigger()
    assert service.revision() == updated['revision']


def test_mesh_uv_staged_copy_undo_redo_reopen_and_fingerprint(editor):
    window, service = editor
    root = window.project_path.parent
    params = dict(revision=service.revision(), operations="""
mesh.quad('tile')
mesh.quad('reference')
mesh.uv('tile',[2,1],90,[.25,.5])
mesh.uv('tile',offset=[.25,0])
""")
    preview = service.dispatch('edit.preview', params)
    paths = preview['changes']['files']['added']
    assert len(paths) == 2 and all(not (root / path).exists() for path in paths)
    applied = service.dispatch('edit.apply', params)
    assert applied['elements'] == preview['elements']
    tile = entity(window.scene, 'tile')['mesh']
    original = entity(window.scene, 'reference')['mesh']
    assert tile != original and tile.endswith('.glb')
    mesh = open_mesh(root, tile)
    u, v = open_mesh(root, original).uv.T
    assert np.allclose(mesh.uv, np.column_stack((1.5 - v, 2 * u)))
    window.actions['Undo'].trigger()
    assert service.revision() == params['revision']
    window.actions['Redo'].trigger()
    assert service.revision() == applied['revision']
    assert window.save_project() and window.open_project(window.project_path)
    assert entity(window.scene, 'tile')['mesh'] == tile
    assert entity(window.scene, 'reference')['mesh'] == original
    revision = service.revision()
    for option in ("source='stale'", 'rotation=true', 'scale=[1,0]', 'offset=[0]', 'pivot=null', 'scale=1000000'):
        with pytest.raises(ValueError):
            service.dispatch('edit.apply', dict(revision=revision, operations=f"mesh.uv('tile',{option})"))
        assert service.revision() == revision
    valid = f"mesh.uv('tile',scale=.5,source='{mesh.digest.hex()}')"
    assert service.dispatch('edit.preview', dict(revision=revision, operations=valid))['valid']


def test_pivot_world_space_parent_grid_and_mesh_collider(editor, app):
    window, service = editor
    root = window.project_path.parent
    code = """
entity.put('p',{'position':[.25,0,0],'rotation':[0,90,0]})
mesh.box('child',[.6,1,.1],parent='p')
transform.snap('child',1,'xz')
mesh.pivot('child','base')
collider.fit('child')
mesh.box('ground',[0,-1,0])
collider.fit('ground','mesh')
"""
    params = dict(revision=service.revision(), operations=code)
    preview = service.dispatch('edit.preview', params)
    result = service.dispatch('edit.apply', params)
    assert result['elements'] == preview['elements']
    item = entity(window.scene, 'child')
    assert item['rigid_body']['parts'][0]['position'] == pytest.approx([0,.5,0])
    assert world_transform(window.scene, item)[:3, 3] == pytest.approx([0, .5, -1])
    mesh = read_geometry(root, item)
    mesh.apply_transform(world_transform(window.scene, item))
    assert mesh.bounds.mean(axis=0) == pytest.approx([0, 1, -1])
    assert entity(window.scene, 'ground')['rigid_body']['shape'] == 'mesh'
    assert service.dispatch('project.save', dict(revision=service.revision()))['saved']
    assert entity(load_project(window.project_path)[2], 'child') == item
    if window.preview_executable():
        reply = request(app, service.endpoint, 'preview.replay', frames=3, revision=service.revision())
        assert 'result' in reply, reply


def test_invalid_recipes_and_commit_failure_leave_project_clean(editor, monkeypatch):
    window, service = editor
    root = window.project_path.parent
    before = deepcopy(window.scene)
    files = set(root.rglob('*'))
    for code in ("transform.snap('wall',0)", "mesh.boolean('wall','wall','door')",
                 "collider.fit('door','mesh')", "mesh.boolean('loop','door','loop')",
                 "entity.put('door',{'parent':'door'});transform.snap('door')"):
        with pytest.raises(ValueError):
            service.dispatch('edit.apply', dict(revision=service.revision(), operations=CUT+code))
        assert before == window.scene and set(root.rglob('*')) == files

    def fail(*args):
        raise ValueError('commit failed')

    monkeypatch.setattr('editor.plugins.authoring.commit_batch', fail)
    with pytest.raises(ValueError, match='commit failed'):
        service.dispatch('edit.apply', dict(revision=service.revision(), operations=CUT))
    assert before == window.scene and set(root.rglob('*')) == files
