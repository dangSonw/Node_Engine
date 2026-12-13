"""Exercise versioned progress in the native interpreter and exported C++ game."""
import json

from editor.core.document import default_scene
from tests.test_native import native
from tests.test_persistence import SLOT, file_at, graph


def run_pair(native, root, variables, *operations, scopes=None):
    scene = default_scene()
    scene['variables'] = variables
    if scopes:
        scene['variable_scopes'] = scopes
    builder = graph(*operations)
    if operations[-1][0] == 'Get Progress Version':
        builder.add('store', 'Set Integer Variable', Name='version')
        last = f'op{len(operations)-1}'
        builder.connect(last, 'Out', 'store', 'In').connect(last, 'Value', 'store', 'Value')
    preview, game = native(builder.graph, frames=0, scene=scene,
                           extra=['--project-root', str(root), '--save-root', str(root/'saves')])
    assert preview.returncode == game.returncode == 0, preview.stderr + game.stderr
    state = json.loads(preview.stdout)
    assert state == json.loads(game.stdout)
    return state


def test_progress_upgrade_after_content_update(native, tmp_path):
    old = {'score': 42.5, 'visits': {'type': 'int', 'value': 6}}
    save = ('Save Progress', dict(Slot=SLOT, Names=list(old)))
    first = run_pair(native, tmp_path, old, save)
    assert first['persistence']['success']
    path = file_at(tmp_path)
    original = path.read_bytes()
    assets = tmp_path/'assets'
    assets.mkdir()
    (assets/'unused.bin').write_bytes(b'x')

    version = ('Get Progress Version', dict(Slot=SLOT))
    query = {'version': {'type': 'int', 'value': -1}}
    assert run_pair(native, tmp_path, query, version)['variables']['version']['value'] == 1
    new = {'points': 0., 'visits': {'type': 'int', 'value': 0}, 'chapter': 7.}
    expected = {'points': 42.5, 'visits': old['visits'], 'chapter': 7.}
    options = dict(Slot=SLOT, Schema=2, Names=list(new))
    load = ('Load Progress', {**options, 'Previous Names': {'points': 'score', 'chapter': ''}})
    scopes = {'points': 'global', 'visits': 'entity'}
    loaded = run_pair(native, tmp_path, new, load, scopes=scopes)
    assert loaded['persistence']['success'] and loaded['variables'] == expected
    assert path.read_bytes() == original
    assert run_pair(native, tmp_path, expected, ('Save Progress', options), scopes=scopes)['persistence']['success']
    upgraded = path.read_bytes()
    assert run_pair(native, tmp_path, query, version)['variables']['version']['value'] == 2
    assert run_pair(native, tmp_path, new, load, scopes=scopes)['variables'] == expected
    assert not run_pair(native, tmp_path, old, save)['persistence']['success']
    assert not run_pair(native, tmp_path, old, ('Load Progress', save[1]))['persistence']['success']
    assert path.read_bytes() == upgraded


def test_import_legacy_checkpoint_after_identity_change(native, tmp_path):
    assets = tmp_path/'assets'
    assets.mkdir()
    old = {'score': 34., 'chapter': {'type': 'int', 'value': 2}}
    assert run_pair(native, tmp_path, old, ('Save Game', dict(Slot=SLOT)))['persistence']['success']
    path = file_at(tmp_path)
    original = path.read_bytes()
    (assets/'unused.bin').write_bytes(b'x')
    rejected = run_pair(native, tmp_path, old, ('Load Game', dict(Slot=SLOT)))
    assert 'identity' in rejected['persistence']['error']
    new = {'points': 0., 'chapter': {'type': 'int', 'value': 0}}
    load = ('Load Progress', {'Slot': SLOT, 'Names': list(new), 'Previous Names': {'points': 'score'}})
    recovered = run_pair(native, tmp_path, new, load)
    assert recovered['persistence']['success']
    assert recovered['variables'] == {'points': 34., 'chapter': old['chapter']}
    assert path.read_bytes() == original
    save = ('Save Progress', dict(Slot=SLOT, Names=list(new)))
    assert run_pair(native, tmp_path, recovered['variables'], save)['persistence']['success']
    upgraded = json.loads(path.read_bytes())
    assert upgraded['checkpoint'] == json.loads(original)['checkpoint']
    assert upgraded['progress']['schema'] == 1
    assert run_pair(native, tmp_path, new, ('Save Game', dict(Slot=SLOT)))['persistence']['success']
    refreshed = json.loads(path.read_bytes())
    assert refreshed['version'] == 3 and refreshed['progress'] == upgraded['progress']
    assert run_pair(native, tmp_path, new, load)['variables'] == recovered['variables']


def test_progress_failed_migrations_are_atomic(native, tmp_path):
    old = {'a': 123., 'b': {'type': 'string', 'value': 'untouched'}}
    options = dict(Slot=SLOT, Names=list(old))
    legacy = run_pair(native, tmp_path, old, ('Save Variables', options))
    assert legacy['persistence']['success']
    path = file_at(tmp_path)
    original = path.read_bytes()
    wrong = {'a': 0., 'b': 0.}
    failed = run_pair(native, tmp_path, wrong, ('Load Progress', options))
    assert 'type mismatch: b' in failed['persistence']['error']
    assert failed['variables'] == wrong and path.read_bytes() == original
    assert run_pair(native, tmp_path, old, ('Load Progress', options))['persistence']['success']
    assert run_pair(native, tmp_path, old, ('Save Progress', options))['persistence']['success']
    saved = path.read_bytes()
    for operation, changes in [
        ('Save Progress', {'Schema': 0}),
        ('Save Progress', {'Names': ['a']}),
        ('Save Progress', {}),
        ('Load Progress', {'Schema': 2, 'Previous Names': {'b': 'a'}}),
        ('Load Progress', {'Schema': 2, 'Previous Names': {'b': 'absent'}}),
        ('Load Progress', {'Schema': 2, 'Previous Names': {'typo': 'a'}}),
    ]:
        result = run_pair(native, tmp_path, wrong, (operation, {**options, **changes}))
        assert not result['persistence']['success']
        assert result['variables'] == wrong and path.read_bytes() == saved
    damaged = json.loads(saved)
    damaged['progress']['schema'] = -1
    path.write_text(json.dumps(damaged), encoding='utf8')
    before = path.read_bytes()
    assert not run_pair(native, tmp_path, old, ('Save Progress', options))['persistence']['success']
    assert path.read_bytes() == before
