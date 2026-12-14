"""Native authored world streaming selection parity."""
import json
import subprocess

import pytest

from editor.core.builder import GraphBuilder
from editor.core.data_types import declaration
from editor.core.document import default_scene, save_json
from editor.core.feature_pipeline import WorldStreamer
from editor.core.physics import default_body
from editor.core.registry import ROOT
from editor.core.scene import validate_scene
from tests.test_native import native, tool


def test_world_streaming_node_matches_python_and_both_native_hosts(native):
    scene = default_scene()
    scene['features'] = {'gameplay': {'world_streaming': {
        'radius': 1, 'chunks': [[0, 0], [2, 0], [1, 1], [-1, -1]],
    }}}
    scene['variables'] = {'loaded': declaration('array<vec2>', [])}
    b = GraphBuilder('World streaming')
    b.add('start', 'On Game Start')
    b.add('stream', 'Update World Streaming', Center=[0, 0])
    b.add('save', 'Set Vector2 Array Variable', Name='loaded')
    b.connect('start', 'Out', 'stream', 'In').connect('stream', 'Loaded', 'save', 'Value').connect('stream', 'Out', 'save', 'In')
    preview, game = native(b.graph, scene=scene, frames=1)
    assert preview.returncode == game.returncode == 0, preview.stderr + game.stderr
    left, right = json.loads(preview.stdout), json.loads(game.stdout)
    assert left == right
    expected = WorldStreamer(1).update((0, 0), [(0, 0), (2, 0), (1, 1), (-1, -1)])
    assert left['variables']['loaded']['value'] == [[float(x), float(y)] for x, y in expected]
    assert left['scene']['streamed_chunks'] == [[float(x), float(y)] for x, y in expected]


def streamed_scene():
    scene = default_scene()
    base = scene['entities'].pop()
    cells = {}
    for name, mesh, cell in [('rock', 'granite-1', 0), ('flower', 'daisy', 1),
                             ('grass0', 'grass', 0), ('grass1', 'grass', 1),
                             ('global', 'buttercup', None)]:
        item = dict(base, id=name, name=name, mesh=f'assets/models/{mesh}.glb')
        if cell is not None:
            cells[name] = [cell, 0]
        if name == 'rock':
            item['rigid_body'] = dict(default_body(), motion='static')
        scene['entities'].append(item)
    scene['features'] = {'gameplay': {'world_streaming': {
        'radius': 0, 'chunks': [[0, 0], [1, 0]], 'entity_cells': cells,
    }}}
    return scene


def streaming_route():
    graph = GraphBuilder('Backtrack through streamed cells')
    for key, center in [('D', 1), ('S', 2), ('A', 0)]:
        graph.add(key, 'On Key Pressed', Filter=key)
        graph.add('cell' + key, 'Update World Streaming', Center=[center, 0])
        graph.connect(key, 'Out', 'cell' + key, 'In')
    graph.add('edit', 'Set Position', Entity='rock', Value=[4, 0, 0])
    graph.connect('cellD', 'Out', 'edit', 'In')
    graph.add('query', 'Physics Raycast', Origin=[4, 2, 0], Displacement=[0, -4, 0])
    graph.add('save', 'Set Boolean Variable', Name='hit')
    graph.connect('cellA', 'Out', 'query', 'In').connect('query', 'Out', 'save', 'In')
    graph.connect('query', 'Hit', 'save', 'Value')
    return graph.compile(streamed_scene())


def test_streaming_rejects_broken_cell_assignments():
    scene = streamed_scene()
    validate_scene(scene)
    config = scene['features']['gameplay']['world_streaming']
    for bad in ({'missing': [0, 0]}, {'rock': [2, 0]}, {'rock': [True, 0]}, ['rock']):
        config['entity_cells'] = bad
        with pytest.raises(ValueError, match='World streaming'):
            validate_scene(scene)


@pytest.mark.parametrize('field', ['cache_mib', 'prefetch_mib', 'upload_mib_per_frame'])
def test_streaming_requires_bounded_integer_budgets(field):
    scene = streamed_scene()
    config = scene['features']['gameplay']['world_streaming']
    for value in (0, 512):
        config[field] = value
        validate_scene(scene)
    for value in (-1, 513, 1.5, '1', True):
        config[field] = value
        with pytest.raises(ValueError, match=field):
            validate_scene(scene)


def run_streaming_route(tmp_path, ir, first_frame=1):
    if not (ROOT/'build/node_view.exe').is_file():
        pytest.skip('Windows GPU preview required')
    save_json(tmp_path/'scene.json', ir)
    save_json(tmp_path/'keys.json', dict(version=1, events=[
        dict(frame=i, button=key, down=True) for i, key in enumerate('DSA', start=first_frame)]))
    state = tmp_path/'state.json'
    run = subprocess.run([ROOT/'build/node_view.exe', '--project-root', ROOT/'examples/Willowmere',
                          '--ir', tmp_path/'scene.json', '--frames', str(first_frame+5), '--output', state,
                          '--trace-streaming', '--input-replay', tmp_path/'keys.json'], capture_output=True, timeout=60)
    assert run.returncode == 0, run.stderr
    messages = [json.loads(line) for line in run.stdout.splitlines() if line.startswith(b'{')]
    return messages, json.loads(state.read_bytes())


@pytest.mark.parametrize('prefetch', [0, 16])
def test_streaming_keeps_previous_cell_when_mesh_load_fails(tmp_path, prefetch):
    ir = streaming_route()
    ir['scene']['features']['gameplay']['world_streaming']['prefetch_mib'] = prefetch
    flower = next(e for e in ir['scene']['entities'] if e['id'] == 'flower')
    flower['mesh'] = 'assets/models/missing.glb'
    messages, saved = run_streaming_route(tmp_path, ir)
    errors = [m['message'] for m in messages if m['event'] == 'node_error']
    assert len(errors) == 1 and 'missing.glb' in errors[0]
    assert saved['scene']['streamed_chunks'] == [[0, 0]]


def test_scene_reset_discards_inflight_prefetch_for_same_mesh(tmp_path):
    compiler = tool('clang++')
    if not compiler:
        pytest.skip('Native compiler not installed')
    source = tmp_path / 'prefetch_reset.cpp'
    source.write_text(r"""
#include "mesh_prefetch.hpp"
#include <iostream>
#include <latch>

std::latch decoding_old{1}, resume_old{1}, published_new{1};
std::latch second_decoding{1}, resume_second{1}, second_finished{1};

// This standalone worker test replaces the SDL image loader and its teardown.
extern "C" void SDLCALL SDL_CleanupTLS(void) {}

rt::MeshData rt::LoadGltf(const std::filesystem::path& path,rt::ImageDecoders*,rt::ModelImages*) {
    static int revision = 0;
    MeshData mesh;
    if (path.filename() == "shared.glb") {
        mesh.minimum.x = ++revision;
        if (revision == 1) {
            decoding_old.count_down();
            resume_old.wait();
        }
    } else if (path.filename() == "second.glb") {
        second_decoding.count_down();
        resume_second.wait();
    } else if (path.filename() == "third.glb") {
        second_finished.count_down();
        throw std::runtime_error("end of budget test");
    } else if (path.filename() == "z.glb") {
        // The single worker must have processed shared.glb before starting z.glb.
        published_new.count_down();
        throw std::runtime_error("end of batch");
    }
    return mesh;
}

int main() {
    rt::MeshPrefetch queue;
    const auto root = std::filesystem::current_path();
    uint64_t bytes = 0;
    queue.schedule(root, {"old.glb", "shared.glb"}, 1024 * 1024);
    decoding_old.wait();
    bool attempted=false;
    queue.stage_one([&](const auto& name, const auto&) {
        attempted=name=="old.glb";
        return false;  // An upload that does not fit must still be ready on entry.
    });
    auto old = queue.finish(bytes);
    const auto old_bytes = bytes;

    queue.schedule(root, {"shared.glb", "z.glb"}, 1024 * 1024);
    resume_old.count_down();
    published_new.wait();
    auto replacement = queue.finish(bytes);
    if (!attempted || old.size() != 1 || !old.contains("old.glb") || old_bytes != sizeof(rt::MeshData)) {
        std::cerr << "Reset must retire only the mesh that finished before the reset";
        return 1;
    }
    if (replacement.size() != 1 || !replacement.contains("shared.glb")
        || replacement.at("shared.glb").minimum.x != 2 || bytes != sizeof(rt::MeshData)) {
        std::cerr << "Replacement must contain only revision 2 and count its storage once";
        return 1;
    }
    queue.schedule(root, {"first.glb", "second.glb", "third.glb"}, sizeof(rt::MeshData));
    second_decoding.wait();
    queue.stage_one([](const auto& name, const auto&) { return name == "first.glb"; });
    resume_second.count_down();
    second_finished.wait();
    auto pending = queue.finish(bytes);
    if (pending.size() != 1 || !pending.contains("second.glb") || bytes != sizeof(rt::MeshData)) {
        std::cerr << "A successful GPU upload must free the CPU budget for the next model";
        return 1;
    }
}
""", encoding='utf-8')
    executable = tmp_path / 'prefetch_reset.exe'
    includes = ['runtime/include', 'deps/include', 'deps/glm-1.0.1', 'deps/flecs-4.1.6',
                'deps/RmlUi-6.3/Backends', 'deps/RmlUi-6.3/Include',
                'deps/SDL3-3.4.18/x86_64-w64-mingw32/include']
    command = [compiler, '-std=c++20', '-static', '-DFLECS_CUSTOM_BUILD', '-DFLECS_OS_API_IMPL',
               *[f'-I{ROOT/p}' for p in includes], source, '-o', executable]
    build = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, timeout=90)
    assert build.returncode == 0, build.stderr
    run = subprocess.run([executable], cwd=tmp_path, capture_output=True, text=True, timeout=10)
    assert run.returncode == 0, run.stderr


@pytest.mark.parametrize('upload', [0, 1])
def test_adjacent_prefetch_skips_active_and_cached_meshes(tmp_path, upload):
    ir = streaming_route()
    config = ir['scene']['features']['gameplay']['world_streaming']
    config.update(prefetch_mib=1, cache_mib=16, upload_mib_per_frame=upload)
    config['chunks'].append([4, 0])
    config['entity_cells']['far'] = [4, 0]
    ir['scene']['entities'].append(dict(ir['scene']['entities'][-1], id='far', mesh='assets/models/cattail.glb'))
    messages, saved = run_streaming_route(tmp_path, ir, first_frame=10)
    assert not [m for m in messages if m['event'] == 'node_error']
    changes = [m for m in messages if m['event'] == 'streaming']
    assert [m['prefetch_requests'] for m in changes] == [1, 0, 0, 0]
    assert 0 < changes[1]['prefetch_bytes'] <= 1024 * 1024
    assert changes[1]['prefetch_hits'] == 1
    assert changes[1]['decode_ms'] >= 0
    assert changes[1]['gpu_mesh_bytes'] >= changes[1]['resource_bytes']
    assert changes[1]['sync_loads'] == 0
    assert changes[1]['staged_hits'] == upload
    frames = [m for m in messages if m['event'] == 'stream_frame']
    uploads = [m for m in frames if m['stage_bytes']]
    assert len(uploads) == upload
    assert all(m['staged_bytes'] + m['cached_mesh_bytes'] <= 16 * 1024**2 for m in frames)
    if upload:
        assert uploads[0]['frame'] < changes[1]['frame']
        assert uploads[0]['stage_bytes'] <= 1024**2
        assert changes[1]['sync_upload_ms'] == 0
    assert changes[-1]['reused_meshes'] == 2
    assert saved['variables']['hit']['value']


def same_cell_scene():
    scene = streamed_scene()
    config = scene['features']['gameplay']['world_streaming']
    config.update(prefetch_mib=4, cache_mib=1, upload_mib_per_frame=1)
    # Each granite model fits in the inactive cache, but two do not.
    flower = next(e for e in scene['entities'] if e['id'] == 'flower')
    flower['mesh'] = 'assets/models/granite-2.glb'
    return scene, flower['mesh']


@pytest.mark.parametrize('action', ['Spawn Entity', 'Clone Entity'])
def test_same_cell_entity_consumes_staged_mesh_once(tmp_path, action):
    scene, mesh = same_cell_scene()
    graph = GraphBuilder('Activate a staged mesh without entering its cell')
    inputs = {'Mesh': mesh} if action == 'Spawn Entity' else {'Source': 'flower'}
    for key, node, values in [('D', action, inputs), ('S', 'Destroy Entity', {'Entity': 'spawned_1'}),
                              ('A', action, inputs)]:
        graph.add(key, 'On Key Pressed', Filter=key)
        graph.add('action' + key, node, **values)
        graph.connect(key, 'Out', 'action' + key, 'In')
    messages, _ = run_streaming_route(tmp_path, graph.compile(scene), first_frame=60)
    assert not [m for m in messages if m['event'] == 'node_error']
    initial, active, removed, reused = [m for m in messages if m['event'] == 'streaming']
    assert initial['chunks'] == active['chunks'] == removed['chunks'] == reused['chunks'] == [[0, 0]]
    assert initial['meshes'] == removed['meshes']
    assert active['meshes'] == reused['meshes'] == sorted(initial['meshes'] + [mesh])
    frames = [m for m in messages if m['event'] == 'stream_frame']
    upload, = [m for m in frames if m['stage_bytes']]
    assert upload['frame'] < active['frame']
    assert active['staged_hits'] == 1 and reused['reused_meshes'] == 1
    assert active['sync_loads'] == reused['sync_loads'] == 0
    assert active['sync_upload_ms'] == reused['sync_upload_ms'] == 0
    assert removed['cached_mesh_bytes'] == upload['stage_bytes']
    assert reused['cached_mesh_bytes'] == 0
    assert all(m['staged_bytes'] == 0 for m in frames if m['frame'] >= active['frame'])


def test_same_cell_retirement_shares_budget_with_unrelated_staged_mesh(tmp_path):
    scene, _ = same_cell_scene()
    graph = GraphBuilder('Retire one mesh while its neighbor is staged')
    graph.add('D', 'On Key Pressed', Filter='D')
    graph.add('destroy', 'Destroy Entity', Entity='rock')
    graph.connect('D', 'Out', 'destroy', 'In')
    messages, _ = run_streaming_route(tmp_path, graph.compile(scene), first_frame=60)
    assert not [m for m in messages if m['event'] == 'node_error']
    initial, removed = [m for m in messages if m['event'] == 'streaming']
    assert initial['chunks'] == removed['chunks'] == [[0, 0]]
    frames = [m for m in messages if m['event'] == 'stream_frame']
    upload, = [m for m in frames if m['stage_bytes']]
    assert upload['frame'] < removed['frame']
    retired_bytes = initial['resource_bytes'] - removed['resource_bytes']
    assert retired_bytes + upload['stage_bytes'] > 1024**2
    assert removed['cached_mesh_bytes'] == retired_bytes
    assert all(m['cached_mesh_bytes'] + m['staged_bytes'] <= 1024**2 for m in frames)


@pytest.mark.parametrize('cache,upload', [(0, 8), (1, 8), (8, 1)])
def test_upload_budget_preserves_decoded_model_for_entry(tmp_path, cache, upload):
    ir = streaming_route()
    config = ir['scene']['features']['gameplay']['world_streaming']
    config.update(prefetch_mib=8, cache_mib=cache, upload_mib_per_frame=upload)
    flower = next(e for e in ir['scene']['entities'] if e['id'] == 'flower')
    flower['mesh'] = 'assets/models/spruce-close-1.glb'
    messages, saved = run_streaming_route(tmp_path, ir, first_frame=30)
    assert not [m for m in messages if m['event'] == 'node_error']
    entry = next(m for m in messages if m['event'] == 'streaming' and m['frame'] > 0)
    assert entry['prefetch_hits'] == 1 and entry['staged_hits'] == 0
    assert entry['sync_loads'] == 0 and entry['sync_upload_ms'] > 0
    assert all(not m['stage_bytes'] for m in messages if m['event'] == 'stream_frame')
    assert saved['variables']['hit']['value']


def test_oversized_prefetch_falls_back_to_synchronous_load(tmp_path):
    ir = streaming_route()
    ir['scene']['features']['gameplay']['world_streaming']['prefetch_mib'] = 1
    flower = next(e for e in ir['scene']['entities'] if e['id'] == 'flower')
    flower['mesh'] = 'assets/models/lake-basin.glb'
    messages, saved = run_streaming_route(tmp_path, ir, first_frame=10)
    assert not [m for m in messages if m['event'] == 'node_error']
    changes = [m for m in messages if m['event'] == 'streaming']
    assert changes[0]['prefetch_requests'] == 1
    assert changes[1]['prefetch_bytes'] == changes[1]['prefetch_hits'] == 0
    assert changes[1]['sync_loads'] == 1
    assert changes[1]['sync_load_ms'] > 0 and changes[1]['sync_upload_ms'] > 0
    assert flower['mesh'] in changes[1]['meshes']
    assert saved['variables']['hit']['value']


def test_budgeted_cache_reuses_backtracked_meshes(tmp_path):
    ir = streaming_route()
    ir['scene']['features']['gameplay']['world_streaming']['cache_mib'] = 16
    messages, saved = run_streaming_route(tmp_path, ir)
    assert not [m for m in messages if m['event'] == 'node_error']
    changes = [m for m in messages if m['event'] == 'streaming']
    assert all(0 <= m['cached_mesh_bytes'] <= 16 * 1024 * 1024 for m in changes)
    assert changes[0]['cached_mesh_bytes'] == 0 < changes[1]['cached_mesh_bytes']
    assert changes[-1]['reused_meshes'] == 2
    assert changes[0]['meshes'] == changes[-1]['meshes']
    assert saved['variables']['hit']['value']


@pytest.mark.parametrize('prefetch,upload', [(0, 0), (16, 0), (16, 8)])
def test_cell_entry_shares_identical_images_between_models(tmp_path, prefetch, upload):
    ir = streaming_route()
    scene = ir['scene']
    config = scene['features']['gameplay']['world_streaming']
    next(entity for entity in scene['entities'] if entity['id'] == 'rock')['mesh'] = 'assets/models/grass.glb'
    config['entity_cells'] = {entity['id']: [0, 0] for entity in scene['entities']}
    config.update(prefetch_mib=prefetch, cache_mib=16, upload_mib_per_frame=upload)
    if upload:
        scene['features']['3d'] = {'presentation': {'fps': 10}}
    base = next(entity for entity in scene['entities'] if entity['id'] == 'flower')
    for model in ['birch-1', 'birch-2', 'granite-1', 'granite-2', 'granite-3']:
        scene['entities'].append(dict(base, id=model, mesh=f'assets/models/{model}.glb'))
        config['entity_cells'][model] = [1, 0]
    messages, saved = run_streaming_route(tmp_path, ir, first_frame=60 if prefetch else 1)
    assert not [m for m in messages if m['event'] == 'node_error']
    changes = [m for m in messages if m['event'] == 'streaming']
    entry = changes[1]
    assert entry['sync_loads'] == (0 if prefetch else 5)
    assert entry['prefetch_hits'] == (5 if prefetch else 0)
    if upload:
        # Only frames with spare render time can stage the next model.
        uploads = [m for m in messages if m['event'] == 'stream_frame'
                   and m['frame'] < entry['frame'] and m['stage_bytes']]
        assert 0 < entry['staged_hits'] == len(uploads) <= 5
    else:
        assert entry['staged_hits'] == 0
    assert entry['textures'] == 15
    assert entry['unique_textures'] == 5  # White plus two color/normal pairs.
    assert changes[2]['unique_textures'] == 0
    assert saved['variables']['hit']['value']


def test_streaming_reuses_shared_mesh_and_restores_edited_collision(tmp_path):
    messages, saved = run_streaming_route(tmp_path, streaming_route())
    assert not [m for m in messages if m['event'] == 'node_error']
    changes = [m for m in messages if m['event'] == 'streaming']
    assert [len(m['meshes']) for m in changes] == [3, 3, 1, 3]
    assert all(m['cached_mesh_bytes'] == m['reused_meshes'] == 0 for m in changes)
    assert all(m['prefetch_requests'] == m['prefetch_hits'] == m['prefetch_bytes'] == 0 for m in changes)
    assert changes[0]['meshes'] == changes[-1]['meshes']
    assert 'assets/models/grass.glb' in set(changes[0]['meshes']) & set(changes[1]['meshes'])
    assert changes[0]['resource_bytes'] == changes[-1]['resource_bytes'] > changes[2]['resource_bytes']
    assert changes[0]['textures'] > changes[2]['textures']
    assert saved['variables']['hit']['value']
    assert saved['entities']['rock']['position'] == [4, 0, 0]

