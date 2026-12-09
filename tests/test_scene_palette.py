import json
from PySide6.QtCore import QSettings,QTimer,Qt
from PySide6.QtWidgets import QApplication,QDialogButtonBox,QLineEdit
from editor.core.app_starters import create_starter_project
from editor.core.prefabs import add_scene_prefab
from editor.core.scene import entity
from editor.ui.main_window import MainWindow
from editor.ui.scene_palette import PRESET_MIME


def test_palette_preview_edit_drop_and_undo(app,tmp_path):
    path=create_starter_project(tmp_path/'Palette','Palette','sandbox')
    window=MainWindow(path,QSettings(str(tmp_path/'layout.ini'),QSettings.IniFormat))
    try:
        scene, asset=add_scene_prefab(window.scene,'cube','Block')
        scene['component_definitions']=[dict(id=1,name='Motor',properties=[dict(id=1,name='RPM',type='float',default=10.)])]
        window.push_scene('Add presets',scene,'cube')
        window.actions['Prefab and Component Palette'].trigger()
        palette=window.scene_palette
        assert window.output_tabs.currentWidget() is palette
        palette.search.setText('Block')
        assert palette.preview.currentItem().data(0,Qt.UserRole).endswith('.gltf')
        assert palette.orbit.isEnabled()

        def edit(index,text):
            dialog=QApplication.activeModalWidget()
            dialog.findChildren(QLineEdit)[index].setText(text)
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
            QTimer.singleShot(1000,dialog,dialog.reject)
        QTimer.singleShot(0,lambda:edit(2,'[2,2,2]'))
        palette.edit.click()
        data=palette.list.mimeData([palette.list.currentItem()])
        window.hierarchy.presetDropped.emit(json.loads(bytes(data.data(PRESET_MIME))),'camera')
        eid=window.selected_entity_id()
        block=entity(window.scene,eid)
        assert block['parent']=='camera' and block['scale']==[2,2,2],window.statusBar().currentMessage()
        palette.search.setText('Motor')
        QTimer.singleShot(0,lambda:edit(0,'32'))
        palette.edit.click()
        assert palette.preview.topLevelItem(0).text(1)=='32'
        palette.insert.click()
        assert entity(window.scene,eid)['components']['1']['properties']['1']==32
        window.actions['Undo'].trigger()
        assert '1' not in entity(window.scene,eid).get('components',{})
        assert window.save_project()
    finally:
        window.dirty=False
        window.close()
