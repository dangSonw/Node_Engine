"""Exercise the editor drawing tools and library commit with real Qt events."""
from PySide6.QtCore import QPoint, QSettings, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QPushButton, QToolButton

from editor.core import sprites
from editor.core.document import create_project, default_scene, load_project
from editor.ui.main_window import MainWindow
from editor.ui.pixel_art import PixelArtDialog
from editor.ui.sprites import SpriteLibraryDialog


def draw_sprite(library):
    def paint():
        dialog = QApplication.activeModalWidget()
        try:
            dialog.name.setText('Spark')
            dialog.resolution.setCurrentIndex(2)
            dialog.select_color(QColor('#de452b'))
            QTest.mouseClick(dialog.canvas, Qt.LeftButton, pos=QPoint(6, 6))
            dialog.add.click()
        finally:
            if dialog.isVisible():
                dialog.reject()

    QTimer.singleShot(0, paint)
    next(button for button in library.findChildren(QPushButton)
         if button.text() == 'Draw Pixel Art…').click()


def test_drag_erase_undo_and_redo(app):
    dialog = PixelArtDialog()
    dialog.show()
    app.processEvents()
    canvas = dialog.canvas
    assert not dialog.add.isEnabled()
    red = next(button for button in dialog.findChildren(QToolButton)
               if button.toolTip() == '#e34055')
    red.click()
    QTest.mousePress(canvas, Qt.LeftButton, pos=QPoint(12, 12))
    QTest.mouseMove(canvas, QPoint(180, 12))
    QTest.mouseRelease(canvas, Qt.LeftButton, pos=QPoint(383, 12))
    assert all(canvas.image.pixelColor(x, 0) == QColor('#e34055') for x in range(16))
    assert dialog.add.isEnabled() and not dialog.resolution.isEnabled()
    dialog.undo.click()
    assert not dialog.add.isEnabled() and not dialog.undo.isEnabled()
    dialog.redo.click()
    QTest.mouseClick(canvas, Qt.RightButton, pos=QPoint(12, 12))
    assert canvas.image.pixelColor(0, 0).alpha() == 0
    dialog.eraser.click()
    QTest.mousePress(canvas, Qt.LeftButton, pos=QPoint(36, 12))
    QTest.mouseRelease(canvas, Qt.LeftButton, pos=QPoint(383, 12))
    assert not dialog.add.isEnabled()
    dialog.undo.click()
    assert canvas.image.pixelColor(15, 0).alpha() == 255
    dialog.name.setText('  ')
    assert not dialog.add.isEnabled()
    dialog.reject()


def test_large_canvas_keyboard_shortcuts_and_new_stroke(app):
    dialog = PixelArtDialog()
    dialog.show()
    dialog.activateWindow()
    app.processEvents()
    dialog.resolution.setCurrentIndex(3)
    canvas = dialog.canvas
    assert canvas.image.width() == 64
    QTest.mousePress(canvas, Qt.LeftButton, pos=QPoint(383, 383))
    QTest.mouseRelease(canvas, Qt.LeftButton, pos=QPoint(1, 1))
    assert all(canvas.image.pixelColor(i, i) == canvas.color for i in range(64))
    QTest.keySequence(canvas, QKeySequence(QKeySequence.StandardKey.Undo))
    assert not dialog.add.isEnabled()
    QTest.keySequence(canvas, QKeySequence(QKeySequence.StandardKey.Redo))
    assert dialog.add.isEnabled()
    dialog.undo.click()
    QTest.mouseClick(canvas, Qt.LeftButton, pos=QPoint(40, 1))
    assert not dialog.redo.isEnabled()
    dialog.reject()


def test_cancel_and_remove_leave_no_png(app, tmp_path):
    scene = default_scene()
    library = SpriteLibraryDialog(scene, tmp_path)
    QTimer.singleShot(0, lambda: QApplication.activeModalWidget().reject())
    library.draw()
    assert library.list.count() == 0
    draw_sprite(library)
    assert library.list.count() == 1
    library.reject()
    assert not library.drafts and not sprites.scene_assets(scene)
    library = SpriteLibraryDialog(scene, tmp_path)
    draw_sprite(library)
    library.remove()
    library.accept()
    assert not sprites.scene_assets(library.result_scene)
    assert not list(tmp_path.rglob('*.png'))


def test_collision_rolls_back_all_new_files_and_can_retry(app, tmp_path):
    library = SpriteLibraryDialog(default_scene(), tmp_path)
    draw_sprite(library)
    draw_sprite(library)
    first, last = [tmp_path / asset['texture'] for asset in sprites.scene_assets(library.result_scene)]
    last.parent.mkdir(parents=True)
    last.write_bytes(b'existing file')
    library.accept()
    assert library.result() != QDialog.Accepted and library.error.text()
    assert not first.exists() and last.read_bytes() == b'existing file'
    library.refresh(last.stem)
    library.remove()
    library.accept()
    assert library.result() == QDialog.Accepted
    assert first.exists() and last.read_bytes() == b'existing file'


def test_editor_draw_edit_undo_save_reload(app, tmp_path):
    project = create_project(tmp_path / 'editor', 'Drawing')
    settings = QSettings(str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat)
    window = MainWindow(project, settings)
    window.show()
    errors = []

    def configure():
        edit = QApplication.activeModalWidget()
        try:
            edit.fields['columns'].setText('3')
            edit.accept()
            errors.append(edit.error.text())
            edit.fields['columns'].setText('2')
            edit.accept()
        finally:
            if edit.isVisible():
                edit.reject()

    def library():
        dialog = QApplication.activeModalWidget()
        try:
            draw_sprite(dialog)
            QTimer.singleShot(0, configure)
            dialog.edit()
            dialog.accept()
        finally:
            if dialog.isVisible():
                dialog.reject()

    try:
        QTimer.singleShot(0, library)
        window.actions['Sprites…'].trigger()
        assert 'divide' in errors[0]
        asset, = sprites.scene_assets(window.scene)
        assert asset['name'] == 'Spark' and asset['filter'] == 'nearest' and asset['columns'] == 2
        path = sprites.texture_file(project.parent, asset)
        assert sprites.inspect_texture(path) == (32, 32)
        image = QImage(str(path))
        assert image.pixelColor(0, 0) == QColor('#de452b')
        assert image.pixelColor(1, 0).alpha() == 0
        window.actions['Undo'].trigger()
        assert not sprites.scene_assets(window.scene) and path.exists()
        window.actions['Redo'].trigger()
        assert window.save_project()
        assert sprites.scene_assets(load_project(project)[2]) == [asset]
    finally:
        window.saved_signature = window.signature()
        window.document_changed()
        window.close()


def test_outlines_fill_color_picker_and_reverse_drag(app):
    dialog = PixelArtDialog()
    dialog.show()
    app.processEvents()
    canvas = dialog.canvas

    def point(x, y):
        return QPoint(x * canvas.cell + 1, y * canvas.cell + 1)

    def shape(tool):
        dialog.tool.setCurrentText(tool)
        QTest.mousePress(canvas, Qt.LeftButton, pos=point(7, 8))
        QTest.mouseMove(canvas, point(13, 15))
        QTest.mouseRelease(canvas, Qt.LeftButton, pos=point(2, 3))
        assert canvas.image.pixelColor(13, 15).alpha() == 0

    shape('Rectangle')
    outline = canvas.color
    assert all(canvas.image.pixelColor(x, 3) == outline for x in range(2, 8))
    inside = QColor(58, 98, 143, 123)
    dialog.select_color(inside)
    dialog.tool.setCurrentText('Fill')
    QTest.mouseClick(canvas, Qt.LeftButton, pos=point(4, 5))
    assert canvas.image.pixelColor(6, 7) == inside
    assert canvas.image.pixelColor(1, 2).alpha() == 0
    dialog.select_color(QColor('red'))
    dialog.tool.setCurrentText('Pick color')
    QTest.mouseClick(canvas, Qt.LeftButton, pos=point(3, 4))
    assert canvas.color == inside and canvas.tool == 'Pencil'
    assert len(canvas.history) == 2
    dialog.undo.click()
    assert canvas.image.pixelColor(6, 7).alpha() == 0
    assert canvas.image.pixelColor(2, 3) == outline
    dialog.redo.click()
    assert canvas.image.pixelColor(6, 7) == inside
    dialog.undo.click()
    dialog.undo.click()
    shape('Line')
    assert all(canvas.image.pixelColor(i, i + 1) == inside for i in range(2, 8))
    dialog.undo.click()
    assert not dialog.add.isEnabled()
    shape('Ellipse')
    assert canvas.image.pixelColor(4, 5).alpha() == 0
    assert canvas.image.pixelColor(4, 3) == inside
    dialog.undo.click()
    assert not dialog.add.isEnabled()
    dialog.reject()


def edit_pixels(library, color, *, cancel=False):
    def paint():
        dialog = QApplication.activeModalWidget()
        try:
            dialog.select_color(color)
            QTest.mouseClick(dialog.canvas, Qt.LeftButton, pos=QPoint(1, 1))
            if not cancel:
                dialog.add.click()
        finally:
            if dialog.isVisible():
                dialog.reject()

    QTimer.singleShot(0, paint)
    next(button for button in library.findChildren(QPushButton)
         if button.text() == 'Edit Pixels…').click()


def test_reopen_png_draft_and_cancel_changes(app, tmp_path):
    library = SpriteLibraryDialog(default_scene(), tmp_path)
    draw_sprite(library)
    asset, = sprites.scene_assets(library.result_scene)
    edit_pixels(library, QColor('red'), cancel=True)
    assert sprites.scene_assets(library.result_scene) == [asset]
    assert library.drafts[asset['texture']].pixelColor(0, 0) == QColor('#de452b')
    edit_pixels(library, QColor('green'))
    assert len(library.drafts) == 1
    assert next(iter(library.drafts.values())).pixelColor(0, 0) == QColor('green')
    library.reject()
    assert not library.drafts and not list(tmp_path.rglob('*.png'))


def test_zoom_and_fill_respect_frame_edges_and_patch_history(app):
    image = QImage(1024, 1024, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    asset = dict(sprites.new_asset('assets/atlas.png'), columns=4, rows=2)
    dialog = PixelArtDialog(image=image, asset=asset)
    dialog.show()
    app.processEvents()
    dialog.zoom.setCurrentIndex(dialog.zoom.findData(4))
    canvas = dialog.canvas
    dialog.tool.setCurrentText('Fill')
    QTest.mouseClick(canvas, Qt.LeftButton, pos=QPoint(1025, 2049))
    assert canvas.image.pixelColor(511, 1023) == canvas.color
    assert canvas.image.pixelColor(255, 512).alpha() == 0
    assert canvas.image.pixelColor(256, 511).alpha() == 0
    assert canvas.image.pixelColor(512, 512).alpha() == 0
    assert canvas.history[0][1].sizeInBytes() == 256 * 512 * 4
    dialog.undo.click()
    assert canvas.image == image and not dialog.add.isEnabled()
    dialog.redo.click()
    assert canvas.image.pixelColor(256, 512) == canvas.color
    dialog.tool.setCurrentText('Pencil')
    for x in range(65):
        QTest.mouseClick(canvas, Qt.LeftButton, pos=QPoint(4 * x + 1, 1))
    assert len(canvas.history) == 64
    assert sum(patch.sizeInBytes() for _, patch in canvas.history) == 64 * 4
    dialog.reject()


def test_edit_shared_atlas_preserves_original_and_scene_undo(app, tmp_path):
    from editor.core.document import save_json
    from editor.core.prefabs import capture_prefab

    project = create_project(tmp_path / 'project', 'Shared')
    path = project.parent / 'assets/atlas.png'
    path.parent.mkdir(exist_ok=True)
    image = QImage(27, 10, QImage.Format_ARGB32)
    image.fill(QColor('red'))
    assert image.save(str(path))
    before = path.read_bytes()
    scene = default_scene()
    atlas = dict(sprites.new_asset('assets/atlas.png'), id='a', columns=3, rows=2, filter='linear')
    other = dict(atlas, id='b')
    scene['sprite_assets'] = [atlas, other]
    scene['entities'][0]['sprite'] = dict(sprites.binding('a'), frame=5, flip_x=True)
    scene['prefab_assets'] = [capture_prefab(scene, 'player', 'Sprite', asset_id='sprite')]
    save_json(project.parent / 'scenes/main.json', scene)
    window = MainWindow(project, QSettings(str(tmp_path / 'prefs.ini'), QSettings.IniFormat))
    window.show()

    def paint():
        library = QApplication.activeModalWidget()
        try:
            edit_pixels(library, QColor('blue'))
            library.accept()
        finally:
            if library.isVisible():
                library.reject()

    try:
        QTimer.singleShot(0, paint)
        window.actions['Sprites…'].trigger()
        revised, untouched = sprites.scene_assets(window.scene)
        assert untouched == other and revised['texture'] != atlas['texture']
        assert revised == dict(atlas, texture=revised['texture'])
        assert window.scene['prefab_assets'][0]['sprite_assets'] == [revised]
        assert window.scene['entities'][0]['sprite'] == scene['entities'][0]['sprite']
        saved = sprites.texture_file(project.parent, revised)
        pixels = QImage(str(saved))
        assert pixels.size() == image.size()
        assert pixels.pixelColor(0, 0) == QColor('blue')
        assert pixels.pixelColor(26, 9) == QColor('red')
        window.actions['Undo'].trigger()
        assert sprites.scene_assets(window.scene) == [atlas, other]
        window.actions['Redo'].trigger()
        assert window.save_project()
        assert sprites.scene_assets(load_project(project)[2]) == [revised, other]
        assert path.read_bytes() == before
    finally:
        window.saved_signature = window.signature()
        window.document_changed()
        window.close()
