"""Author collision sound pairs, then verify Jolt and SDL_mixer in both hosts."""
from copy import deepcopy
import struct
import wave

import pytest
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication

from editor.core import audio
from editor.core.builder import GraphBuilder
from editor.core.document import create_project, default_scene, load_project, save_json
from editor.core.physics import SURFACE_PRESETS, default_body
from editor.core.scene import validate_scene
from editor.ui.main_window import MainWindow
from tests.test_native import native
from tests.test_physics_scene import run
from tools.verify_audio_workflow import pcm


def clips(root):
    assets = root / 'assets'
    assets.mkdir(exist_ok=True)
    for sid, value in [('dry', 8192), ('wet', 4096)]:
        with wave.open(str(assets / f'{sid}.wav'), 'wb') as out:
            out.setparams((2, 2, 48000, 0, 'NONE', 'not compressed'))
            out.writeframes(struct.pack('<hh', value, value) * 4800)


def contact_scene():
    scene = default_scene()
    scene['audio_assets'] = [dict(audio.new_asset(f'assets/{sid}.wav', sid), id=sid) for sid in ('dry', 'wet')]
    floor = scene['entities'][0]
    floor.update(position=[0, -.5, 0], rigid_body=dict(default_body(), motion='static', half_extents=[6, .5, 6]))
    scene['entities'].append(dict(floor, id='ball', position=[0, 2, 0], rigid_body=dict(
        default_body(), shape='sphere', **SURFACE_PRESETS['Wood'])))
    pair = dict(first=[.5, 0.], second=[.55, .25], dry='dry', wet='wet', min_speed=2., volume=.5)
    scene['features'] = {'gameplay': {'contact_sounds': [pair]}}
    return scene


@pytest.mark.parametrize('change', [dict(first=[False, 0]), dict(second=[.5, 2]), dict(dry=''),
                                    dict(wet='missing'), dict(volume=-1), dict(min_speed=0)])
def test_invalid_contact_rule(change):
    scene = contact_scene()
    audio.contact_sounds(scene)[0].update(change)
    with pytest.raises(ValueError):
        validate_scene(scene)


def test_contact_authoring_undo_reopen_and_references(app, tmp_path):
    clips(tmp_path)
    project = create_project(tmp_path / 'demo', 'Impact')
    window = MainWindow(project, QSettings(str(tmp_path / 'settings.ini'), QSettings.IniFormat))
    before = deepcopy(window.scene)

    def choose_pair():
        dialog = QApplication.activeModalWidget()
        dialog.add_rule()
        dialog.table.cellWidget(0, 0).setCurrentText('Wood')
        dialog.table.cellWidget(0, 1).setCurrentText('Default')
        dialog.table.cellWidget(0, 3).setCurrentText('wet')
        dialog.add_rule()
        dialog.table.cellWidget(1, 0).setCurrentText('Default')
        dialog.table.cellWidget(1, 1).setCurrentText('Wood')
        dialog.accept()
        assert 'Duplicate' in dialog.error.text()
        dialog.remove_rule()
        dialog.accept()

    def edit():
        library = QApplication.activeModalWidget()
        for name in ('dry', 'wet'):
            library.import_sound(tmp_path / 'assets' / f'{name}.wav')
        QTimer.singleShot(0, choose_pair)
        library.edit_contacts()
        library.remove()
        assert 'Contact sounds' in library.error.text()
        library.accept()

    try:
        QTimer.singleShot(0, edit)
        window.actions['Sounds…'].trigger()
        saved = deepcopy(window.scene)
        dry, wet = audio.scene_assets(saved)
        assert audio.contact_sounds(saved) == [dict(first=[.55, .25], second=[.5, 0.],
            dry=dry['id'], wet=wet['id'], min_speed=1., volume=1.)]
        window.actions['Undo'].trigger()
        assert window.scene == before
        window.actions['Redo'].trigger()
        assert window.save_project() and load_project(project)[2] == saved
    finally:
        window.deleteLater()


@pytest.mark.parametrize('mode,expected', [('dry', 'dry'), ('rain', 'wet'), ('roof', 'dry'), ('off', 'dry'),
                                          ('dried', 'dry'), ('drying', 'wet'),
                                          ('sensor', None), ('slow', None), ('other', None)])
def test_native_contact_pcm(native, tmp_path, mode, expected):
    clips(tmp_path)
    scene = contact_scene()
    floor, ball = scene['entities']
    if mode in ('rain', 'roof', 'off', 'dried', 'drying'):
        scene['features']['3d'] = {'weather': dict(kind='storm', wind_x=0, wind_z=0,
                                                  particles=0, intensity_variable='rain')}
        scene['variables']['rain'] = 0. if mode == 'off' else 1.
    if mode == 'roof':
        scene['entities'].append(dict(floor, id='roof', position=[0, 6, 0]))
    if mode == 'sensor':
        floor['rigid_body']['sensor'] = True
    if mode == 'slow':
        audio.contact_sounds(scene)[0]['min_speed'] = 10.
    if mode == 'other':
        ball['rigid_body'].update(SURFACE_PRESETS['Ice'])

    graph = GraphBuilder()
    graph.add('start', 'On Game Start')
    extra = []
    if mode in ('dried', 'drying'):
        scene['features']['3d']['weather']['dry_seconds'] = .05 if mode == 'dried' else 2.
        graph.add('clear', 'On Key Pressed', Filter='C')
        graph.add('stop', 'Set Variable', Name='rain', Value=0.)
        graph.connect('clear', 'Out', 'stop', 'In')
        replay = tmp_path/'rain.json'
        save_json(replay, dict(version=1, events=[dict(frame=1, button='C', down=True)]))
        extra = ['--input-replay', str(replay)]
    capture = tmp_path / 'mix.wav'
    state = run(native, graph, scene, frames=90, extra=[*extra, '--dt', str(1 / 60), '--project-root', str(tmp_path),
                                                       '--audio-output', str(capture)])
    voices = state['audio']['voices']
    samples = pcm(capture)
    assert len(samples) == 2 * 72000
    if expected:
        assert list(voices) == ['contact_1']
        assert voices['contact_1']['sound'] == expected
        assert not voices['contact_1']['playing']
        # Exactly one 100 ms hit at half volume, then silence while resting.
        assert samples.count(.125 if expected == 'dry' else .0625) == 2 * 4800
        assert samples.count(0.) == len(samples) - 2 * 4800
        assert not any(samples[-24000:])
    else:
        assert not voices and not any(samples)


def test_contact_pcm_uses_local_drying_after_rain_stops(native, tmp_path):
    clips(tmp_path)
    scene = contact_scene()
    ball = scene['entities'][1]
    ball['position'] = [0, 2, -3]
    scene['entities'].append(dict(ball, id='later', position=[0, 4, 3]))
    audio.contact_sounds(scene)[0]['min_speed'] = 3.
    scene['features']['3d'] = {'weather': dict(
        kind='storm', wind_x=0, wind_z=0, particles=0, intensity_variable='rain', zones=[
            dict(min=[-1, -4], max=[1, -2], dry_seconds=2),
            dict(min=[-1, 2], max=[1, 4], dry_seconds=.1),
        ])}
    scene['variables']['rain'] = 1.
    graph = GraphBuilder()
    graph.add('start', 'On Game Start')
    graph.add('clear', 'On Key Pressed', Filter='C')
    graph.add('stop', 'Set Variable', Name='rain', Value=0.)
    graph.connect('clear', 'Out', 'stop', 'In')
    replay = tmp_path / 'rain.json'
    save_json(replay, dict(version=1, events=[dict(frame=1, button='C', down=True)]))
    capture = tmp_path / 'mix.wav'
    run(native, graph, scene, frames=90, extra=[
        '--input-replay', str(replay), '--dt', str(1 / 60), '--project-root', str(tmp_path),
        '--audio-output', str(capture)])
    # Both impacts share one voice. Only the first lane is still wet at impact.
    audible = [sample for sample in pcm(capture) if sample]
    assert audible == [.0625] * 9600 + [.125] * 9600
