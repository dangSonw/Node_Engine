"""HUD authoring, typed inputs and actual RmlUi progress and button state."""
from copy import deepcopy
import json
import subprocess
from xml.etree import ElementTree as ET

import pytest

from editor.core import game_hud, ui
from editor.core.builder import GraphBuilder
from editor.core.document import default_scene, save_json
from editor.core.registry import ROOT


def test_hud_nodescp_batch_undo_save_and_reopen(app, tmp_path):
    from PySide6.QtCore import QSettings
    from editor.core.document import create_project, load_project
    from editor.ui.main_window import MainWindow

    window = MainWindow(create_project(tmp_path/'Editor', 'Editor'),
                        QSettings(str(tmp_path/'prefs.ini'), QSettings.IniFormat))
    try:
        window.plugins.enable('nodescp')
        service = window.plugins.plugins['nodescp'].instance
        revision = service.revision()
        batch = dict(revision=revision, operations="""
variable.set('lives', 3)
variable.set('paused', 0)
hud.hearts('life', 'lives', 3)
hud.bar('health', 'lives', 3, segments=3)
hud.timer('clock', 75)
hud.counter('score', 4, label='Pts')
hud.iconButton('pause', 'pause', value='paused')
onsceneloaded() >> createwidget('hud','hud')
""")
        service.dispatch('edit.preview', batch)
        assert service.revision() == revision and not window.dirty
        applied = service.dispatch('edit.apply', batch)
        window.actions['Undo'].trigger()
        assert service.revision() == revision
        window.actions['Redo'].trigger()
        assert service.dispatch('project.validate', {})['valid']
        assert service.dispatch('project.save', dict(revision=applied['revision']))['saved']
        _, graph, scene = load_project(window.project_path)
        assert sorted(node['label'] for node in graph['nodes'] if node['id'] not in ('start', 'update')) == [
            'Create Widget', 'On Scene Loaded']
        asset, = ui.compile_bindings(scene)['ui_assets']
        assert asset['id'] == 'hud'
        assert ['health', 'range', 'lives', 0, 3] in asset['bindings']
        assert '01:15' in asset['rml']
    finally:
        window.dirty = False
        window.close()


def test_hud_editor_property_roundtrip(app, tmp_path, monkeypatch):
    from editor.ui.game_ui import HudDialog, TemplateDialog, UiLibraryDialog

    scene = default_scene()
    scene['variables'] = {'health': 42.}
    library = UiLibraryDialog(scene, tmp_path)
    library.create_empty()
    asset = library.result_scene['ui_assets'][0]
    dialog = TemplateDialog(asset, library)
    try:
        dialog.insert_control('Health / progress bar')
        assert dialog.tree.currentItem().text(1) == 'ne-hud-bar'
        unbound = dialog.markup.toPlainText()

        def edit(properties):
            properties.fields['value'].setCurrentText('health')
            properties.fields['max'].setText('100')
            properties.fields['segments'].setText('5')
            properties.fields['anchor'].setCurrentText('bottom-left')
            properties.accept()
            return properties.result()

        monkeypatch.setattr(HudDialog, 'exec', edit)
        dialog.edit_properties()
        assert 'bottom-left' in dialog.markup.toPlainText(), dialog.error.text()
        dialog.markup.undo()
        assert dialog.markup.toPlainText() == unbound
        dialog.markup.redo()
        dialog.accept()
        result = ui.compile_bindings(dict(scene, ui_assets=[dialog.asset]))
        assert result['ui_assets'][0]['bindings'] == [['bar','range','health',0,100]]
        assert asset['rml'] == game_hud.EMPTY
    finally:
        dialog.close()
        library.close()


def test_hud_replaces_one_panel_and_retains_unrelated_content():
    scene = default_scene()
    original = '<rml><head/><body><!-- keep --><p id="original">Old</p></body></rml>'
    scene['ui_assets'] = [dict(ui.new_asset(rml=original), id='hud')]
    args = dict(op='hud.bar', id='hp', segments=3, max=10, value=5)
    game_hud.apply_operation(scene, args)
    before = deepcopy(scene)
    game_hud.apply_operation(scene, args)
    assert before == scene
    game_hud.apply_operation(scene, dict(args, segments=1, value=17))
    text = scene['ui_assets'][0]['rml']
    assert '<!-- keep -->' in text
    root = ET.fromstring(text)
    assert len(root.findall('.//progress')) == 1
    assert float(root.find('.//progress').get('value')) == 1.
    assert root.find('body/p').text == 'Old'
    before = deepcopy(scene)
    for fields in [dict(id='original'), dict(max=0), dict(segments=0), dict(width='120%'),
                   dict(background='red;'), dict(frame=dict(src='../fake.png', width=20, height=20, border=3))]:
        with pytest.raises(ValueError):
            game_hud.apply_operation(scene, dict(args, **fields))
        assert scene == before


def test_short_form_controls_preview_click_and_reopen(app, tmp_path):
    from PySide6.QtCore import QSettings
    from editor.core.document import create_project, load_project
    from editor.ui.main_window import MainWindow
    from editor.core.projects import compile_project, project_snapshot

    path = create_project(tmp_path/'Editor', 'Editor')
    window = MainWindow(path, QSettings(str(tmp_path/'editor.ini'), QSettings.IniFormat))
    try:
        window.plugins.enable('nodescp')
        service = window.plugins.plugins['nodescp'].instance
        source = """vars(available=true, caption='Tiếp tục', confirmed=false)
hud.label('title',bind='caption',align='left',font=22)
hud.input('field','Phố & biển',limit=32)
hud.check('accept','confirmed')
hud.button('go','Xác nhận',enabled='available')
loaded()>>mount()
click('hud','go')>>sets(confirmed=True,caption=getwidgettext('hud','field'))"""
        revision = service.revision()
        params = dict(revision=revision, operations=source)
        assert service.dispatch('edit.preview', params)['valid']
        assert service.revision() == revision
        result = service.dispatch('edit.apply', params)
        window.actions['Undo'].trigger()
        assert service.revision() == revision
        window.actions['Redo'].trigger()
        service.dispatch('project.save', dict(revision=result['revision']))
        scene = load_project(path)[2]
        asset, = ui.compile_bindings(scene)['ui_assets']
        assert ['title','text','caption'] in asset['bindings']
        assert ['accept','checked','confirmed'] in asset['bindings']
        assert ['go','enabled','available'] in asset['bindings']
        assert 'Phố &amp; biển' in asset['rml']
        for change in ("hud.label('title',align='invalid')", "hud.input('field','123',limit=2)",
                       "hud.button('go',enabled='caption')", "hud.check('accept',1)"):
            with pytest.raises(ValueError):
                service.dispatch('edit.apply', dict(revision=result['revision'],operations=change))
            assert service.revision() == result['revision']
        ir = compile_project(project_snapshot(path))
        save_json(tmp_path/'game.json', ir)
    finally:
        window.dirty = False
        window.close()
    save_json(tmp_path/'input.json', dict(version=1, events=[
        dict(frame=1, type='move', x=884, y=502),
        dict(frame=1, type='button', button=0, down=True),
        dict(frame=1, type='button', button=0, down=False)]))
    cmd = [ROOT/'build/node_preview.exe', '--ir', tmp_path/'game.json', '--project-root', path.parent,
           '--ui-replay', tmp_path/'input.json', '--frames','4', '--viewport-size', '960', '540']
    run = subprocess.run(cmd, capture_output=True,timeout=15)
    assert run.returncode == 0, run.stderr
    snapshot = json.loads(run.stdout)
    controls = snapshot['ui']['widgets']['hud']['elements']
    assert controls['title']['text'] == 'Phố & biển'
    assert controls['go']['bounds'] == pytest.approx([808, 476, 136, 48], abs=1)
    assert controls['accept']['checked']
    assert not snapshot['logs']


def test_hud_binding_errors_are_compile_errors():
    scene = default_scene()
    scene['variables'] = dict(time=dict(type='string', value='1:00'))
    game_hud.apply_operation(scene, dict(op='hud.timer', id='clock', value='time'))
    with pytest.raises(ValueError, match='ne-bind-text'):
        ui.compile_bindings(scene)
    scene['variables']['time'] = 12.5
    game_hud.apply_operation(scene, dict(op='hud.hearts', id='lives', value='missing'))
    with pytest.raises(ValueError, match='missing'):
        ui.compile_bindings(scene)


@pytest.mark.parametrize('health,lives,seconds', [(-2, 0, -1), (50, 2, 125.75), (101, 3, 700)])
def test_game_hud_native(tmp_path, health, lives, seconds):
    from PySide6.QtGui import QImage

    (tmp_path/'assets').mkdir()
    image = QImage(32, 32, QImage.Format_RGBA8888)
    image.fill(0xff162441)
    assert image.save(str(tmp_path/'assets'/'frame.png'))
    frame = dict(src='assets/frame.png', width=32, height=32, border=8)
    scene = default_scene()
    scene['variables'].update(hp=health, lives=lives, seconds=seconds, score=23., paused=0.)
    controls = [
        dict(op='hud.bar', id='hp', value='hp', max=100, segments=5, frame=frame),
        dict(op='hud.hearts', id='lives', value='lives', max=3),
        dict(op='hud.timer', id='clock', value='seconds'),
        dict(op='hud.counter', id='points', value='score', label='Pts'),
        dict(op='hud.iconButton', id='pause', icon='pause', value='paused'),
    ]
    for control in controls:
        game_hud.apply_operation(scene, control)
    graph = GraphBuilder()
    graph.add('loaded', 'On Scene Loaded')
    graph.add('create', 'Create Widget', Template='hud', Widget='hud')
    graph.connect('loaded', 'Out', 'create', 'In')
    graph.add('click', 'On Button Click', **{'Widget Filter':'hud', 'Element Filter':'pause'})
    graph.add('pause', 'Set Variable', Name='paused', Value=1.)
    graph.connect('click', 'Out', 'pause', 'In')
    save_json(tmp_path/'hud.json', graph.compile(scene))
    events = [dict(frame=1, type='move', x=920, y=39),
              dict(frame=1, type='button', button=0, down=True),
              dict(frame=1, type='button', button=0, down=False)]
    save_json(tmp_path/'click.json', dict(version=1, events=events))
    result = subprocess.run([str(ROOT/'build/node_preview.exe'), '--ir', str(tmp_path/'hud.json'),
                             '--project-root', str(tmp_path), '--ui-replay', str(tmp_path/'click.json'),
                             '--frames', '3'], capture_output=True, timeout=15)
    assert result.returncode == 0, result.stderr
    state = json.loads(result.stdout)
    elements = state['ui']['widgets']['hud']['elements']
    assert elements['hp']['value'] == pytest.approx(min(1, max(0, health/100)))
    assert [elements[f'lives__{i}']['visible'] for i in (1,2,3)] == [lives >= i for i in (1,2,3)]
    n = max(0,int(seconds))
    assert elements['clock']['text'] == f'{n//60:02d}:{n%60:02d}'
    assert elements['points']['text'] == '23'
    assert state['variables']['paused'] == 1
    assert elements['pause__on']['visible']
    assert not elements['pause__off']['visible']
