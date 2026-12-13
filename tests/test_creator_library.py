from contextlib import contextmanager
from copy import deepcopy
import json
from threading import Event, get_ident
import time

from PySide6.QtCore import QSettings, Qt

from editor.core.app_starters import create_starter_project
from editor.core.functions import new_function
from editor.core.registry import Registry
from editor.ui import creator_library
from editor.ui.main_window import MainWindow


def test_static_references_are_scoped_and_ignore_connected_literals(tmp_path):
    registry = Registry()
    assets = tmp_path / 'assets'
    assets.mkdir()
    (assets / 'ship.gltf').write_text(json.dumps({
        'asset': {'version': '2.0'}, 'animations': [{'name': 'Drift'}, {'name': 'Drift'}, {}]
    }))
    (assets / 'broken.glb').write_bytes(b'bad header')
    (assets / 'opening.webm').write_bytes(b'metadata only')
    function = new_function('Launch')
    function['graph']['nodes'].append(dict(id='play', type=17001, values={'Sound': 'bell'}))
    scene = {
        'entities': [dict(id='ship', name='Hull', mesh='assets/ship.gltf')],
        'ui_assets': [dict(id='menu', name='Start', rml='<rml><video src="assets/opening.webm"/></rml>')],
        'prefab_assets': [dict(id='vessel', name='Ship'), dict(id='boat', base='vessel', name='Boat')],
        'prefab_instances': [dict(prefab='vessel', root='ship')],
        'audio_assets': [dict(id='bell', name='Bell', file='assets/bell.wav')],
        'features': {'3d': {'animation': {'states': {'Steer': {'clip': 'Drift'}}}}}
    }
    graph = {
        'nodes': [dict(id='run', type=function['id']),
                  dict(id='move', type=13002, values={'Clip': 'Drift', 'Entity': 'ship'}),
                  dict(id='dynamic', type=17001, values={'Sound': 'bell'}),
                  dict(id='make', type=8034, values={'Prefab': 'vessel'})],
        'links': [{'from': ['source', 'Value'], 'to': ['dynamic', 'Sound']}],
        'functions': [function]
    }
    docs = {'port': dict(graph=graph, scene=scene),
            'sea': dict(graph={'functions': [new_function('Anchor')]}, scene=deepcopy(scene))}
    docs['sea']['graph']['functions'][0]['id'] = function['id']
    before = deepcopy(docs)
    manifest = {'portable_app': {'layout': 'menu', 'functions': {'save': 'app/save.js'}}}
    entries = creator_library.library_entries(tmp_path, manifest, docs, 'port', registry.nodes.values(),
                                              registry.categories, Event())
    assert docs == before
    index = {(entry.source, entry.value): entry for entry in entries}
    assert index['port', 'bell'].users == {'port / Launch / play'}
    assert not index['sea', 'bell'].users
    assert index['port', 'vessel'].users == {'port / make', 'port / ship', 'port / Boat (variant)'}
    assert index['port', str(function['id'])].users == {'port / run'}
    assert not index['sea', str(function['id'])].users
    assert index['port', 'menu'].users == {'Portable app'}
    assert index['Portable app', 'save'].path == 'app/save.js'
    assert index['assets/ship.gltf', 'Drift'].users == {'port / move'}
    assert {e.name for e in entries if e.kind == 'Animation'} == {'Animation 3', 'Drift', 'Drift (2)', 'Steer'}
    assert next(e for e in entries if e.kind == 'Video').users == {'port / Start', 'sea / Start'}
    assert 'GLB' in next(e for e in entries if e.name == 'broken.glb').details
    assert 'missing' in next(e for e in entries if e.name == 'bell.wav').details


def test_directory_iteration_error_keeps_other_assets(tmp_path, monkeypatch):
    assets = tmp_path / 'assets'
    broken = assets / 'unavailable'
    broken.mkdir(parents=True)
    (broken / 'old.png').write_bytes(b'old')
    (assets / 'icon.png').write_bytes(b'icon')
    scandir = creator_library.os.scandir

    def interrupted(entries):
        yield next(entries)
        raise OSError('Directory disappeared during enumeration')

    @contextmanager
    def scan(directory):
        with scandir(directory) as entries:
            yield interrupted(entries) if directory == broken else entries

    monkeypatch.setattr(creator_library.os, 'scandir', scan)
    sizes = dict(creator_library._asset_sizes(tmp_path, Event()))
    assert sizes == {'assets/unavailable/old.png': 3, 'assets/icon.png': 4}


def test_directory_metadata_refreshed_without_resolving_each_image(tmp_path, monkeypatch):
    folder = tmp_path / 'assets' / 'cảnh'
    folder.mkdir(parents=True)
    for i in range(16):
        (folder / f'{i}.png').write_bytes(bytes(i))
    (folder / 'hero.gltf').write_text(json.dumps({
        'asset': {'version': '2.0'}, 'images': [{'uri': '0.png'}, {'uri': 'missing.png'}]
    }))
    manifest = {'assets': ['assets/cảnh/0.png', 'app.css', '../outside.png']}
    (tmp_path / 'app.css').write_bytes(b'abc')
    resolved = []
    project_child = creator_library.project_child

    def track(root, relative):
        resolved.append(relative)
        return project_child(root, relative)

    def scan():
        entries = creator_library.library_entries(tmp_path, manifest, {}, '', (), {}, Event())
        return {entry.path: entry for entry in entries}

    monkeypatch.setattr(creator_library, 'project_child', track)
    first = scan()
    assert set(resolved) == {'assets', 'assets/cảnh/hero.gltf', 'assets/cảnh/missing.png', 'app.css'}
    assert first['assets/cảnh/0.png'].details == '0 bytes'
    assert first['assets/cảnh/0.png'].users == {'Project manifest', 'assets/cảnh/hero.gltf'}
    assert first['assets/cảnh/missing.png'].details == 'File missing'
    assert 'Metadata unavailable' in first['../outside.png'].details
    assert first['app.css'].details == '3 bytes'
    (folder / '0.png').write_bytes(b'changed')
    (folder / '1.png').unlink()
    (folder / 'missing.png').write_bytes(b'now present')
    refreshed = scan()
    assert refreshed['assets/cảnh/0.png'].details == '7 bytes'
    assert 'assets/cảnh/1.png' not in refreshed
    assert refreshed['assets/cảnh/missing.png'].details == '11 bytes'


def test_dialog_live_search_copy_and_reveal(app, tmp_path, monkeypatch):
    path = create_starter_project(tmp_path / 'Viewer', 'Viewer', 'viewer')
    window = MainWindow(path, QSettings(str(tmp_path / 'library.ini'), QSettings.IniFormat))
    window.scene['ui_assets'][0]['name'] = 'Unsaved view'
    before = window.adapter.document()
    original = creator_library.model_document
    reads = []

    def read_model(target):
        reads.append(get_ident())
        return original(target)

    monkeypatch.setattr(creator_library, 'model_document', read_model)
    dialog = creator_library.CreatorLibraryDialog(window)
    try:
        dialog.show()
        dialog.search.setText('UNSAVED apply')
        deadline = time.monotonic() + 6
        while dialog.timer.isActive() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        assert dialog.rows, dialog.details.toPlainText()
        assert reads and get_ident() not in reads
        assert dialog.current().name == 'Unsaved view'
        assert 'main / create' in dialog.details.toPlainText()
        dialog.kind.setCurrentText('Node')
        assert not dialog.copy.isEnabled() and not dialog.current()
        dialog.search.setText('18001 widget')
        dialog.copy.click()
        assert app.clipboard().text() == '18001'
        visible = [row for row, _, _ in dialog.rows if not row.isHidden()]
        assert visible == [dialog.table.currentItem()]
        dialog.search.setText('18001 widget nonexistent')
        assert not dialog.selected_entries() and not dialog.export_button.isEnabled()
        dialog.search.setText('18001 widget')
        assert [row for row, _, _ in dialog.rows if not row.isHidden()] == visible
        dialog.search.clear()
        dialog.kind.setCurrentText('Model')
        mesh = dialog.current().path
        assert dialog.reveal.isEnabled()
        dialog.reveal.click()
        assert window.output_tabs.currentWidget() == window.asset_page
        assert window.assets.currentItem().data(Qt.UserRole) == mesh
        assert window.adapter.document() == before
        assert window.scene['ui_assets'][0]['name'] == 'Unsaved view'
    finally:
        dialog.close()
        window.dirty = False
        window.close()
