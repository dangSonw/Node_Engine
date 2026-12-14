from unittest.mock import patch

import pytest
from PySide6.QtWidgets import QInputDialog, QMessageBox

from editor.core import creator_package
from editor.core.document import create_project, load_project
from editor.core.prefabs import instantiate_scene_prefab
from editor.core.projects import project_snapshot, compile_project
from editor.plugins import creator_recipe
from editor.ui.creator_library import CreatorLibraryDialog
from tests.test_creator_package import wait
from tests.test_nodescp import request
from tests.test_nodescp_graph_text import editor


SOURCE = 'assets/recipes/Beacon.nodescp'
RECIPE = """vars(${tag}_hp=3)
mesh.box('${tag}',[0,2,0])
mesh.sphere('${tag}_roof',[0,1,0],parent='${tag}')
hud.hearts('hp','${tag}_hp',3,template='${tag}_layout')
${tag}_glow=wave(time(),1)
prefab.capture('${tag}_kit','${tag}','Lantern')
"""


def transfer(tmp_path, window):
    root = create_project(tmp_path/'Source','Source').parent
    file = root / SOURCE
    file.parent.mkdir()
    file.write_text(RECIPE, encoding='utf8')
    package = tmp_path / 'Beacon.nepack'
    creator_package.write_package(package, root, [SOURCE])
    target = window.project_path.parent
    plan = creator_package.preview_package(package, target, window.scene)
    assert plan.additions == [SOURCE]
    assert creator_package.import_package(package, target, window.scene, plan) == window.scene
    assert (target / SOURCE).read_text('utf8') == RECIPE
    assert not window.dirty and not window.scene.get('prefab_assets')
    return target / SOURCE


def test_recipe_transfer_with_renaming_and_undo(app, editor, tmp_path):
    window, service = editor
    file = transfer(tmp_path, window)
    initial = service.revision()
    args = dict(revision=initial, source=SOURCE, ids={'tag':'beacon'})
    result = request(app,service.endpoint,'recipe.preview',**args)
    assert 'result' in result, result
    preview = result['result']
    assert preview['changes']['entities']['added'] == ['beacon', 'beacon_roof']
    assert preview['changes']['prefab_assets']['added'] == ['beacon_kit']
    assert 'beacon_glow' in preview['changes']['nodes']['added']
    assert all(not (file.parents[2] / path).exists() for path in preview['changes']['files']['added'])
    assert service.revision() == initial and not window.dirty
    args['fingerprint'] = preview['fingerprint']
    file.write_text(RECIPE + '# changed', encoding='utf8')
    assert 'changed' in request(app,service.endpoint,'recipe.apply',**args)['error']
    file.write_text(RECIPE, encoding='utf8')
    result = request(app,service.endpoint,'recipe.apply',**args)
    assert 'result' in result, result
    applied = result['result']
    assert applied['changes'] == preview['changes']
    assert window.scene['ui_assets'][0]['id'] == 'beacon_layout'
    window.actions['Undo'].trigger()
    assert service.revision() == initial
    window.actions['Redo'].trigger()
    assert service.revision() == applied['revision']
    with pytest.raises(ValueError, match='conflict'):
        creator_recipe.run(window,SOURCE,{'tag':'beacon'})
    preview2 = creator_recipe.run(window,SOURCE,{'tag':'second'})
    creator_recipe.run(window,SOURCE,{'tag':'second'},apply=True,approved=preview2['fingerprint'])
    assert window.save_project() and compile_project(project_snapshot(window.project_path))
    scene = load_project(window.project_path)[2]
    assert len(scene['prefab_assets']) == 2
    instantiated, _ = instantiate_scene_prefab(scene,'second_kit')
    assert len(instantiated['entities']) == len(scene['entities']) + 2


def test_library_preview_is_explicit(app, editor, tmp_path, monkeypatch):
    window, _ = editor
    transfer(tmp_path, window)
    dialog = CreatorLibraryDialog(window)
    try:
        dialog.show()
        wait(app,dialog)
        dialog.table.setCurrentItem(next(row for row, kind, _ in dialog.rows if kind=='NodeSCP Recipe'))
        assert dialog.recipe_button.isVisible()
        monkeypatch.setattr(QInputDialog, 'getText', lambda *a, **kw: ('tower',True))
        monkeypatch.setattr(QMessageBox, 'exec', lambda self: QMessageBox.Cancel)
        dialog.recipe_button.click()
        assert not window.dirty
        monkeypatch.setattr(QMessageBox, 'exec', lambda self: QMessageBox.Apply)
        dialog.recipe_button.click()
        wait(app,dialog)
        assert window.scene.get('prefab_assets'), dialog.details.toPlainText()
    finally:
        dialog.close()


def test_reject_changes_to_project_and_rollback(editor,tmp_path):
    window, service = editor
    file = transfer(tmp_path,window)
    initial = service.revision()
    for code in ("entity.put('player',{'name':'overwritten'})", "graph.prune()", "import os", "mesh.box('missing'"):
        file.write_text(code,encoding='utf8')
        with pytest.raises(ValueError):
            creator_recipe.run(window,SOURCE,{})
    with pytest.raises(ValueError):
        creator_recipe.run(window,'assets/../escape.nodescp',{})
    file.write_text(RECIPE,encoding='utf8')
    with pytest.raises(ValueError):
        creator_recipe.run(window,SOURCE,{'tag':"name' + code()"})
    preview = creator_recipe.run(window,SOURCE,{'tag':'tower'})
    with patch.object(creator_recipe, 'commit_batch', side_effect=RuntimeError('aborted')):
        with pytest.raises(RuntimeError,match='aborted'):
            creator_recipe.run(window,SOURCE,{'tag':'tower'},apply=True,approved=preview['fingerprint'])
    assert all(not (window.project_path.parent / path).exists() for path in preview['changes']['files']['added'])
    assert service.revision() == initial
