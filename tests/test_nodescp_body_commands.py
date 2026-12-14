"""Check rigid assemblies through the NodeSCP parser, editor and native replay."""
import math

import pytest

from editor.core.document import load_project
from editor.core.registry import ROOT
from editor.core.scene import entity
from tests.test_nodescp import request
from tests.test_nodescp_graph_text import editor


ASSEMBLY = """
mesh.box('cart',[0,5,0],[2,2,2])
body.dynamic('cart','box',mass=3)
mesh.box('handle',[0,1,0],[.1,.1,2],parent='cart',rotation=[0,90,0])
body.dynamic('handle','box',mass=1)
mesh.sphere('lamp',[0,0,1],[.4,.4,.4],parent='cart')
body.dynamic('lamp','sphere',mass=.5)
"""
WELD = "body.weld('cart',['handle','lamp'],surface='Wood')"


def test_assembly_compiles_and_survives_undo_and_reopen(editor):
    window, service = editor
    service.dispatch('edit.apply', dict(revision=service.revision(), operations=ASSEMBLY))
    revision = service.revision()
    params = dict(revision=revision, operations=WELD)
    preview = service.dispatch('edit.preview', params)
    assert service.revision() == revision
    result = service.dispatch('edit.apply', params)
    assert result['elements'] == preview['elements']
    body = entity(window.scene, 'cart')['rigid_body']
    assert (body['mass'], body['friction'], body['restitution']) == (4.5, .55, .25)
    base, handle, lamp = body['parts']
    assert base['rotation'] == [1, 0, 0, 0]
    assert handle['rotation'] == pytest.approx([math.sqrt(.5), 0, math.sqrt(.5), 0])
    assert handle['position'] == [0, 1, 0]
    assert handle['half_extents'] == [.05, .05, 1]
    assert lamp['radius'] == .2
    assert 'rigid_body' not in entity(window.scene, 'lamp')
    window.actions['Undo'].trigger()
    assert service.revision() == revision
    assert entity(window.scene, 'lamp')['rigid_body']['mass'] == .5
    window.actions['Redo'].trigger()
    service.dispatch('project.save', dict(revision=service.revision()))
    scene = load_project(window.project_path)[2]
    assert entity(scene, 'cart')['rigid_body'] == body
    assert entity(scene, 'handle')['parent'] == 'cart'
    assert not entity(scene, 'handle').get('rigid_body')


def test_density_uses_world_volume_with_primitive_and_compound_colliders(editor):
    window, service = editor
    params = dict(revision=service.revision(), operations=ASSEMBLY + """
body.put('handle',density=5)
body.put('lamp',density=10,surface='Ice',friction=.2)
mesh.box('actor')
body.dynamic('actor','capsule',radius=.4,half_height=.75,density=2)
""")
    service.dispatch('edit.apply', params)
    assert entity(window.scene, 'handle')['rigid_body']['mass'] == pytest.approx(.8)
    lamp = entity(window.scene, 'lamp')['rigid_body']
    assert lamp['mass'] == pytest.approx(10 * 4 * math.pi * .4**3 / 3)
    assert (lamp['friction'], lamp['restitution']) == (.2, .05)
    mass = entity(window.scene, 'actor')['rigid_body']['mass']
    assert mass == pytest.approx(2 * math.pi * .4**2 * (1.5 + 4 * .4 / 3))
    service.dispatch('edit.apply', dict(revision=service.revision(),
                     operations="body.weld('cart',['handle','lamp'],density=25)"))
    assert entity(window.scene, 'cart')['rigid_body']['mass'] == pytest.approx(
        25 * (8 + .16 + 4 * math.pi * .4**3 / 3))


def test_invalid_assembly_preserves_all_entities(editor):
    _, service = editor
    revision = service.revision()
    for operation in ("body.weld('cart',['handle','handle'])", "body.weld('cart',['lamp','missing'])",
                      "body.weld('lamp',['handle'])", "body.weld('cart',['lamp'],mass=1,density=1)",
                      "body.put('cart',surface='Bad')", "body.put('cart',density=false)",
                      "body.put('lamp',sensor=true);" + WELD):
        with pytest.raises(ValueError):
            service.dispatch('edit.apply', dict(revision=revision, operations=ASSEMBLY + operation))
        assert service.revision() == revision


def test_empty_root_gets_only_the_selected_child_colliders(editor):
    window, service = editor
    operations = """
mesh.box('root')
mesh.box('stem',[0,2,0],[2,2,2],parent='root')
body.dynamic('stem','capsule',radius=.2,half_height=.4)
body.weld('root',['stem'],mass=8)
"""
    service.dispatch('edit.apply', dict(revision=service.revision(), operations=operations))
    body = entity(window.scene, 'root')['rigid_body']
    assert (body['shape'], body['mass']) == ('compound', 8)
    stem, = body['parts']
    assert (stem['shape'], stem['radius'], stem['half_height']) == ('capsule', .4, .8)


@pytest.mark.skipif(not (ROOT/'build/node_preview.exe').is_file(), reason='Native replay required')
def test_native_assembly_uses_one_moving_body(app, editor):
    window, service = editor
    reply = request(app, service.endpoint, 'preview.replay', revision=service.revision(),
                    frames=15, draft=ASSEMBLY + WELD)
    assert 'result' in reply, reply
    bodies = reply['result']['physics']['bodies']
    assert set(bodies) == {'cart'}
    assert bodies['cart']['shape'] == 'compound'
    entities = reply['result']['entities']
    assert entities['cart']['position'][1] < 5
    assert entities['handle']['position'] == [0, 1, 0]
    assert not window.dirty
