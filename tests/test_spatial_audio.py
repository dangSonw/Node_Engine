"""Spatial placement through the editor, actual 48 kHz PCM and saved state."""
import json
import struct
import subprocess
import wave

import pytest

from editor.core.document import load_project, save_json
from editor.core.projects import compile_project, project_snapshot
from editor.core.registry import ROOT
from editor.core.scene import delete_entity
from tests.test_nodescp_graph_text import editor
from tools.verify_audio_workflow import pcm


SETUP = """
audio.put('tone','assets/tone.wav')
entity.put('ear',{'position':[0,0,0]})
entity.put('emitter',{'position':[4,0,0]})
audio.spatial('wind','emitter','ear',4,8,fade=0)
loaded()>>sound('tone','wind',True)
"""


@pytest.fixture
def sound_editor(editor):
    window, service = editor
    with wave.open(str(window.project_path.parent/'assets/tone.wav'), 'wb') as stream:
        stream.setparams((2,2,48000,0,'NONE','not compressed'))
        stream.writeframes(struct.pack('<hh',8192,8192)*4800)
    return window, service


def test_spatial_edit_undo_remove_and_reopen(sound_editor):
    window, service = sound_editor
    revision = service.revision()
    original = window.adapter.document()
    params = dict(revision=revision,operations=SETUP+"audio.limit(2)")
    staged = service.dispatch('edit.preview',params)
    assert 'spatial_audio' in staged['changes']['features_3d']['added']
    assert service.revision() == revision
    changed = service.dispatch('edit.apply',params)
    assert changed['elements'] == staged['elements']
    assert len(window.adapter.document()['nodes']) == len(original['nodes'])+2
    window.actions['Undo'].trigger()
    assert service.revision() == revision
    window.actions['Redo'].trigger()
    service.dispatch('project.save',dict(revision=changed['revision']))
    scene = load_project(window.project_path)[2]
    config = scene['features']['3d']['spatial_audio']
    assert config['limit'] == 2 and config['voices']['wind']['near'] == 4
    assert not delete_entity(scene,'ear')['features']['3d']['spatial_audio']['voices']
    for broken in ("audio.limit(0)", "audio.limit(true)", "audio.unbind('other')",
                   "audio.spatial('wind','bad','ear')", "audio.spatial('wind','emitter','ear',8,8)",
                   "audio.spatial('wind','emitter','ear',fade=-1)", "audio.spatial('wind','emitter','ear',mask=-1)",
                   "audio.spatial('wind','emitter','ear',blocked_gain=2)"):
        with pytest.raises(ValueError):
            service.dispatch('edit.apply',dict(operations=broken,revision=changed['revision']))
        assert service.revision() == changed['revision']
    service.dispatch('edit.apply',dict(operations="audio.unbind('wind')", revision=changed['revision']))
    assert not window.scene['features']['3d']['spatial_audio']['voices']


@pytest.fixture
def native(sound_editor):
    window, service = sound_editor
    root = window.project_path.parent
    exe = ROOT/'build/node_preview.exe'
    if not exe.exists():
        pytest.skip('Requires Windows native preview')
    def run(code=None,frames=3,save=False,store='slots'):
        if code is not None:
            service.dispatch('edit.apply',dict(operations=SETUP+code,revision=service.revision()))
            assert window.save_project()
            save_json(root/'program.json',compile_project(project_snapshot(window.project_path)))
        cmd = [exe,'--project-root',root,'--ir',root/'program.json','--frames',str(frames),
               '--audio-output',root/'output.wav','--save-root',root/store]
        if save:
            # Input frames start at zero. Save at the end of the last mixed frame.
            save_json(root/'events.json',dict(version=1,events=[dict(frame=frames-1,button='S',down=True)]))
            cmd.extend(['--input-replay',root/'events.json'])
        result = subprocess.run(cmd,capture_output=True,timeout=20)
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout),pcm(root/'output.wav')
    return run


@pytest.mark.parametrize('command,left,right,blocked',[
    ('',0,.25,False),
    ("entity.put('ear',{'rotation':[0,180,0]})",.25,0,False),
    ("entity.put('emitter',{'position':[6,0,0]})",0,.125,False),
    ("entity.put('emitter',{'position':[9,0,0]})",0,0,False),
    ("entity.put('wall',{'position':[2,0,0]});body.fixed('wall','box')",0,.0625,True),
    ("entity.put('wall',{'position':[2,0,0]});body.fixed('wall','box',sensor=true)",0,.25,False),
    ("entity.put('wall',{'position':[2,0,0],'layer':1});body.fixed('wall','box');"
     "audio.spatial('wind','emitter','ear',mask=1)",0,.25,False),
    ("body.fixed('ear','box');body.fixed('emitter','box')",0,.25,False),
])
def test_native_stereo_and_occlusion(native,command,left,right,blocked):
    state, samples = native(command)
    assert state['audio']['voices']['wind']['spatial']['blocked'] is blocked
    assert len(samples) == 4800
    for channel, target in [(0,left),(1,right)]:
        assert max(abs(sample-target) for sample in samples[channel::2]) < 1e-6


def test_native_limit_and_listener_motion(native):
    state,samples = native("""
audio.spatial('bell','emitter','ear',4,8,fade=0)
audio.limit(1)
start>>sound('tone','bell',True)
update>>pos('emitter',[-4,0,0])
""")
    voices = state['audio']['voices']
    assert not voices['wind']['playing'] and voices['bell']['playing']
    assert set(samples[::2]) == {.25} and set(samples[1::2]) == {0}


def test_native_fade_checkpoint_pcm(native):
    command = """
audio.spatial('wind','emitter','ear',fade=.1)
opened=start>>opensavestorage('spatial-test')>>saveslotexists('demo')
restoring=opened>>branch(opened.value)
restoring.true>>loadgame('demo')
onkeypressed('S')>>savegame('demo')
"""
    _,reference = native(command,frames=8,store='baseline')
    before,first = native(frames=2,save=True)
    assert before['persistence']['success']
    after,last = native(frames=6)
    assert after['persistence']['success'] and after['audio']['sample_frames'] == 6400
    assert first+last == reference
    assert 0 < first[1] < first[-1] < last[-1] == .25
