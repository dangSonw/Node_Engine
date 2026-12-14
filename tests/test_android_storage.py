import hashlib
import json
import os
import shutil
from zipfile import ZipFile

import pytest

from editor.android_build import package_game_assets


def test_apk_excludes_only_verified_import_history_and_supports_undo(tmp_path):
    from editor.core.animation_keys import source_fingerprint
    payload = tmp_path / 'stage'
    library = payload / 'assets/library'
    assets = tmp_path / 'build/assets'

    def image(data):
        name = 'coin-' + hashlib.sha256(data).hexdigest()[:20]
        path = library / name / 'media.png'
        path.parent.mkdir(parents=True)
        path.write_bytes(data)
        return path.relative_to(payload).as_posix()

    old, new, changed = image(b'first'), image(b'second'), image(b'third')
    (payload / changed).write_bytes(b'edited')
    model = library / 'source'
    model.mkdir()
    (model / 'mesh.gltf').write_text(json.dumps(dict(asset=dict(version='2.0'), buffers=[dict(uri='mesh.bin')])))
    (model / 'mesh.bin').write_bytes(b'geometry')
    version = 'actor-' + source_fingerprint(model / 'mesh.gltf')[:20]
    model.rename(library / version)
    model_files = {'assets/library/' + version + '/' + file for file in ('mesh.gltf', 'mesh.bin')}
    coin = dict(id='coin', path=new)
    graph = dict(nodes=[])
    scene = dict(library_assets=dict(coin=coin, actor=dict(id='actor', path='assets/new.gltf')))
    snapshot = dict(scenes=dict(main=dict(scene=scene, graph=graph)))

    def package(manifest=None):
        package_game_assets(payload, assets, assets.parent, snapshot=snapshot, manifest=manifest)
        with ZipFile(assets/'game.zip') as archive:
            names = set(archive.namelist())
            assert names == json.loads((assets/'asset-sizes.json').read_text()).keys()
            return names

    assert package() == {new, changed}
    assert (payload / old).read_bytes() == b'first'
    coin['path'] = old
    assert package() == {old, changed}
    assert package(dict(assets=[new])) == {old, changed, new}
    snapshot['scenes']['extra'] = dict(scene=dict(ui_assets=[dict(rml=f'<img src="{new}"/>')]), graph=graph)
    assert package() == {old, changed, new}
    del snapshot['scenes']['extra']
    graph['nodes'] = [dict(type=8010)]
    assert package() == {old, changed, new} | model_files
    graph['nodes'] = []
    (payload / 'assets/ref.gltf').write_text(json.dumps(dict(asset=dict(version='2.0'),
        images=[dict(uri=new.removeprefix('assets/').replace('media', '%6dedia'))])))
    assert package() == {old, changed, new, 'assets/ref.gltf'}


def test_game_archive_tracks_content_across_independent_builds(tmp_path):
    payload = tmp_path / 'payload'
    payload.mkdir()
    (payload / '.model-assets.json').write_bytes(b'{}')
    (payload / 'game.ir.json').write_bytes(b'{}')
    texture = payload / 'đá.png'
    texture.write_bytes(b'rock')

    def package(work):
        assets = work / 'assets'
        package_game_assets(payload, assets, work)
        archive = assets / 'game.zip'
        revision = (assets / 'revision.txt').read_text()
        assert revision == hashlib.sha256(archive.read_bytes()).hexdigest()
        sizes = json.loads((assets / 'asset-sizes.json').read_text())
        assert sizes == {'game.ir.json': 2, texture.name: 4}
        with ZipFile(archive) as game:
            assert set(game.namelist()) == set(sizes)
            for name in sizes:
                data = (payload / name).read_bytes()
                assert game.read(name) == data
                assert game.getinfo(name).extra == b'NE\x20\x00' + hashlib.sha256(data).digest()
        return revision

    first = package(tmp_path / 'first')
    os.utime(texture, (1_600_000_000, 1_600_000_000))
    assert package(tmp_path / 'second') == first
    texture.write_bytes(b'sand')
    os.utime(texture, (1_600_000_000, 1_600_000_000))
    assert package(tmp_path / 'second') != first


def test_runtime_resources_match_staged_zip_and_invalidate_by_content(tmp_path):
    root = tmp_path / 'engine'
    payload = tmp_path / 'payload'
    payload.mkdir()
    (payload / 'game.ir.json').write_bytes(b'{}')
    (payload / 'mesh.bin').write_bytes(b'project')
    shader = root / 'runtime/shaders/Mesh.frag.spv'
    font = root / 'deps/RmlUi-6.3/Samples/assets/RobotoMono-Regular.ttf'
    notice = root / 'build/licenses/vendor/notice.txt'
    for source in (shader, font, notice):
        source.parent.mkdir(parents=True)
        source.write_bytes(source.name.encode())
    (shader.parent / 'Mesh.frag.hlsl').write_bytes(b'source')

    staged = tmp_path / 'staged'
    shutil.copytree(payload, staged)
    for source, folder in [(shader, 'shaders'), (font, 'fonts'), (notice, 'licenses/vendor')]:
        (staged / folder).mkdir(parents=True)
        shutil.copy2(source, staged / folder)
    old = tmp_path / 'old/assets'
    assets = tmp_path / 'new/assets'
    package_game_assets(staged, old, old.parent)
    package_game_assets(payload, assets, assets.parent, engine_root=root)
    for name in ('game.zip', 'asset-sizes.json', 'revision.txt'):
        assert (assets / name).read_bytes() == (old / name).read_bytes()
    assert set(payload.iterdir()) == {payload / 'game.ir.json', payload / 'mesh.bin'}

    timestamp = shader.stat().st_mtime_ns
    shader.write_bytes(b'x' * shader.stat().st_size)
    os.utime(shader, ns=(timestamp, timestamp))
    package_game_assets(payload, assets, assets.parent, engine_root=root)
    with ZipFile(assets / 'game.zip') as game:
        assert game.read('shaders/Mesh.frag.spv') == shader.read_bytes()
        assert game.read('licenses/vendor/notice.txt') == notice.read_bytes()
    notice.unlink()
    package_game_assets(payload, assets, assets.parent, engine_root=root)
    with ZipFile(assets / 'game.zip') as game:
        assert 'licenses/vendor/notice.txt' not in game.namelist()
    (payload / 'shaders').mkdir()
    (payload / 'shaders' / shader.name).write_bytes(b'model')
    with pytest.raises(ValueError, match='conflicts'):
        package_game_assets(payload, assets, assets.parent, engine_root=root)


def test_model_file_cannot_replace_runtime_directory_on_retry(tmp_path):
    root = tmp_path / 'engine'
    font = root / 'deps/RmlUi-6.3/Samples/assets/RobotoMono-Regular.ttf'
    notice = root / 'build/licenses/vendor/notice.txt'
    for source in (font, notice):
        source.parent.mkdir(parents=True)
        source.write_bytes(b'engine')
    payload = tmp_path / 'payload'
    (payload / 'licenses').mkdir(parents=True)
    (payload / 'game.ir.json').write_bytes(b'{}')
    assets = tmp_path / 'work/assets'
    package_game_assets(payload, assets, assets.parent, engine_root=root)
    published = {p: p.read_bytes() for p in assets.iterdir()}

    dependency = payload / 'licenses/vendor'
    dependency.write_bytes(b'model')
    with pytest.raises(ValueError, match='conflicts'):
        package_game_assets(payload, assets, assets.parent, engine_root=root)
    assert {p: p.read_bytes() for p in assets.iterdir()} == published

    dependency.rename(payload / 'licenses/vendor.bin')
    package_game_assets(payload, assets, assets.parent, engine_root=root)
    with ZipFile(assets / 'game.zip') as game:
        assert game.read('licenses/vendor.bin') == b'model'
        assert game.read('licenses/vendor/notice.txt') == b'engine'
