"""Joint authoring, endpoint lifetime, solver limits and native continuation."""
from copy import deepcopy
import os

import pytest

from editor.core.document import load_project
from editor.core.physics import scene_joints
from editor.core.registry import ROOT
from editor.core.scene import delete_entity, set_entity_property, validate_scene
from editor.ui.physics import JointDialog
from tests.test_nodescp import request
from tests.test_nodescp_graph_text import editor


BODIES = """
entity.put('wall', {'position':[0,4,0]})
body.fixed('wall','box')
entity.put('pendulum', {'position':[1,4,0]})
body.dynamic('pendulum','box')
entity.put('lift', {'position':[3,2,0]})
body.dynamic('lift','box')
"""

JOINTS = """
joint.hinge('pivot','wall','pendulum',[0,4,0],[0,0,2],[-45,45])
joint.slider('rail','wall','lift',[0,1,0],[-.75,.75])
"""

SAVE = """
opened=start>>opensavestorage('joint-restoration')>>saveslotexists('demo')
restoring=opened>>branch(opened.value)
restoring.true>>loadgame('demo')
onkeypressed('S')>>savegame('demo')
"""


def test_joint_authoring_lifecycle(editor):
    window, service = editor
    revision = service.revision()
    params = dict(revision=revision, operations=BODIES + JOINTS + SAVE)
    staged = service.dispatch('edit.preview', params)
    assert staged['changes']['features_3d']['added'] == ['joints']
    assert service.revision() == revision
    result = service.dispatch('edit.apply', params)
    assert staged['elements'] == result['elements']
    window.actions['Undo'].trigger()
    assert service.revision() == revision
    window.actions['Redo'].trigger()
    service.dispatch('project.save', dict(revision=result['revision']))
    scene = load_project(window.project_path)[2]
    assert scene_joints(scene) == scene_joints(window.scene)
    pivot, rail = scene_joints(scene)
    assert pivot['anchor'] == [0,4,0] and rail['limits'] == [-.75,.75]
    assert scene_joints(delete_entity(scene, 'wall')) == []
    assert scene_joints(set_entity_property(scene, 'pendulum', 'rigid_body', None)) == [rail]
    changed = "joint.hinge('pivot','wall','pendulum',limits=[0,80],friction=1); joint.remove('rail')"
    service.dispatch('edit.apply', dict(revision=result['revision'], operations=changed))
    only, = scene_joints(window.scene)
    assert only['limits'] == [0,80] and only['friction'] == 1
    window.actions['Undo'].trigger()
    assert service.revision() == result['revision']


def test_inspector_joint_dialog_edits_and_removes(editor):
    window, service = editor
    service.dispatch('edit.apply', dict(revision=service.revision(), operations=BODIES))
    dialog = JointDialog(window.scene, 'wall')
    dialog.name.setText('pendulum-joint')
    dialog.second.setCurrentIndex(dialog.second.findData('pendulum'))
    dialog.axis.setText('0,0,0')
    dialog.accept()
    assert 'axis' in dialog.error.text()
    dialog.axis.setText('0,0,1')
    dialog.anchor.setText('0,4,0')
    dialog.accept()
    scene = validate_scene(dialog.result_scene)
    pivot, = scene_joints(scene)
    assert pivot['axis'] == [0,0,1] and not scene_joints(window.scene)
    edited = JointDialog(scene, 'pendulum', pivot)
    edited.kind.setCurrentText('slider')
    edited.limits.setText('-1,3')
    edited.accept()
    rail, = scene_joints(edited.result_scene)
    assert rail['kind'] == 'slider' and rail['limits'] == [-1,3]
    removing = JointDialog(edited.result_scene, 'wall', rail)
    removing.remove()
    assert not scene_joints(removing.result_scene)


def test_joint_validation_rejects_bad_input_atomically(editor):
    window, service = editor
    revision = service.revision()
    for bad in ("joint.hinge('pivot','wall','missing')", "joint.hinge('x','wall','wall')",
                "joint.slider('other','lift','wall')", "joint.hinge('pivot','wall','pendulum',axis=[0,0,0])",
                "joint.hinge('pivot','wall','pendulum',limits=[0,190])",
                "joint.slider('rail','wall','lift',limits=[1,2])", "joint.remove('missing')",
                "body.fixed('lift','box')", "body.put('lift',sensor=true)"):
        with pytest.raises(ValueError):
            service.dispatch('edit.apply', dict(revision=revision, operations=BODIES + JOINTS + bad))
        assert service.revision() == revision
    service.dispatch('edit.apply', dict(revision=revision, operations=BODIES + JOINTS))
    for key, value in [('id', 'rail'), ('friction', -1), ('collide', 1), ('anchor', [0,0]),
                       ('kind', 'unknown'), ('axis', [1,float('nan'),1]), ('limits', [0,0])]:
        broken = deepcopy(window.scene)
        scene_joints(broken)[0][key] = value
        with pytest.raises(ValueError):
            validate_scene(broken)


@pytest.mark.skipif(not (ROOT / 'build' / ('node_preview.exe' if os.name == 'nt' else 'node_preview')).exists(),
                    reason='Native preview required')
def test_native_joints_limits_checkpoint_and_removal(app, editor):
    window, service = editor
    revision = service.revision()

    def replay(frames, graph=SAVE, **options):
        response = request(app, service.endpoint, 'preview.replay', revision=revision,
                           frames=frames, draft=BODIES + JOINTS + graph, **options)
        assert 'result' in response, response
        assert not window.dirty
        return response['result']

    paired = replay(10, input=[dict(frame=9, button='S', down=True)], restart=dict(frames=80))
    assert paired['first']['persistence']['success']
    restored = paired['restart']
    assert restored['persistence']['success'] and restored['physics']['ticks'] == 90
    reference = replay(90)
    assert restored['physics'] == reference['physics']
    joints = reference['physics']['joints']
    assert joints['pivot']['angle'] == pytest.approx(-45, abs=2)
    assert joints['rail']['translation'] == pytest.approx(-.75, abs=.02)
    x,y,z = reference['physics']['bodies']['pendulum']['position']
    assert [x,y,z] == pytest.approx([.707,3.293,0], abs=.03)
    inactive = replay(4, "start>>setbodysimulationenabled('lift',False)")
    assert not inactive['physics']['joints']['rail']['enabled']
    released = replay(40, "start>>removerigidbody('pendulum')")
    assert list(released['physics']['joints']) == ['rail']
    assert released['physics']['joints']['rail']['translation'] == pytest.approx(-.75, abs=.02)
