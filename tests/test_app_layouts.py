from zipfile import ZipFile
from xml.etree import ElementTree as ET

import pytest

from editor.core.app_widgets import WIDGETS, insert_widget
from editor.core.app_starters import create_app_project
from editor.core.document import load_project
from editor.core.portable_layout import export_android, layout_html
from editor.core.projects import compile_project, project_snapshot


@pytest.mark.parametrize('viewer', [False, True])
def test_direct_apk_staging_matches_studio_export(tmp_path, monkeypatch, viewer):
    from editor.app_build import prepare, stage_apk

    project = create_app_project(tmp_path/'Source', 'Dự án thử', viewer)
    monkeypatch.setattr('editor.core.portable_layout.secrets.token_urlsafe', lambda size: 'same-nonce')
    archive, config = prepare(project, tmp_path)
    staged = tmp_path/'staged'
    assert stage_apk(project, staged) == config
    with ZipFile(archive) as studio:
        sources = {name for name in studio.namelist() if name.startswith('app/src/main/')}
        assert {p.relative_to(staged).as_posix() for p in staged.rglob('*') if p.is_file()} == sources
        for name in sources:
            assert (staged/name).read_bytes() == studio.read(name)


@pytest.mark.parametrize('viewer',[False,True])
def test_app_starter_and_offline_exports(tmp_path, viewer):
    path=create_app_project(tmp_path/'Test App','Bộ điều khiển',viewer)
    manifest,graph,scene=load_project(path)
    assert compile_project(project_snapshot(path))['entry_scene']=='main'
    assert bool(manifest['assets']) == viewer
    template=scene['ui_assets'][0]
    assert graph['nodes'][1]['values']['Template']==template['id']
    html=layout_html(template['rml'],template['name'],path.parent)
    assert ('camera-controls' in html)==viewer
    assert ('data:model/gltf+json;base64,' in html)==viewer
    archive=tmp_path/'android.zip'
    export_android(archive,html,manifest['name'],template['id'])
    with ZipFile(archive) as project:
        assert project.testzip() is None
        assert project.read('app/src/main/assets/index.html').decode()==html
        assert 'APP_PACKAGE' not in project.read('app/build.gradle').decode()
        assert manifest['name'] in project.read('app/src/main/res/values/strings.xml').decode()
        assert project.getinfo('gradle/wrapper/gradle-wrapper.jar').file_size>1000
    with pytest.raises(FileExistsError):
        create_app_project(path.parent,'Other',viewer)
    assert load_project(path)[0]==manifest


def test_palette_repeat_insertion_and_references(tmp_path):
    markup='<rml><body><div><!-- widgets --></div></body></rml>'
    for category in WIDGETS.values():
        for label in category:
            for _ in range(2):
                markup,key=insert_widget(markup,label,'assets/model.gltf')
    body=ET.fromstring(markup).find('body/div')
    ids=[node.get('id') for node in body.iter() if 'id' in node.attrib]
    assert len(ids)==len(set(ids))
    with pytest.raises(ValueError,match='project asset'):
        layout_html('<rml><body><div ne-model="../model.glb"/></body></rml>','Model',tmp_path)


def test_structure_reorder_theme_variant_and_undo(app,tmp_path):
    from editor.core.ui import new_asset
    from editor.ui.game_ui import TemplateDialog
    from editor.ui.layout_designer import WIDGET_MIME
    original='<rml><head/><body><div id="a"><!-- widgets --></div><div id="b"/></body></rml>'
    dialog=TemplateDialog(new_asset('Test',original),root=tmp_path)
    try:
        dialog.show(); app.processEvents()
        palette_item=dialog.palette.topLevelItem(0).child(0)
        assert bytes(dialog.palette.mimeData([palette_item]).data(WIDGET_MIME)).decode()=='Text field'
        dialog.tree.dropped.emit('Text field',[0],'inside')
        assert ET.fromstring(dialog.markup.toPlainText()).find('body/div/input') is not None
        dialog.tree.dropped.emit([0,1],[1],'inside')
        assert ET.fromstring(dialog.markup.toPlainText()).find("body/div[@id='b']/input") is not None
        dialog.theme.setCurrentText('Forest'); dialog.theme.activated.emit(dialog.theme.currentIndex())
        field=dialog.tree.topLevelItem(0).child(1).child(0)
        dialog.tree.setCurrentItem(field)
        dialog.variant.setCurrentText('Warning'); dialog.variant.activated.emit(dialog.variant.currentIndex())
        edited=dialog.markup.toPlainText()
        assert 'ne-warning' in ET.fromstring(edited).find("body/div[@id='b']/input").get('class')
        assert '<!-- widgets -->' in edited and 'Forest' in edited and 'ne-warning' in layout_html(edited,'Test',tmp_path)
        for _ in range(4): dialog.markup.undo()
        assert dialog.markup.toPlainText()==original
        for _ in range(4): dialog.markup.redo()
        dialog.accept()
        assert dialog.asset['rml']==edited
    finally: dialog.close()
