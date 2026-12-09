import math
import time

import pytest
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication, QComboBox, QDoubleSpinBox

from editor.core.app_starters import create_starter_project
from editor.core.document import save_json
from editor.core.registry import ROOT
from editor.core.scene import entity
from editor.ui.main_window import MainWindow


@pytest.mark.skipif(not (ROOT/'build/node_view.exe').is_file(), reason='Native Windows scene preview required')
def test_place_on_inclined_surface_and_stretch(app, tmp_path):
    import json
    path = create_starter_project(tmp_path/'Place', 'Placement', 'sandbox')
    scene_file = path.parent/'scenes/main.json'
    scene = json.loads(scene_file.read_text('utf-8'))
    entity(scene, 'ground')['rotation'] = [0, 0, 30]
    entity(scene, 'cube')['position'] = [0, 4, 0]
    scene['entities'].append(dict(id='parent', name='Parent', position=[0,0,0], rotation=[0,0,15], scale=[1,1,1]))
    entity(scene, 'cube')['parent'] = 'parent'
    save_json(scene_file, scene)
    window = MainWindow(path, QSettings(str(tmp_path/'layout.ini'), QSettings.IniFormat))
    events = []
    window.runtime.message.connect(events.append)

    def wait(check):
        deadline = time.monotonic()+12
        while time.monotonic() < deadline:
            app.processEvents()
            if check():
                return
            time.sleep(.01)
        pytest.fail(str(events[-10:]) + window.console.toPlainText()[-500:])

    try:
        window.open_scene_view()
        wait(lambda: any(e.get('event') == 'metrics' for e in events))
        window.refresh_hierarchy('cube')
        window.actions['Drop to Ground'].trigger()
        wait(lambda: any(e.get('event') == 'placement_ready' for e in events))
        hit = next(e for e in events if e['event'] == 'placement_ready')
        assert hit['surface'] == 'ground'
        assert hit['normal'] == pytest.approx([-.5, math.sqrt(3)/2, 0])
        placed = entity(window.scene, 'cube')
        assert placed['rotation'] == pytest.approx([0,0,15], abs=1e-5)
        x, y, _ = placed['position']
        assert -math.sin(math.radians(15))*x + math.cos(math.radians(15))*y == pytest.approx(.5)
        window.actions['Undo'].trigger()
        assert entity(window.scene, 'cube')['position'] == [0,4,0]
        window.actions['Redo'].trigger()
        assert entity(window.scene, 'cube')['position'] == placed['position']

        def stretch():
            dialog = QApplication.activeModalWidget()
            dialog.findChild(QComboBox).setCurrentText('Z')
            dialog.findChild(QDoubleSpinBox).setValue(1.5)
            dialog.accept()
        QTimer.singleShot(0, stretch)
        window.actions['Stretch Along Axis…'].trigger()
        assert entity(window.scene, 'cube')['scale'] == [1,1,1.5]
        assert window.save_project()
    finally:
        window.dirty = False
        window.close()
        wait(lambda: not window.runtime.active)
