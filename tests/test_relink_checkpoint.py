"""A repaired model must still load the player's original whole-game checkpoint."""
import json
import shutil

import pytest

from editor.build_worker import stage_assets
from editor.core.asset_report import asset_report
from editor.core.assets import model_digests, reimport_model
from editor.core.compiler import compile_graph
from editor.core.document import load_project, save_json
from editor.core.registry import ROOT
from tests.test_game_save import run, slot
from tests.test_persistence import graph as persistence_graph
from tools.create_game_save_demo import GAME, SLOT


def test_relinked_glb_resumes_native_checkpoint_after_export(tmp_path):
    project = tmp_path / 'game'
    manifest, graph, scene = load_project(ROOT / 'examples/game_save_demo/project.json')
    mesh = 'assets/board.glb'
    manifest['assets'] = [mesh, 'assets/tone.wav']
    scene['entities'][0]['mesh'] = mesh
    save_json(project / 'project.json', manifest)
    save_json(project / manifest['graph'], graph)
    save_json(project / manifest['scene'], scene)
    assets = project / 'assets'
    textures = ROOT / 'examples/texture_demo/assets'
    shutil.copytree(textures / 'images', assets / 'images')
    shutil.copyfile(textures / 'board.glb', project / mesh)
    shutil.copyfile(ROOT / 'examples/game_save_demo/assets/tone.wav', assets / 'tone.wav')
    documents = {'main': {'scene': scene, 'graph': graph}}
    digest = model_digests(project, asset_report(project, manifest, documents))[mesh]

    save_json(project / 'game.ir.json', compile_graph(graph, scene))
    save_json(project / 'input.json', dict(version=1, events=[dict(frame=3, button='S', down=True)]))
    store = tmp_path / 'saves'
    saved = run(project, store, frames=4, replay=True)
    assert saved['persistence']['success'] and saved['variables']['score'] == 4
    original = slot(store).read_bytes()
    inventory = json.loads(original)['checkpoint']['program']['assets']
    assert {mesh, 'assets/images/solid color.jpg'} <= inventory.keys()

    moved = tmp_path / 'đã đổi tên.glb'
    (project / mesh).rename(moved)
    (assets / 'images').rename(tmp_path / 'images')
    missing = asset_report(project, manifest, documents)
    texture = tmp_path / 'images/mip.png'
    data = texture.read_bytes()
    texture.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    with pytest.raises(ValueError, match='differ from the last inspected version'):
        reimport_model(moved, project, mesh, missing, relink=True, expected_digest=digest)
    assert not (project / mesh).exists() and not (assets / 'images').exists()
    assert slot(store).read_bytes() == original

    texture.write_bytes(data)
    reimport_model(moved, project, mesh, missing, relink=True, expected_digest=digest)
    _, graph, scene = load_project(project / 'project.json')
    build = project / 'build'
    build.mkdir()
    ir = compile_graph(graph, scene)
    stage_assets(project, build, ir['scene'])
    save_json(build / 'game.ir.json', ir)
    restored = run(build, store)
    assert restored['persistence']['success'], restored['persistence']['error']
    assert restored['scene'] == saved['scene']
    assert restored['frame'] == saved['frame'] == 4
    resumed = run(build, store, frames=6)
    assert resumed['frame'] == resumed['variables']['score'] == 10
    assert slot(store).read_bytes() == original

    # A release with new content must use progress migration instead of
    # restoring the old world over the updated scene.
    shutil.copyfile(ROOT / 'examples/animation_assets/robot.glb', assets / 'robot.glb')
    stage_assets(project, build, ir['scene'])
    rejected = run(build, store)
    assert not rejected['persistence']['success'] and 'identity' in rejected['persistence']['error']
    assert slot(store).read_bytes() == original

    scene['variables'] = {'points': 0., 'chapter': 2.}
    migrate = persistence_graph(('Load Progress', {
        'Slot': SLOT, 'Schema': 2, 'Names': ['points', 'chapter'],
        'Previous Names': {'points': 'score', 'chapter': ''},
    }), game=GAME)
    save_json(build / 'game.ir.json', migrate.compile(scene))
    upgraded = run(build, store)
    assert upgraded['persistence']['success'], upgraded['persistence']['error']
    assert upgraded['variables'] == {'points': 4., 'chapter': 2.}
    assert slot(store).read_bytes() == original
