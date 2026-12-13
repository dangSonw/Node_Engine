"""Actual SDL_GPU pixels, image formats, sampler behavior and asset failures."""
from copy import deepcopy
import json
import os
from pathlib import Path
import struct
import subprocess
import pytest
from PySide6.QtGui import QColor, QImage
from editor.core.builder import GraphBuilder
from editor.core.registry import ROOT
from editor.core.compiler import compile_graph
from editor.core.document import load_project, save_json
from editor.core.runtime_build import current
from tools.create_texture_demo import create


@pytest.fixture(scope='module')
def gpu(tmp_path_factory):
    executable = ROOT / ('build/node_view.exe' if os.name == 'nt' else 'build/node_view')
    if not executable.exists(): pytest.skip('Build the graphical runtime before these tests')
    assert current(executable), 'Rebuild the native runtime before GPU tests'
    project = create(tmp_path_factory.mktemp('textures'))
    _, graph, scene = load_project(project / 'project.json')
    original = json.loads((project / 'assets/board.gltf').read_text('utf-8'))
    def run(document=None, mesh='assets/board.gltf', label='capture', extra_meshes=()):
        if document is not None: save_json(project / mesh, document)
        changed = deepcopy(scene); changed['entities'][0]['mesh'] = mesh
        for i, path in enumerate(extra_meshes):
            changed['entities'].append(dict(changed['entities'][0], id=f'other{i}', mesh=path, position=[20+i,0,0]))
        save_json(project / 'generated/test.ir.json', compile_graph(graph, changed))
        capture = project / (label + '.bmp')
        result = subprocess.run([str(executable), '--ir', str(project / 'generated/test.ir.json'),
            '--project-root', str(project), '--frames', '2', '--capture', str(capture)],
            capture_output=True, text=True, encoding='utf-8', timeout=20)
        return result, QImage(str(capture))
    result, image = run()
    assert result.returncode == 0 and not image.isNull(), result.stderr
    return project, original, run, image


def rgb(image, x, y):
    pixels = image.height() / 8
    px, py = round(image.width()/2+x*pixels), round(image.height()/2-y*pixels)
    assert 0 <= px < image.width() and 0 <= py < image.height(), 'Sample is outside the current camera frustum'
    return image.pixelColor(px, py).getRgb()[:3]


@pytest.mark.parametrize('label,x,y,expected', [
    ('external PNG top left', -4.4, 1.9, (255, 0, 0)),
    ('opaque ignores zero alpha', -3.6, 1.9, (0, 255, 0)),
    ('UV bottom left', -4.4, 1.1, (0, 0, 255)),
    ('sRGB roundtrip', -3.6, 1.1, (128, 128, 128)),
    ('data URI mask solid', -2.4, 1.9, (255, 0, 0)),
    ('mask discarded hole', -1.6, 1.9, (11, 15, 21)),
    ('mask cutoff just above half', -2.4, 1.1, (0, 0, 255)),
    ('bufferView alpha blend linear', -.4, 1.1, (187, 187, 255)),
    ('transparent hole reveals opaque background', .4, 1.9, (255, 255, 255)),
    ('JPEG with percent-encoded filename', 2, 1.5, (32, 160, 225)),
    ('linear factor times COLOR_0', 4, 1.5, (188, 137, 255)),
    ('repeat red at u=.25', -4.6, -.9, (255, 0, 0)),
    ('repeat red again at u=1.25', -3.8, -.9, (255, 0, 0)),
    ('mirrored repeat at u=1.25', -1.8, -.9, (0, 255, 0)),
    ('clamp u above one', .2, -.9, (0, 255, 0)),
    ('UV1 plus transform scale and offset', 2, -1.5, (0, 255, 0)),
    ('mipmap minification averaged in linear space', 4, -1.5, (188, 188, 188)),
])
def test_gpu_reference_colors(gpu, label, x, y, expected):
    actual = rgb(gpu[3], x, y)
    assert all(abs(a-b) <= 2 for a, b in zip(actual, expected)), (label, actual, expected)


def test_glb_buffer_view_matches_gltf_pixels(gpu):
    result, image = gpu[2](mesh='assets/board.glb', label='glb')
    assert result.returncode == 0, result.stderr
    assert image == gpu[3]


def texture_stats(result):
    assert result.returncode == 0, result.stderr
    events = (json.loads(line) for line in result.stdout.splitlines() if line.startswith('{'))
    return next(event for event in events if event['event'] == 'scene_loaded')


def test_model_images_share_uploads_across_files_and_sources(gpu):
    # The same PNG appears as a relative file, data URI and binary view per board.
    result, image = gpu[2](extra_meshes=['assets/board.glb'], label='shared-boards')
    stats = texture_stats(result)
    assert stats['unique_meshes'] == 2 and stats['texture_bindings'] == 12
    assert stats['unique_textures'] == 4  # White, quadrants, JPEG, checkerboard.
    assert stats['texture_upload_bytes'] == 4 + 3 * 32 * 32 * 4
    assert image == gpu[3]


def test_model_images_separate_linear_and_mipmapped_bindings(gpu):
    _, original, run, reference = gpu
    document = deepcopy(original)
    # The base color must still be sampled as sRGB if the normal uses the same source.
    document['materials'][0]['normalTexture'] = {'index': 0}
    document['textures'][6]['source'] = 1
    result, image = run(document, mesh='assets/roles.gltf', label='roles')
    stats = texture_stats(result)
    # White, regular and mipmapped sRGB quadrants, linear quadrants, JPEG.
    assert stats['unique_textures'] == 5
    assert stats['texture_upload_bytes'] == 4 + 4 * 32 * 32 * 4
    assert rgb(image, -3.6, 1.1) == rgb(reference, -3.6, 1.1)


@pytest.mark.parametrize('prefetch,upload', [(0, 0), (16, 0), (16, 16)])
def test_streamed_models_reuse_large_images_and_create_missing_views(gpu, prefetch, upload):
    project, original, run, _ = gpu
    _, _, scene = load_project(project / 'project.json')
    # The larger PNG exceeds 8 MiB decoded but compresses to a few KiB.
    large = QImage(str(project / 'assets/images/quadrants.png')).scaled(1536, 1536)
    assert large.save(str(project / 'assets/images/large.png'))
    first = deepcopy(original)
    first['images'][0] = {'uri': 'images/large.png'}
    second = deepcopy(first)
    first['textures'][6]['sampler'] = 0
    second['materials'][0]['normalTexture'] = {'index': 0}
    save_json(project / 'assets/first.gltf', first)
    result, reference = run(second, mesh='assets/second.gltf', label='second')
    assert result.returncode == 0 and not reference.isNull(), result.stderr

    board = scene['entities'][0]
    board['mesh'] = 'assets/second.gltf'
    scene['entities'].append(dict(board, id='other', mesh='assets/first.gltf', position=[20, 0, 0]))
    scene['features'] = {'gameplay': {'world_streaming': {
        'radius': 0, 'chunks': [[0, 0], [1, 0]], 'entity_cells': {'board': [1, 0], 'other': [1, 0]},
        'cache_mib': 16, 'prefetch_mib': prefetch, 'upload_mib_per_frame': upload,
    }}}
    if upload:
        # The host only stages when rendering took less than half the frame
        # budget. Allow time for a full display refresh on a busy test GPU.
        scene['features']['3d'] = {'presentation': {'fps': 10}}
    graph = GraphBuilder('Load both boards')
    graph.add('start', 'On Key Pressed', Filter='D')
    graph.add('enter', 'Update World Streaming', Center=[1, 0])
    graph.connect('start', 'Out', 'enter', 'In')
    ir = project / 'generated/stream.ir.json'
    save_json(ir, graph.compile(scene))
    first_frame = 60 if prefetch else 1
    replay = project / 'generated/stream.keys.json'
    save_json(replay, dict(version=1, events=[dict(frame=first_frame, button='D', down=True)]))
    capture = project / 'stream.bmp'
    capture.unlink(missing_ok=True)
    result = subprocess.run([result.args[0], '--ir', str(ir), '--project-root', str(project),
                             '--trace-streaming', '--input-replay', str(replay),
                             '--frames', str(first_frame + 2), '--capture', str(capture)],
                            capture_output=True, text=True, encoding='utf-8', timeout=20)
    assert result.returncode == 0, result.stderr
    events = [json.loads(line) for line in result.stdout.splitlines() if line.startswith('{')]
    entry = next(e for e in events if e['event'] == 'streaming' and e['frame'] > 0)
    if prefetch:
        # Both meshes fit only when the decoded 9 MiB surface is charged once.
        assert 9 * 1024**2 <= entry['prefetch_bytes'] <= prefetch * 1024**2
        assert entry['prefetch_hits'] == 2 and entry['sync_loads'] == 0
        assert entry['staged_hits'] == (1 if upload else 0)
    else:
        assert entry['sync_loads'] == 2
    assert QImage(str(capture)) == reference
    # White, large sRGB and linear, quadrants, JPEG and both checker mip layouts.
    assert entry['unique_textures'] == 7


@pytest.mark.parametrize('end', [8, -4], ids=['short-header', 'truncated-bin'])
def test_incomplete_glb_is_rejected(gpu, end):
    project, _, run, _ = gpu
    data = (project / 'assets/board.glb').read_bytes()
    (project / 'assets/incomplete.glb').write_bytes(data[:end])
    result, _ = run(mesh='assets/incomplete.glb', label=f'incomplete-{end}')
    assert result.returncode != 0 and 'glTF' in result.stderr, result.stderr


def test_rgb24_rows_match_opaque_rgba(gpu):
    project, original, run, _ = gpu
    doc = deepcopy(original)

    def capture(label, pixel_format):
        # Padded RGB rows cover scalar-only, one block and multiple blocks with tails.
        for i, width in enumerate((3, 7, 13)):
            texture = QImage(width, 3, pixel_format)
            for y in range(texture.height()):
                for x in range(width):
                    texture.setPixelColor(x, y, QColor(20 + 16*x, 40 + 80*y, 230 - 9*x - 20*y))
            name = f'images/{label}-{width}.png'
            assert texture.save(str(project / 'assets' / name))
            doc['images'][i] = {'uri': name}
            doc['materials'][i]['alphaMode'] = 'BLEND'
        result, image = run(doc, mesh=f'assets/{label}.gltf', label=label)
        assert result.returncode == 0 and not image.isNull(), result.stderr
        return image

    reference = capture('rgba', QImage.Format_RGBA8888)
    assert capture('rgb', QImage.Format_RGB888) == reference


@pytest.mark.parametrize('kind,expected', [('uv', 'TEXCOORD'), ('png', 'PNG or JPEG'),
    ('large', 'Texture header exceeds'), ('escape', 'escapes'), ('missing', 'cannot find'),
    ('count', 'TEXCOORD'), ('filter', 'minification filter')])
def test_invalid_texture_fails_explicitly(gpu, kind, expected):
    project, original, run, _ = gpu
    doc = deepcopy(original)
    primitive = doc['meshes'][0]['primitives'][0]
    if kind == 'uv': primitive['attributes'].pop('TEXCOORD_0')
    elif kind == 'filter': doc['samplers'][0]['minFilter'] = 42
    elif kind == 'count': doc['accessors'][primitive['attributes']['TEXCOORD_0']]['count'] = 3
    elif kind in ('png', 'large'):
        data = b'not an image' if kind == 'png' else b'\x89PNG\r\n\x1a\n' + struct.pack('>I4sII', 13, b'IHDR', 100000, 100000)
        (project / 'assets/invalid.png').write_bytes(data)
        doc['images'][0] = {'uri': 'invalid.png'}
    elif kind == 'escape':
        (project / 'outside.png').write_bytes((project / 'assets/images/quadrants.png').read_bytes())
        doc['images'][0] = {'uri': '../outside.png'}
    else: doc['images'][0] = {'uri': 'missing.png'}
    result, _ = run(doc, mesh='assets/invalid.gltf', label='invalid-' + kind)
    assert result.returncode != 0
    # Filesystem diagnostics are localized; only the explicit error exit is portable here.
    if kind != 'missing': assert expected.lower() in result.stderr.lower(), result.stderr


def test_untextured_default_material_is_white(gpu):
    doc = deepcopy(gpu[1])
    primitive = doc['meshes'][0]['primitives'][0]
    primitive.pop('material')
    result, image = gpu[2](doc, mesh='assets/default.gltf', label='default')
    assert result.returncode == 0, result.stderr
    color = rgb(image, -4, 1.5)
    assert max(color) - min(color) <= 1 and min(color) > 100


def test_transparent_primitives_sorted_across_entities(gpu):
    doc = deepcopy(gpu[1])
    primitive = deepcopy(doc['meshes'][0]['primitives'][0])
    doc['materials'] = [{'pbrMetallicRoughness': {'baseColorFactor': c}, 'alphaMode': 'BLEND',
                         'extensions': {'KHR_materials_unlit': {}}} for c in ([1,0,0,.5],[0,0,1,.5])]
    doc['meshes'] = [{'primitives': [dict(primitive, material=i)]} for i in range(2)]
    doc['nodes'] = [{'mesh': 0}, {'mesh': 1, 'translation': [0,0,-.5]}]
    doc['scenes'][0]['nodes'] = [0,1]  # Near red is authored before distant blue.
    result, first = gpu[2](doc, mesh='assets/layers.gltf', label='layers')
    assert result.returncode == 0, result.stderr
    color = rgb(first, -4.4, 1.9)
    assert all(abs(a-b)<=2 for a,b in zip(color, (188,4,138))), color
    doc['scenes'][0]['nodes'] = [1,0]
    result, second = gpu[2](doc, mesh='assets/layers-reversed.gltf', label='layers-reversed')
    assert result.returncode == 0, result.stderr
    assert first == second


def test_texture_transform_rotation(gpu):
    doc = deepcopy(gpu[1])
    material = doc['materials'][doc['meshes'][0]['primitives'][-2]['material']]
    material['pbrMetallicRoughness']['baseColorTexture']['extensions']['KHR_texture_transform'] = {
        'texCoord': 1, 'offset': [1,0], 'rotation': 1.5707963267948966}
    result, image = gpu[2](doc, mesh='assets/rotated.gltf', label='rotated')
    assert result.returncode == 0, result.stderr
    assert rgb(image, 2.4, -1.9) == (0,0,255)


def test_embedded_jpeg_matches_external(gpu):
    import base64
    doc = deepcopy(gpu[1])
    data = (gpu[0] / 'assets/images/solid color.jpg').read_bytes()
    doc['images'][3] = {'uri': 'data:image/jpeg;base64,' + base64.b64encode(data).decode()}
    result, image = gpu[2](doc, mesh='assets/embedded-jpeg.gltf', label='embedded-jpeg')
    assert result.returncode == 0, result.stderr
    assert image == gpu[3]
