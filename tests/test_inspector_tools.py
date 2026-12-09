from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFormLayout, QLineEdit, QToolButton

from editor.core.app_starters import create_starter_project
from editor.core.scene import entity
from editor.ui.main_window import MainWindow


def test_multi_edit_pin_filter_and_axis_reset(app,tmp_path):
    path = create_starter_project(tmp_path/'Inspect','Inspect','sandbox')
    window = MainWindow(path, QSettings(str(tmp_path/'layout.ini'),QSettings.IniFormat))
    tools = window.inspector_tools
    def field(name, kind=QLineEdit):
        return next(w for w in window.inspector.findChildren(kind) if w.accessibleName()==name)
    try:
        window.show()
        window.refresh_hierarchy('cube')
        ground = next(i for i in window.hierarchy.findItems('Ground',Qt.MatchExactly|Qt.MatchRecursive))
        ground.setSelected(True)
        target = field('Selection position Y')
        assert target.placeholderText()=='Mixed'
        target.setFocus()
        QTest.keyClicks(target,'3')
        QTest.keyClick(target,Qt.Key_Return)
        app.processEvents()
        for eid in ('cube','ground'):
            assert entity(window.scene,eid)['position'][1]==3
        window.actions['Undo'].trigger()
        assert set(window.selected_entity_ids())=={'cube','ground'}
        assert entity(window.scene,'cube')['position'][1]==.5
        assert entity(window.scene,'ground')['position'][1]==0
        window.actions['Redo'].trigger()
        tools.lock.click()
        window.refresh_hierarchy('camera')
        assert field('Selection position Y').text()=='3'
        field('Reset axis Y',QToolButton).click()
        assert window.selected_entity_id()=='camera' and entity(window.scene,'camera')['position'][1]==2.5
        for eid in ('cube','ground'):
            assert entity(window.scene,eid)['position'][1]==0
        tools.lock.click()
        assert field('camera position')
        tools.search.setText('rotation')
        form = window.inspector_form
        def row_visible(name):
            row,_=form.getWidgetPosition(field(name))
            return form.isRowVisible(row)
        assert row_visible('camera rotation') and not row_visible('camera name')
        tools.search.clear()
        assert row_visible('camera name')
        assert window.save_project()
    finally:
        window.dirty=False
        window.close()
