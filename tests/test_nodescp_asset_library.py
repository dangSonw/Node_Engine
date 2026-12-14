"""Library commands use the same preview, save, Undo and rollback paths as other scene edits."""
import csv
from hashlib import sha256
from pathlib import Path
import shutil
from xml.etree import ElementTree as ET

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtGui import QImage

from editor.core.animation_clips import model_clips
from editor.core.assets import model_dependencies
from editor.core.document import create_project, load_project
from editor.core.projects import compile_project, project_snapshot
from editor.core.registry import ROOT
from editor.plugins import asset_library
from editor.ui.main_window import MainWindow
from tests.test_nodescp import request
from tools.create_animated_robot import create


@pytest.fixture
def library(tmp_path, monkeypatch):
    root = tmp_path / 'Thư viện'
    (root / 'index').mkdir(parents=True)
    media = root / 'assets'
    create(media)
    image = QImage(32, 16, QImage.Format_RGBA8888)
    image.fill(0xff22dd88)
    assert image.save(str(media / 'coin.png'))
    image.fill(0xffed3823)
    assert image.save(str(media / 'gem.png'))
    shutil.copyfile(ROOT / 'examples/audio_demo/assets/effect.wav', media / 'chime.wav')
    rows = []
    for name, kind in [('robot.glb', '3D'), ('robot.gltf', '3D'), ('coin.png', '2D'),
                       ('gem.png', '2D'), ('chime.wav', 'Audio')]:
        data = (media / name).read_bytes()
        rows.append(dict(file=f'assets/{name}', pack='demo', title=Path(name).stem, kind=kind,
                         license='CC0-1.0', author='Fixture', source='local', info='sample',
                         sha256=sha256(data).hexdigest(), bytes=len(data)))
    with (root / 'index/assets.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    monkeypatch.setenv('NODEENGINE_LIBRARY', str(root))
    return root


@pytest.fixture
def editor(app, tmp_path, library):
    path = create_project(tmp_path / 'Game', 'Game')
    window = MainWindow(path, QSettings(str(tmp_path / 'prefs.ini'), QSettings.IniFormat))
    try:
        window.plugins.enable('nodescp')
        yield window, window.plugins.plugins['nodescp'].instance
    finally:
        window.dirty = False
        window.close()


def test_search_preview_and_pinned_dependencies(app, library):
    catalog = asset_library.dispatch(None, 'assets.search',
                                     dict(query='ROBot', kind='3d', pack='Demo', license='CC0-1.0', limit=1))
    assert catalog['total'] == 2 and len(catalog['assets']) == 1
    with pytest.raises(ValueError, match='ambiguous'):
        asset_library.dispatch(None, 'assets.preview', dict(source='demo/robot'))
    with pytest.raises(ValueError):
        asset_library.dispatch(None, 'assets.preview', dict(source='../robot.glb'))
    model = asset_library.dispatch(app, 'assets.preview', dict(source=catalog['assets'][0]['key']))
    assert model['triangles'] > 0 and 'Walk' in {c['name'] for c in model['clips']}
    assert '<model-viewer' in Path(model['viewer']).read_text('utf8')
    image = asset_library.dispatch(app, 'assets.preview', dict(source='demo/coin'))
    assert image['width'] == 32 and QImage(image['thumbnail']).height() == 16
    path = library / 'assets/coin.png'
    path.write_bytes(bytes(path.stat().st_size))
    with pytest.raises(ValueError, match='changed'):
        asset_library.dispatch(app, 'assets.preview', dict(source='demo/coin'))


def test_mixed_library_edit_save_undo_and_relocate(app, editor, tmp_path, library):
    window, service = editor
    root = window.project_path.parent

    def call(method, **params):
        reply = request(app, service.endpoint, method, **params)
        assert 'result' in reply, reply
        return reply['result']

    guide = call('describe')
    assert asset_library.METHODS.items() <= guide['methods'].items()
    assert asset_library.OPERATIONS.items() <= guide['operations'].items()
    coin = call('assets.search', query='coin')['assets'][0]
    robot = call('assets.preview', source='assets/robot.gltf')
    ops = [
        dict(op='assets.import', id='robot', source=robot['source'], fingerprint=robot['fingerprint']),
        dict(op='assets.import', id='coin', source=coin['key'], position=[1, 2, 3], columns=2),
        dict(op='assets.import', id='sound', source='demo/chime'),
    ]
    revision = service.revision()
    preview = call('edit.preview', revision=revision, operations=ops)
    assert not (root / 'assets/library').exists() and not window.dirty
    assert len(preview['changes']['files']['added']) == 4
    result = call('edit.apply', revision=revision, operations=ops)
    assert preview['elements'] == result['elements']
    before = result['elements']['1']['path']
    assert window.scene['library_assets']['coin']['license'] == 'CC0-1.0'
    assert window.scene['audio_assets'][0]['id'] == 'sound'
    assert window.scene['sprite_assets'][0]['texture'] == before
    assert any(e['id'] == 'coin' and e['position'] == [1, 2, 3] for e in window.scene['entities'])
    assert len(model_dependencies(root / result['elements']['0']['path'])) == 2
    window.actions['Undo'].trigger()
    assert service.revision() == revision
    window.actions['Redo'].trigger()
    assert service.revision() == result['revision']
    updated = call('edit.apply', revision=service.revision(), operations=[
        dict(op='ui.put', id='hud', name='HUD', rml=f'<rml><body><img src="{before}"/></body></rml>'),
        dict(op='assets.reimport', id='coin', source='demo/gem'),
        dict(op='assets.reimport', id='robot', source='assets/robot.glb'),
    ])
    after = updated['elements']['1']['path']
    assert after != before and (root / before).exists() and (root / after).exists()
    assert window.scene['sprite_assets'][0]['columns'] == 2
    assert after in window.scene['ui_assets'][0]['rml']
    window.actions['Undo'].trigger()
    assert window.scene['sprite_assets'][0]['texture'] == before
    window.actions['Redo'].trigger()
    assert call('project.save', revision=service.revision())['saved']
    copied = tmp_path / 'Copy'
    shutil.copytree(root, copied)
    project = copied / window.project_path.name
    _, _, reopened = load_project(project)
    assert str(library) not in str(reopened)
    assert reopened['library_assets']['coin']['path'] == after
    mesh = reopened['library_assets']['robot']['path']
    assert 'Walk' in {c.name for c in model_clips(copied / mesh, mesh)}
    assert compile_project(project_snapshot(project))


def test_compact_import_and_reimport_updates_editable_hud(editor):
    window, service = editor

    def edit(text):
        reply = service.dispatch('edit.apply', dict(revision=service.revision(), operations=text))
        return reply['elements']['0']['path']

    old = edit("assets.use('coin','demo/coin')\nhud.counter('score',7,icon='@coin')")
    assert old in window.scene['ui_assets'][0]['rml']
    new = edit("assets.reimport('coin','demo/gem')")
    hud = ET.fromstring(window.scene['ui_assets'][0]['rml'])
    assert new != old and hud.find('.//img').get('src') == new
    assert new in hud.find('.//div[@data-ne-hud]').get('data-ne-hud')
    image = window.project_path.parent / new
    data = image.read_bytes()
    image.unlink()
    stack = window.adapter.graph.undo_stack()
    index = stack.index()
    assert edit("assets.reimport('coin')") == new
    assert image.read_bytes() == data
    assert stack.index() == index


def test_kit_preview_and_apply_match_individual_imports(editor):
    window, service = editor
    revision = service.revision()
    robot = service.dispatch('assets.preview', dict(source='assets/robot.gltf'))
    coin = service.dispatch('assets.search', dict(query='coin'))['assets'][0]
    items = {
        'hero': dict(source=robot['source'], fingerprint=robot['fingerprint'], name='Người máy'),
        'token': dict(source=coin['key'], columns=2, position=[1, 2, 3]),
        'ping': 'demo/chime',
    }
    individual = [
        dict(op='assets.import', id='hero', **items['hero']),
        dict(op='assets.import', id='token', **items['token']),
        dict(op='assets.import', id='ping', source=items['ping']),
    ]
    expected = service.dispatch('edit.preview', dict(revision=revision, operations=individual))
    draft = dict(revision=revision, operations=f"assets.kit({items!r})")
    preview = service.dispatch('edit.preview', draft)
    assert preview['changes'] == expected['changes']
    assert preview['elements']['0'] == dict(zip(items, expected['elements'].values()))
    root = window.project_path.parent
    assert not (root / 'assets/library').exists() and not window.dirty
    result = service.dispatch('edit.apply', draft)
    assert result['elements'] == preview['elements']
    assert len(model_dependencies(root / result['elements']['0']['hero']['path'])) == 2
    assert window.scene['audio_assets'][0]['id'] == 'ping'
    window.actions['Undo'].trigger()
    assert service.revision() == revision
    window.actions['Redo'].trigger()
    assert service.revision() == result['revision']


def test_kit_pack_hud_and_invalid_member_rollback(editor, monkeypatch):
    window, service = editor
    revision = service.revision()
    root = window.project_path.parent
    for invalid in ['robot', 'missing', {'source': 'coin', 'op': 'assets.reimport'},
                    {'source': 'coin', 'id': 'rename'}, {'source': 'coin', 'fingerprint': 'wrong'},
                    {'source': 'coin', 'columns': 3}, None]:
        kit = dict(op='assets.kit', pack='demo', items=dict(token='coin', bad=invalid))
        with pytest.raises(ValueError, match='bad:'):
            service.dispatch('edit.apply', dict(revision=revision, operations=[kit]))
        assert not (root / 'assets/library').exists() and service.revision() == revision
    kit = "assets.kit({'token':'coin','bonus':'gem'},'demo')"
    with pytest.raises(ValueError, match='one library operation'):
        service.dispatch('edit.apply', dict(revision=revision, operations=kit + ";assets.use('bonus','demo/coin')"))
    draft = dict(revision=revision, operations=kit + ";hud.counter('points',7,icon='@token')")

    def fail(*args):
        assert len(list((root / 'assets/library').glob('*/media.png'))) == 2
        raise RuntimeError('Commit failed')

    with monkeypatch.context() as patch:
        patch.setattr(window, 'push_scene', fail)
        with pytest.raises(RuntimeError, match='Commit failed'):
            service.dispatch('edit.apply', draft)
    assert not (root / 'assets/library').exists() and service.revision() == revision
    result = service.dispatch('edit.apply', draft)
    assert result['elements']['0']['token']['path'] in window.scene['ui_assets'][0]['rml']


def test_library_changes_and_rollback(editor, library, monkeypatch):
    window, service = editor
    revision = service.revision()
    folder = window.project_path.parent / 'assets/library'
    source = 'assets/robot.gltf'
    pin = service.dispatch('assets.preview', dict(source=source))['fingerprint']
    op = dict(op='assets.import', id='actor', source=source, fingerprint=pin)
    resource = model_dependencies(library / source)[1]
    original = resource.read_bytes()
    resource.write_bytes(original + b'\0')
    with pytest.raises(ValueError, match='dependencies changed'):
        service.dispatch('edit.apply', dict(revision=revision, operations=[op]))
    resource.write_bytes(original)
    for invalid in [op, dict(op='assets.import', source='demo/gem', id='bad', columns=3),
                    dict(op='assets.import', source='demo/chime', id='invalid/id')]:
        with pytest.raises(ValueError):
            service.dispatch('edit.apply', dict(revision=revision, operations=[op, invalid]))
        assert not folder.exists() and not window.dirty and service.revision() == revision

    def fail(*args):
        assert folder.is_dir()
        raise RuntimeError('Commit failed')

    monkeypatch.setattr(window, 'push_scene', fail)
    with pytest.raises(RuntimeError, match='Commit failed'):
        service.dispatch('edit.apply', dict(revision=revision, operations=[op]))
    assert not folder.exists() and not window.dirty and service.revision() == revision
