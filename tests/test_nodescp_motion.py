"""Native locomotion, cue cooldowns, contact rules and distance gain from one edit."""
import json
import subprocess

import pytest

from editor.core.document import load_project
from editor.core.projects import compile_project, project_snapshot
from editor.core.registry import ROOT
from tests.test_nodescp import request
from tests.test_nodescp_animation import editor, place
from tools.create_audio_demo import tone


def run(window, frames):
    root = window.project_path.parent
    ir = root / 'test.ir.json'
    ir.write_text(json.dumps(compile_project(project_snapshot(window.project_path))), encoding='utf8')
    output = root / 'test.json'
    result = subprocess.run([ROOT/'build/node_preview.exe','--ir',ir,'--project-root',root,
                             '--frames',str(frames),'--output',output], capture_output=True,timeout=15)
    assert result.returncode == 0, result.stderr
    return json.loads(output.read_text('utf8'))


def test_cli_motion_driver_undo_and_model_constraints(editor,app):
    window,service = editor
    place(window,service)
    def call(method,**params):
        response = request(app,service.endpoint,method,**params)
        assert 'result' in response,response
        return response['result']

    revision = service.revision()
    code = """vars(speed=0)
motion.notify('actor','Linear','Step',.1)
motion.states('actor',{'Jump':{'clip':'Step','loop':false,'speed':1.5}})
tick=update>>set('speed',time()*10)
motion.drive('actor','speed','Linear','Step','Cubic',after='tick',walk_at=1,run_at=3,blend=.15)"""
    params = dict(revision=revision, operations=code)
    preview = call('edit.preview',**params)
    assert 'animation' in preview['changes']['features_3d']['added']
    assert revision == service.revision()
    changed = call('edit.apply',**params)
    assert preview['elements'] == changed['elements']
    window.actions['Undo'].trigger()
    assert revision == service.revision()
    window.actions['Redo'].trigger()
    assert call('project.save',revision=service.revision())['saved']
    assert 'actor.Run' in load_project(window.project_path)[2]['features']['3d']['animation']['states']
    for invalid in ["motion.states('actor',{'Fast':'Unknown'})", "motion.states('actor',{'Fast':{'clip':'Step','speed':123}})",
                    "motion.notify('actor','Step','Jump',55)", "motion.drive('other','speed',after='a()')"]:
        current = service.revision()
        with pytest.raises(ValueError):
            service.dispatch('edit.apply',dict(revision=current,operations=invalid))
        assert service.revision() == current
    if (ROOT/'build/node_preview.exe').is_file():
        states = [run(window,frames)['animation']['actor'] for frames in (4,10,20,35)]
        assert [s['clip'] for s in states] == ['Linear','Step','Cubic','Cubic']
        assert states[2]['blend']['duration'] == pytest.approx(.15)
        assert states[3]['time'] > .2


def test_audio_rules_order_and_distance_replay(editor):
    window,service = editor
    tone(window.project_path.parent/'assets/tone.wav',duration=.7)
    code = """audio.put('bell','assets/tone.wav')
audio.contact('Any','Any','bell')
audio.contact('Rubber','Wood','bell',volume=.6)
audio.contact('Wood','Rubber','bell','bell',min_speed=.3)
mesh.box('ear',[0,0,0])
mesh.box('ring',[3,4,0])
loaded()>>sound('bell','ring',True)
tick=update>>sequence()
audio.distance('ring','ring','ear',0,10,after='tick',port='First')
audio.cue('bell','tick','hit',port='Then',cooldown=.25)"""
    params = dict(operations=code,revision=service.revision())
    preview = service.dispatch('edit.preview',params)
    rules = preview['changes']['contact_sounds']['after']
    assert len(rules)==2 and rules[0]['volume']==.6 and rules[0]['wet']=='bell'
    assert rules[1]['first'] is None
    service.dispatch('edit.apply',params)
    assert window.save_project()
    for invalid in ["audio.put('bad','assets/missing.wav')", "audio.contact('Any','Wood','missing')",
                    "audio.distance('ring','ring','ear',10,10)", "audio.contact('Wood','Rubber','bell',volume=3)"]:
        revision = service.revision()
        with pytest.raises(ValueError):
            service.dispatch('edit.apply',dict(revision=revision,operations=invalid))
        assert service.revision()==revision
    if (ROOT/'build/node_preview.exe').is_file():
        voices = run(window,12)['audio']['voices']
        assert voices['ring']['volume']==pytest.approx(.5)
        assert voices['hit']['position_frames'] > 7200
        assert run(window,20)['audio']['voices']['hit']['position_frames'] < 6400
