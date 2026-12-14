"""Portable .nen kits, dependency closure and transactional scene publication."""
import json
from pathlib import Path
import wave

import pytest
from PySide6.QtGui import QImage

from editor.core import audio, projects, sprites, ui
from editor.core.document import create_project, load_project, save_json
from editor.core.functions import new_function
from editor.core.prefabs import capture_prefab
from editor.core.projects import compile_project, project_snapshot
from editor.scene_transfer import main, transfer
from tools.create_animated_robot import create


def files(folder):
    return {file.relative_to(folder): file.read_bytes() for file in folder.rglob('*') if file.is_file()}


@pytest.fixture
def game(tmp_path):
    source = create_project(tmp_path/'Cảng', 'Cảng')
    _, graph, scene = load_project(source)
    assets = source.parent/'assets'
    create(assets/'models')
    scene['entities'][0]['mesh'] = 'assets/models/robot.gltf'
    scene['prefab_assets'] = [capture_prefab(scene, 'player', 'Robot', asset_id='robot')]
    del scene['entities'][0]['mesh']
    image = QImage(16, 16, QImage.Format_RGBA8888)
    image.fill(0xffff4455)
    for name in ('hero', 'icon', 'frame'):
        assert image.save(str(assets/f'{name}.png'))
    scene['sprite_assets'] = [sprites.new_asset('assets/hero.png')]
    scene['ui_assets'] = [ui.new_asset(rml='<rml><head><style>@spritesheet frame {src:assets/frame.png;}'
                                      '</style></head><body><img src="assets/icon.png"/></body></rml>')]
    with wave.open(str(assets/'audio/bell.wav'), 'wb') as stream:
        stream.setparams((1, 2, 48000, 0, 'NONE', ''))
        stream.writeframes(b'\x01\x00'*64)
    scene['audio_assets'] = [audio.new_asset('assets/audio/bell.wav')]
    graph['functions'] = [new_function('Greeting')]
    graph['nodes'].append(dict(id='visit', type=7004, position=[150, 0], values={'Scene':'main'}))
    graph['links'].append({'from':['start','Out'], 'to':['visit','In']})
    save_json(source.parent/'graphs/gameplay.json', graph)
    save_json(source.parent/'scenes/main.json', scene)
    return source


def test_export_then_import_with_reuse_and_self_transition(game, tmp_path, capsys):
    original = files(game.parent)
    kit = tmp_path/'Beacon'/'Beacon.nen'
    args = [str(game), str(kit), '--new', '--as', 'beacon']
    assert main(args) == 0
    plan = json.loads(capsys.readouterr().out)
    assert not plan['applied'] and not kit.parent.exists()
    assert set(plan['added']) == {'assets/models/robot.gltf', 'assets/models/animation data.bin',
                                  'assets/icon.png', 'assets/frame.png', 'assets/hero.png', 'assets/audio/bell.wav'}
    assert main([*args, '--apply']) == 0
    assert files(game.parent) == original
    manifest, graph, scene = load_project(kit)
    assert manifest['entry_scene'] == 'beacon'
    assert manifest['project_id'] != load_project(game)[0]['project_id']
    assert graph['functions'] == load_project(game)[1]['functions']
    assert graph['nodes'][-1]['values']['Scene'] == 'beacon'
    assert scene == load_project(game)[2]
    for name in plan['added']:
        assert (kit.parent/name).read_bytes() == original[Path(name)]
        assert not (kit.parent/name).samefile(game.parent/name)
    compile_project(project_snapshot(kit))
    destination = create_project(tmp_path/'Destination', 'Destination')
    other = transfer(kit, destination, new_id='harbor', apply=True)
    assert not other['reused'] and other['added'] == plan['added']
    again = transfer(kit, destination, new_id='harbor2', apply=True)
    assert again['reused'] == plan['added'] and not again['added']
    assert load_project(destination, 'harbor2')[1]['nodes'][-1]['values']['Scene'] == 'harbor2'
    assert compile_project(project_snapshot(destination))['entry_scene'] == 'main'
    before = files(destination.parent)
    with pytest.raises(ValueError, match='Duplicate scene'):
        transfer(kit, destination, new_id='harbor', apply=True)
    assert files(destination.parent) == before


def test_conflicts_and_missing_model_block_entire_import(game, tmp_path, capsys):
    dest = create_project(tmp_path/'Target', 'Target')
    icon = dest.parent/'assets/icon.png'
    icon.write_bytes(b'local')
    before = files(dest.parent)
    assert main([str(game), str(dest), '--as', 'harbor', '--apply']) == 1
    assert 'assets/icon.png' in capsys.readouterr().err
    assert files(dest.parent) == before
    (game.parent/'assets/models/animation data.bin').unlink()
    with pytest.raises(ValueError, match='Missing model dependency'):
        transfer(game, dest, new_id='harbor', apply=True)
    assert files(dest.parent) == before


@pytest.mark.parametrize('race', ['disk-full', 'parallel-write'])
def test_failure_at_manifest_rolls_back_new_files(game, tmp_path, monkeypatch, race):
    destination = create_project(tmp_path/'Target', 'Target')
    icon = destination.parent/'assets/icon.png'
    icon.write_bytes((game.parent/'assets/icon.png').read_bytes())
    before = files(destination.parent)
    replace = projects._replace_document

    def conflict(stage, target, backup):
        assert target == destination and (destination.parent/'graphs/harbor.json').exists()
        if race == 'disk-full':
            raise OSError('disk full')
        replace(stage, target, backup)
        icon.write_bytes(b'external edit')

    monkeypatch.setattr(projects, '_replace_document', conflict)
    with pytest.raises((ValueError, OSError), match='disk full|changed on disk'):
        transfer(game, destination, new_id='harbor', apply=True)
    if race == 'parallel-write':
        before[Path('assets/icon.png')] = b'external edit'
    assert files(destination.parent) == before


def test_compatible_assets_only_and_scene_target_validation(game, tmp_path):
    destination = create_project(tmp_path/'Target', 'Target')
    plan = transfer(game, destination, new_id='kit', all_assets=True)
    assert 'assets/models/robot.glb' in plan['added']
    graph = load_project(game)[1]
    graph['nodes'][-1]['values']['Scene'] = 'docks'
    save_json(game.parent/'graphs/gameplay.json', graph)
    with pytest.raises(ValueError, match='external scene'):
        transfer(game, destination, new_id='kit', apply=True)
    projects.add_scene(destination, 'docks')
    transfer(game, destination, new_id='kit', apply=True)
    assert load_project(destination, 'kit')[1]['nodes'][-1]['values']['Scene'] == 'docks'


def test_export_empty_and_dynamic_mesh_paths(tmp_path):
    game = create_project(tmp_path/'Empty', 'Empty')
    kit = tmp_path/'Kit'/'Kit.nen'
    assert transfer(game, kit, new=True, apply=True)['added'] == []
    assert compile_project(project_snapshot(game)) == compile_project(project_snapshot(kit))
    graph = load_project(game)[1]
    graph['nodes'].extend([dict(id='spawn', type=8010, position=[150, 0], values={}),
                           dict(id='path', type=7006, position=[50, 0], values={})])
    graph['links'] = [{'from':['start','Out'], 'to':['spawn','In']},
                      {'from':['path','Value'], 'to':['spawn','Mesh']}]
    save_json(game.parent/'graphs/gameplay.json', graph)
    with pytest.raises(ValueError, match='Dynamic mesh'):
        transfer(game, kit, new_id='incoming', apply=True)
    graph['nodes'][-1].update(type=3052, values={'A':'assets/models/', 'B':'robot.glb'})
    save_json(game.parent/'graphs/gameplay.json', graph)
    create(game.parent/'assets/models')
    assert transfer(game, kit, new_id='incoming', apply=True)['added'] == ['assets/models/robot.glb']


def test_source_changes_before_publication_leave_no_kit(game, tmp_path, monkeypatch):
    from editor import scene_transfer

    kit = tmp_path/'Kit'/'Kit.nen'
    publish = scene_transfer._commit_replacement

    def concurrent_save(*args, **kwargs):
        (game.parent/'assets/icon.png').write_bytes(b'edited')
        publish(*args, **kwargs)

    monkeypatch.setattr(scene_transfer, '_commit_replacement', concurrent_save)
    with pytest.raises(ValueError, match='changed on disk'):
        transfer(game, kit, new=True, apply=True)
    assert not kit.parent.exists()
    assert (game.parent/'assets/icon.png').read_bytes() == b'edited'
