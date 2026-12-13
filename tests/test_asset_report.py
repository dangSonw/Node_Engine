import json
import time
from PySide6.QtCore import QSettings
from editor.core.app_starters import create_starter_project
from editor.core.asset_report import asset_report
from editor.core.document import load_project,save_json
from editor.ui.asset_browser import AssetInspector,MODEL_MIME
from editor.ui.main_window import MainWindow


def test_lod_dependencies_across_scenes_and_direct_users(tmp_path):
    path = create_starter_project(tmp_path/'LOD', 'LOD', 'sandbox')
    manifest, graph, scene = load_project(path)
    cube, ground = [entity['mesh'] for entity in scene['entities'] if 'mesh' in entity]
    missing = 'assets/models/missing.glb'
    scene['features']['3d']['lod'] = {'models': {cube: ground}}
    other = {'features': {'3d': {'lod': {'models': {cube: missing, ground: missing}}}}}
    report = asset_report(path.parent, manifest, {
        'main': dict(graph=graph, scene=scene),
        'other': dict(graph={}, scene=other),
    })

    assert {ground, missing} <= report[cube].dependencies
    assert {'main / Ground', f'main / LOD / {cube}'} <= report[ground].users
    assert {'assets/models/grid.png', missing} <= report[ground].dependencies
    assert report[missing].users == {f'other / LOD / {cube}', f'other / LOD / {ground}'}
    assert 'File missing' in report[missing].problems


def test_dependencies_budgets_and_asset_drop(app,tmp_path):
    path=create_starter_project(tmp_path/'Sandbox','Sandbox','sandbox')
    manifest,graph,scene=load_project(path)
    docs={'main':dict(graph=graph,scene=scene)}
    mesh=scene['entities'][0]['mesh']
    ground=path.parent/'assets/models/ground.gltf'
    model=json.loads(ground.read_text())
    model['images'].append({'uri':'missing.png'}); save_json(ground,model)
    report=asset_report(path.parent,manifest,docs)
    assert report[mesh].triangles==12 and 'main / Cube' in report[mesh].users
    assert report['assets/models/grid.png'].dimensions==(256,256)
    missing=report['assets/models/missing.png']
    assert missing.problems and 'assets/models/ground.gltf' in missing.users
    assert missing.path in report['assets/models/ground.gltf'].dependencies
    settings=QSettings(str(tmp_path/'test.ini'),QSettings.IniFormat)
    window=MainWindow(path,settings)
    dialog=AssetInspector(path.parent,manifest,docs,mesh,settings,window)
    try:
        dialog.show()
        for _ in range(100):
            if dialog.records: break
            app.processEvents()
            time.sleep(.02)
        assert dialog.records and dialog.preview.isVisible(),dialog.details.text()
        dialog.mesh_budget.setValue(10); dialog.mode.setCurrentIndex(2)
        assert dialog.table.topLevelItemCount()==1 and dialog.table.currentItem().text(0)==mesh
        dialog.mode.setCurrentIndex(1); assert dialog.table.topLevelItemCount()==2
        window.asset_filter.setText('box-')
        items=[window.assets.item(i) for i in range(window.assets.count()) if not window.assets.item(i).isHidden()]
        assert len(items)==1 and 'box-' in items[0].text()
        drag=window.assets.mimeData(items)
        assert bytes(drag.data(MODEL_MIME)).decode()==mesh
        window.hierarchy.modelDropped.emit(mesh,'cube')
        added=window.scene['entities'][-1]
        assert added['parent']=='cube' and added['mesh']==mesh
        window.actions['Undo'].trigger(); assert len(window.scene['entities'])==3
    finally:
        dialog.close(); window.dirty=False; window.close()
