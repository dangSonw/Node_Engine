"""Exercise layered drawing through the asset browser and the actual scene undo stack."""
import json
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, QSettings, Qt, QTimer
from PySide6.QtGui import QColor, QContextMenuEvent, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QColorDialog, QPushButton

from editor.core import sprites, vector_art as art
from editor.core.document import create_project, default_scene, load_project
from editor.ui.main_window import MainWindow
from editor.ui.vector_art import VectorArtDialog


def drag(canvas, start, end):
    QTest.mousePress(canvas, Qt.LeftButton, pos=QPoint(*start))
    QTest.mouseMove(canvas, QPoint(*end))
    QTest.mouseRelease(canvas, Qt.LeftButton, pos=QPoint(*end))


def test_asset_inspector_vector_round_trip(app, tmp_path, monkeypatch):
    project = create_project(tmp_path / 'game', 'Vector')
    window = MainWindow(project, QSettings(str(tmp_path / 'prefs.ini'), QSettings.IniFormat))
    window.show()
    errors = []
    monkeypatch.setattr(QColorDialog, 'getColor', lambda *args: QColor('#ff963d'))

    def paint(dialog):
        dialog.name.setText('Beacon')
        dialog.size_box.setCurrentIndex(1)
        canvas = dialog.canvas
        drag(canvas, (395, 390), (45, 45))
        dialog.add_layer.click()
        dialog.list.item(0).setText('Glow')
        dialog.tool.setCurrentText('Ellipse')
        dialog.fill_button.click()
        drag(canvas, (100, 100), (340, 340))
        assert canvas.grab().toImage().pixelColor(220, 220) == QColor('#ff963d')
        dialog.down.click()
        assert canvas.grab().toImage().pixelColor(220, 220) == QColor('#2868ee')
        dialog.undo.click()
        dialog.redo.click()
        dialog.up.click()
        QTest.keyClick(dialog.list, Qt.Key_Space)
        assert not dialog.layer.visible
        assert canvas.grab().toImage().pixelColor(220, 220) == QColor('#2868ee')
        dialog.undo.click()
        dialog.add_layer.click()
        dialog.tool.setCurrentText('Polygon')
        for pos in ((70, 75), (130, 75), (95, 115)):
            QTest.mouseClick(canvas, Qt.LeftButton, pos=QPoint(*pos))
        assert not dialog.save_button.isEnabled()
        dialog.finish.click()
        dialog.tool.setCurrentText('Freehand')
        dialog.width_box.setValue(10)
        drag(canvas, (135, 300), (285, 300))
        dialog.list.item(0).setCheckState(Qt.Unchecked)
        dialog.save_button.click()
        assert not dialog.isVisible(), dialog.error.text()

    def revise(dialog):
        assert len(dialog.layers) == 3 and not dialog.layer.visible
        assert [s.kind for s in dialog.layer.shapes] == ['Polygon', 'Freehand']
        dialog.list.item(0).setCheckState(Qt.Checked)
        dialog.list.setCurrentRow(1)
        assert dialog.layer.name == 'Glow' and dialog.selected == 0
        dialog.width_box.setValue(15)
        drag(dialog.canvas, (220, 220), (300, 220))
        dialog.size_box.setCurrentIndex(3)
        dialog.save_button.click()
        assert not dialog.isVisible(), dialog.error.text()

    def open_inspector(action, label):
        def run_editor():
            dialog = QApplication.activeModalWidget()
            try:
                assert isinstance(dialog, VectorArtDialog)
                action(dialog)
            except Exception as error:
                errors.append(error)
            finally:
                if dialog.isVisible():
                    dialog.reject()

        def run_inspector():
            inspector = QApplication.activeModalWidget()
            try:
                inspector.future.result(timeout=5)
                inspector.receive()
                button = next(b for b in inspector.findChildren(QPushButton) if b.text() == label)
                assert button.isVisible()
                QTimer.singleShot(0, run_editor)
                button.click()
                if inspector.timer.isActive():
                    inspector.future.result(timeout=5)
                    inspector.receive()
                    assert inspector.edit_drawing.isVisible()
                    assert inspector.selected.endswith('.png')
            except Exception as error:
                errors.append(error)
            finally:
                inspector.reject()

        QTimer.singleShot(0, run_inspector)
        next(b for b in window.asset_page.findChildren(QPushButton) if b.text() == 'Inspect assets…').click()
        if errors:
            raise errors[0]

    try:
        open_inspector(paint, 'Draw Vector Art…')
        original, = sprites.scene_assets(window.scene)
        assert original['name'] == 'Beacon' and original['filter'] == 'linear'
        png = sprites.texture_file(project.parent, original)
        before = png.read_bytes()
        image = QImage(str(png))
        assert image.width() == 256 and image.pixelColor(5, 5).alpha() == 0
        assert image.pixelColor(128, 128) == QColor('#ff963d')
        assert image.pixelColor(40, 40) == QColor('#2868ee')
        assert window.save_project()
        assert window.open_project(project)
        source = original['texture'][:-4] + art.SOURCE_SUFFIX
        window.assets.setCurrentItem(next(window.assets.item(i) for i in range(window.assets.count())
                                          if window.assets.item(i).data(Qt.UserRole) == source))
        open_inspector(revise, 'Edit Vector Art…')
        revised, = sprites.scene_assets(window.scene)
        assert revised['id'] == original['id'] and revised['texture'] != original['texture']
        new_image = QImage(str(sprites.texture_file(project.parent, revised)))
        assert new_image.width() == 1024
        assert new_image.pixelColor(350, 500) == QColor('#2868ee')
        assert new_image.pixelColor(490, 685) == QColor('#172036')
        document = art.load(project.parent, revised['texture'][:-4] + art.SOURCE_SUFFIX)
        assert document.layers[1].shapes[0].width == 15
        assert art.render(document).convertToFormat(new_image.format()) == new_image
        window.actions['Undo'].trigger()
        assert sprites.scene_assets(window.scene) == [original] and png.read_bytes() == before
        window.actions['Redo'].trigger()
        assert window.save_project()
        assert sprites.scene_assets(load_project(project)[2]) == [revised]
    finally:
        window.saved_signature = window.signature()
        window.document_changed()
        window.close()


def test_vector_save_rollback_and_bad_source(tmp_path, monkeypatch):
    shape = art.Shape('Rectangle', ((20, 30), (200, 300)), '#80ff0000', '#ff000000', 0)
    drawing = art.Drawing(layers=(art.Layer('Tint', True, (shape,)),))
    scene = default_scene()
    monkeypatch.setattr(art, 'uuid4', lambda: SimpleNamespace(hex='drawing'))
    png = tmp_path / 'assets/sprites/drawing.png'
    png.parent.mkdir(parents=True)
    png.write_bytes(b'previous')
    with pytest.raises(FileExistsError):
        art.save(tmp_path, scene, drawing)
    assert list(png.parent.iterdir()) == [png] and png.read_bytes() == b'previous'
    png.unlink()
    after, source = art.save(tmp_path, scene, drawing)
    assert art.load(tmp_path, source) == drawing
    assert QImage(str(png)).pixelColor(100, 100).alpha() == 128
    assert not sprites.scene_assets(scene) and len(sprites.scene_assets(after)) == 1
    data = json.loads((tmp_path / source).read_text('utf-8'))
    data['layers'][0]['shapes'][0]['points'][0] = [1, 99999999]
    (tmp_path / source).write_text(json.dumps(data), 'utf-8')
    with pytest.raises(ValueError, match='coordinates'):
        art.load(tmp_path, source)
    with pytest.raises(ValueError, match='inside project assets'):
        art.load(tmp_path, '../external.vector.json')


def test_asset_list_context_menu_cancel(app, tmp_path):
    project = create_project(tmp_path / 'game', 'Vector')
    window = MainWindow(project, QSettings(str(tmp_path / 'prefs.ini'), QSettings.IniFormat))
    window.show()
    window.output_tabs.setCurrentWidget(window.asset_page)
    app.processEvents()
    opened = []

    def cancel():
        dialog = QApplication.activeModalWidget()
        opened.append(dialog.windowTitle())
        dialog.reject()

    def choose():
        menu = QApplication.activePopupWidget()
        menu.setActiveAction(menu.actions()[0])
        QTimer.singleShot(0, cancel)
        QTest.keyClick(menu, Qt.Key_Return)

    try:
        QTimer.singleShot(0, choose)
        viewport = window.assets.viewport()
        point = QPoint(5, 5)
        app.sendEvent(viewport, QContextMenuEvent(QContextMenuEvent.Mouse, point, viewport.mapToGlobal(point)))
        assert opened == ['Draw Vector Art']
        assert not sprites.scene_assets(window.scene)
        assert not list(project.parent.rglob('*.vector.json'))
    finally:
        window.close()
