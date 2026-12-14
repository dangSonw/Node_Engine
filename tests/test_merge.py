from copy import deepcopy
import json
from pathlib import Path
import shutil

import pytest

from editor.core.builder import GraphBuilder
from editor.core import audio, materials, sprite_states, sprites, tilemaps, ui
from editor.core.dialogue import starter, with_dialogue
from editor.core.document import create_project, default_scene, empty_graph, load_graph, save_json
from editor.core.projects import add_scene, compile_project, project_snapshot
from editor.merge import Conflict, main, merge_documents


def scene_with(*ids):
    scene = default_scene()
    actor = scene['entities'][0]
    scene['entities'] = [dict(actor, id=name, name=name) for name in ids]
    return scene


def wired_graph():
    b = GraphBuilder()
    b.add('start', 'On Game Start')
    b.add('update', 'On Update')
    for name in ('one', 'two', 'three'):
        b.add(name, 'Set Position', Entity='player')
    b.connect('start', 'Out', 'one', 'In')
    b.graph['links'][0]['waypoints'] = [[1, 2], [5, 6]]
    return b.graph


def test_inserts_reorder_deletion_and_independent_properties():
    base = scene_with('a', 'b', 'c')
    left = scene_with('b', 'a', 'd')
    right = scene_with('a', 'b', 'c', 'e')
    left['entities'][1]['position'] = [2, 0, 0]
    right['entities'][0]['name'] = 'Moved'
    right['variables']['score'] = 1.
    merged = merge_documents(base, left, right)
    assert [e['id'] for e in merged['entities']] == ['b', 'a', 'd', 'e']
    assert merged['entities'][1]['name'] == 'Moved'
    assert merged['entities'][1]['position'] == [2, 0, 0]
    assert merged['variables'] == {'score': 1.}
    assert left['entities'][1]['name'] == 'a'
    assert right['entities'][0]['position'] == [0., 0., 0.]


def test_scene_conflicts_are_identified_by_stable_id_and_path():
    base = scene_with('a/b~', 'b', 'c')
    left, right = deepcopy(base), deepcopy(base)
    left['entities'][0]['name'] = 'First'
    right['entities'][0]['name'] = 'Second'
    with pytest.raises(Conflict, match='/entities/a~1b~0/name'):
        merge_documents(base, left, right)
    del left['entities'][0]
    with pytest.raises(Conflict, match='/entities/a~1b~0 .*deletion'):
        merge_documents(base, left, right)
    with pytest.raises(Conflict, match='/entities .*order'):
        merge_documents(base, scene_with('b', 'a/b~', 'c'), scene_with('a/b~', 'c', 'b'))
    with pytest.raises(Conflict, match='/entities/b .*duplicate'):
        merge_documents(base, base, scene_with('b', 'b'))


def test_project_merges_dialogue_edits_by_line_id_after_reorder(tmp_path):
    project = create_project(tmp_path/'Game', 'Game')
    scene = default_scene()
    story = starter(scene)
    base = with_dialogue(scene, story)
    ours, theirs = deepcopy(story), deepcopy(story)
    ours['lines'][1]['text'] = 'We made it across.'
    ours['lines'].reverse()
    theirs['lines'][1]['speaker'] = 'Guide'
    theirs['lines'][2]['text'] = 'We stayed home.'
    merged = merge_documents(base, with_dialogue(scene, ours), with_dialogue(scene, theirs), project=project)
    lines = merged['features']['gameplay']['dialogue']['lines']
    assert [line['id'] for line in lines] == ['village', 'island', 'arrival']
    assert lines[0]['text'] == 'We stayed home.'
    assert lines[1] == dict(ours['lines'][1], speaker='Guide')
    theirs['lines'][1]['text'] = 'A different ending.'
    with pytest.raises(Conflict, match='/features/gameplay/dialogue/lines/island/text'):
        merge_documents(base, with_dialogue(scene, ours), with_dialogue(scene, theirs))


def test_standalone_cli_rejects_combined_dialogue_cycle_and_preserves_output(tmp_path, capsys):
    scene = default_scene()
    base = starter(scene)
    ours, theirs = deepcopy(base), deepcopy(base)
    ours['lines'][1]['choices'].append(dict(label='Stay', target='village'))
    theirs['lines'][2]['choices'].append(dict(label='Leave', target='island'))
    paths = [tmp_path/f'{side}.json' for side in ('base', 'ours', 'theirs')]
    for path, story in zip(paths, (base, ours, theirs)):
        save_json(path, with_dialogue(scene, story))
    original = paths[1].read_bytes()
    assert main([*map(str, paths), '--output', str(paths[1])]) == 2
    assert 'No route to an ending' in capsys.readouterr().err
    assert paths[1].read_bytes() == original


def test_standalone_dialogue_checks_conditions_against_merged_variables():
    scene = default_scene()
    story = starter(scene)
    ours = with_dialogue(scene, story)
    scene['variables']['ticket'] = {'type': 'bool', 'value': True}
    base = with_dialogue(scene, story)
    story['lines'][0]['choices'][0].update(condition='ticket', otherwise='village')
    theirs = with_dialogue(scene, story)
    with pytest.raises(ValueError, match='Boolean variable for ticket'):
        merge_documents(base, ours, theirs)


def test_first_concurrent_sound_template_and_event_additions():
    ours, theirs = default_scene(), default_scene()
    for scene, name in ((ours, 'arrival'), (theirs, 'ending')):
        scene['audio_assets'] = [dict(audio.new_asset(f'assets/{name}.wav'), id=name)]
        scene['ui_assets'] = [dict(ui.new_asset(name), id=name)]
    result = merge_documents(default_scene(), ours, theirs)
    for field in ('audio_assets', 'ui_assets'):
        assert result[field] == ours[field] + theirs[field]
    first = dict(id=100001, name='Arrival', parameters=[])
    second = dict(id=100002, name='Ending', parameters=[])
    left, right = empty_graph(), empty_graph()
    left['event_definitions'] = [first]
    right['event_definitions'] = [second]
    assert merge_documents(empty_graph(), left, right)['event_definitions'] == [first, second]
    right['event_definitions'][0]['id'] = first['id']
    with pytest.raises(Conflict, match='/event_definitions/100001'):
        merge_documents(empty_graph(), left, right)


def test_scene_asset_edits_merge_by_id_and_keep_conflicts_local():
    base = default_scene()
    base['sprite_assets'] = [dict(sprites.new_asset('assets/star.png'), id='star')]
    base['sprite_state_assets'] = [sprite_states.new_asset('star')]
    base['tilemap_assets'] = [tilemaps.new_asset('star')]
    base['material_assets'] = [materials.new_asset()]
    ours, theirs = deepcopy(base), deepcopy(base)
    changes = {
        'sprite_assets': {'width': 1.25},
        'sprite_state_assets': {'fps': 24.},
        'tilemap_assets': {'tiles': [0]},
        'material_assets': {'unlit': True},
    }
    for field, edit in changes.items():
        ours[field][0]['name'] = 'Harbor ' + field
        theirs[field][0].update(edit)
    merged = merge_documents(base, ours, theirs)
    for field, edit in changes.items():
        assert merged[field] == [{**ours[field][0], **edit}]
    theirs['sprite_assets'][0]['name'] = 'Blue star'
    with pytest.raises(Conflict, match='/sprite_assets/star/name'):
        merge_documents(base, ours, theirs)


def test_graph_merge_preserves_wire_data_and_execution_order():
    base = wired_graph()
    left, right = deepcopy(base), deepcopy(base)
    left['nodes'][2]['position'] = [24, 8]
    right['nodes'][2]['values']['Value'] = [1, 2, 3]
    left['links'].insert(0, {'from': ['update', 'Out'], 'to': ['one', 'In']})
    right['links'].append({'from': ['one', 'Out'], 'to': ['two', 'In']})
    result = merge_documents(base, left, right)
    assert result['links'] == [left['links'][0], base['links'][0], right['links'][-1]]
    assert result['nodes'][2]['position'] == [24, 8]
    assert result['nodes'][2]['values']['Value'] == [1, 2, 3]


def test_wire_delete_rewire_and_same_pin_conflicts():
    base = wired_graph()
    left, right = deepcopy(base), deepcopy(base)
    right['links'][0]['to'][0] = 'two'
    left['links'][0]['to'][0] = 'three'
    with pytest.raises(Conflict, match='/links/.*start.*Out.*/to'):
        merge_documents(base, left, right)
    left['links'].clear()
    with pytest.raises(Conflict, match='/links/.*deletion'):
        merge_documents(base, left, right)


def test_data_wire_fan_out_and_competing_replacements():
    builder = GraphBuilder()
    for node in ('source', 'left', 'right'):
        builder.add(node, 'Get Delta Time')
    builder.add('sum', 'Add')
    builder.connect('source', 'Value', 'sum', 'A')
    builder.connect('source', 'Value', 'sum', 'B')
    base = builder.graph
    left, right = deepcopy(base), deepcopy(base)
    left['links'][0]['from'][0] = 'left'
    right['links'][1]['from'][0] = 'right'
    assert merge_documents(base, left, right)['links'] == [left['links'][0], right['links'][1]]
    right['links'][0]['from'][0] = 'right'
    with pytest.raises(Conflict, match='/links/.*sum.*A.*/from'):
        merge_documents(base, left, right)


def test_cli_validates_combined_result_and_preserves_output(tmp_path, capsys):
    paths = [tmp_path/f'{side}.json' for side in ('base', 'ours', 'theirs')]
    output = paths[1]
    args = [str(path) for path in paths] + ['--output', str(output)]
    base = scene_with('a', 'b')
    left, right = deepcopy(base), deepcopy(base)
    left['entities'][0]['parent'] = 'b'
    right['entities'][1]['parent'] = 'a'
    for path, doc in zip(paths, [base, left, right]):
        save_json(path, doc)
    original = output.read_bytes()
    assert main(args) == 2
    assert 'hierarchy cycle' in capsys.readouterr().err
    assert output.read_bytes() == original
    save_json(paths[2], scene_with('b'))
    assert main(args) == 1
    assert output.read_bytes() == original
    paths[2].write_text('{"entities": [], "entities": []}', 'utf8')
    assert main(args) == 2
    assert output.read_bytes() == original
    save_json(paths[2], dict(base, variables={'foo': 1.}))
    assert main(args[:-2]) == 0
    assert output.read_bytes() == original
    assert main(args) == 0
    assert json.loads(output.read_text('utf8')) == dict(left, variables={'foo': 1.})


def test_cli_compiles_project_override_before_writing(tmp_path):
    project = create_project(tmp_path/'World', 'World')
    graph = project.parent/'graphs/gameplay.json'
    left = tmp_path/'left.json'
    right = tmp_path/'right.json'
    save_json(left, dict(load_graph(graph), name='New graph'))
    save_json(right, {**load_graph(graph), 'links': [{'from': ['start', 'Out'], 'to': ['gone', 'In']}]})
    original = graph.read_bytes()
    args = list(map(str, [graph, left, right, '--project', project, '--output', graph]))
    assert main(args) == 2
    assert graph.read_bytes() == original
    save_json(right, load_graph(graph))
    assert main(args) == 0
    assert load_graph(graph)['name'] == 'New graph'


@pytest.fixture
def revisions(tmp_path):
    project = create_project(tmp_path/'base', 'Harbor')
    manifest = add_scene(project, 'light')
    for entry in manifest['scenes']:
        scene = dict(default_scene(), variables={'coins': 1.}, variable_scopes={'coins': 'global'})
        save_json(project.parent/entry['scene'], scene)
    ours, theirs = [shutil.copytree(project.parent, tmp_path/side) for side in ('ours', 'theirs')]
    for entry in manifest['scenes']:
        scene = json.loads((ours/entry['scene']).read_bytes())
        scene['entities'][0]['name'] = 'Captain'
        save_json(ours/entry['scene'], scene)
        scene = json.loads((theirs/entry['scene']).read_bytes())
        scene['variables']['coins'] = 7.
        save_json(theirs/entry['scene'], scene)
        save_json(theirs/entry['graph'], dict(load_graph(theirs/entry['graph']), name='Arrival'))
    args = ['--all-scenes', str(project), str(ours/project.name), str(theirs/project.name)]
    return args, ours, theirs


def contents(folder):
    return {file.relative_to(folder): file.read_bytes() for file in folder.rglob('*') if file.is_file()}


def test_all_scenes_validates_global_edits_before_applying_once(revisions):
    args, ours, theirs = revisions
    before = contents(ours)
    assert main(args) == 0
    assert contents(ours) == before
    assert main([*args, '--apply']) == 0
    snapshot = project_snapshot(args[2])
    compile_project(snapshot)
    for doc in snapshot['scenes'].values():
        assert doc['scene']['variables']['coins'] == 7.
        assert doc['scene']['entities'][0]['name'] == 'Captain'
        assert doc['graph']['name'] == 'Arrival'
    merged = contents(ours)
    assert main([*args, '--apply']) == 0
    assert contents(ours) == merged


def test_all_scenes_last_graph_conflict_preserves_every_file(revisions, capsys):
    args, ours, _ = revisions
    last = ours/'graphs/light.json'
    save_json(last, dict(load_graph(last), name='Other'))
    before = contents(ours)
    assert main([*args, '--apply']) == 1
    assert 'graphs/light.json/name' in capsys.readouterr().err
    assert contents(ours) == before


def test_all_scenes_requires_matching_manifests(revisions):
    args, ours, theirs = revisions
    add_scene(theirs/'base.nen', 'garden')
    before = contents(ours)
    assert main([*args, '--apply']) == 2
    assert contents(ours) == before


def test_manifest_merge_combines_additions_checks_output_and_retries(revisions, monkeypatch):
    from editor.core import projects
    args, ours, theirs = revisions
    add_scene(ours/'base.nen', 'harbor')
    incoming = add_scene(theirs/'base.nen', 'garden')
    incoming['entry_scene'] = 'garden'
    save_json(theirs/'base.nen', incoming)
    check = [*args, '--merge-manifest']
    before = contents(ours)
    assert main(check) == 0 and contents(ours) == before

    def fail_last(staged, target, backup):
        if target == ours/'base.nen':
            raise OSError('manifest locked')
        replace(staged, target, backup)

    replace = projects._replace_document
    with monkeypatch.context() as patch:
        patch.setattr(projects, '_replace_document', fail_last)
        assert main([*check, '--apply']) == 2
    assert contents(ours) == before
    assert main([*check, '--apply']) == 0
    snapshot = project_snapshot(ours/'base.nen')
    assert snapshot['entry_scene'] == 'garden'
    assert list(snapshot['scenes']) == ['main', 'light', 'harbor', 'garden']
    compile_project(snapshot)
    result = contents(ours)
    assert main([*check, '--apply']) == 0
    assert contents(ours) == result


def test_manifest_detects_delete_versus_document_edit_and_path_collision(revisions, capsys):
    args, ours, theirs = revisions
    manifest = json.loads((theirs/'base.nen').read_bytes())
    original = deepcopy(manifest)
    manifest['scenes'].pop()
    save_json(theirs/'base.nen', manifest)
    before = contents(ours)
    command = [*args, '--merge-manifest', '--apply']
    assert main(command) == 1
    assert '/scenes/light/scene' in capsys.readouterr().err
    assert contents(ours) == before
    save_json(theirs/'base.nen', original)
    add_scene(theirs/'base.nen', 'garden')
    (ours/'scenes/garden.json').write_bytes(b'private file')
    before = contents(ours)
    assert main(command) == 1
    assert 'destination already exists' in capsys.readouterr().err
    assert contents(ours) == before


@pytest.mark.parametrize('mode', [[], ['--merge-manifest']])
def test_binary_decisions_are_per_conflict_and_never_copy_assets(revisions, mode, capsys):
    args, ours, theirs = revisions
    sound, music = 'assets/tone.wav', 'assets/loop.ogg'
    for project in map(Path, args[1:]):
        manifest = json.loads(project.read_bytes())
        manifest.setdefault('assets', []).extend([sound, music])
        save_json(project, manifest)
        for name in (sound, music):
            (project.parent/name).write_bytes(b'base')
    (ours/sound).write_bytes(b'local')
    (theirs/sound).write_bytes(b'other')
    (theirs/music).unlink()
    command = [*args, *mode]
    before, incoming = contents(ours), contents(theirs)
    assert main(command) == 1
    error = capsys.readouterr().err
    assert sound in error and music in error and 'incoming deletion' in error
    assert main([*command, '--keep-local-asset', 'assets/typo.wav', '--apply']) == 2
    capsys.readouterr()
    command += ['--keep-local-asset', sound]
    assert main([*command, '--apply']) == 1
    error = capsys.readouterr().err
    assert music in error and sound not in error
    command += ['--keep-local-asset', music]
    assert main(command) == 0 and contents(ours) == before
    assert main([*command, '--apply']) == 0
    assert project_snapshot(args[2])['scenes']['light']['scene']['variables']['coins'] == 7.
    assert (ours/sound).read_bytes() == b'local' and (ours/music).read_bytes() == b'base'
    assert contents(theirs) == incoming
    assert main([*command, '--apply']) == 0


@pytest.mark.parametrize('mode', [[], ['--merge-manifest']])
@pytest.mark.parametrize('side', ['local', 'incoming'])
def test_merge_preserves_binary_changed_during_publication(revisions, monkeypatch, capsys, mode, side):
    from editor.core import projects
    args, ours, theirs = revisions
    relative = 'assets/tone.wav'
    for project in map(Path, args[1:]):
        manifest = json.loads(project.read_bytes())
        manifest.setdefault('assets', []).append(relative)
        save_json(project, manifest)
        (project.parent/relative).write_bytes(b'original')
    (theirs/relative).write_bytes(b'incoming')
    before = contents(ours)
    command = [*args, *mode, '--apply']
    assert main(command) == 1
    assert relative in capsys.readouterr().err
    assert contents(ours) == before
    (ours/relative).write_bytes(b'incoming')
    edited = ours if side == 'local' else theirs
    replace = projects._replace_document

    def race(staged, target, backup):
        replace(staged, target, backup)
        (edited/relative).write_bytes(b'parallel edit')

    monkeypatch.setattr(projects, '_replace_document', race)
    assert main(command) == 1
    assert 'asset changed during merge' in capsys.readouterr().err
    before[Path(relative)] = b'parallel edit' if side == 'local' else b'incoming'
    assert contents(ours) == before
    assert (edited/relative).read_bytes() == b'parallel edit'


@pytest.mark.parametrize('missing', [True, False])
def test_all_scenes_checks_local_atlas_before_writing(revisions, missing, capsys):
    from PySide6.QtGui import QImage
    args, ours, theirs = revisions
    texture = 'assets/textures/star.png'
    path = theirs/'scenes/light.json'
    scene = json.loads(path.read_bytes())
    scene['sprite_assets'] = [dict(sprites.new_asset(texture), columns=4)]
    save_json(path, scene)
    image = QImage(16, 16, QImage.Format_RGBA8888)
    image.fill(0)
    assert image.save(str(theirs/texture))
    if not missing:
        assert image.scaled(18, 16).save(str(ours/texture))
    before = contents(ours)
    assert main([*args, '--apply']) == 2
    assert ('File missing' if missing else 'Sprite grid') in capsys.readouterr().err
    assert contents(ours) == before


def test_all_scenes_rolls_back_failed_publication(revisions, monkeypatch):
    from editor.core import projects
    args, ours, _ = revisions
    before = contents(ours)
    replace = projects._replace_document

    def fail_last(staged, target, backup):
        if target == ours/'scenes/light.json':
            raise OSError('disk full')
        replace(staged, target, backup)

    monkeypatch.setattr(projects, '_replace_document', fail_last)
    assert main([*args, '--apply']) == 2
    assert contents(ours) == before
