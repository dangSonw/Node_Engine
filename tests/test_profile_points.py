import json

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog

from editor.core.profile_mesh import profile_settings
from editor.ui.procedural_mesh import ProfileDialog


@pytest.fixture
def dialog(app, tmp_path):
    widget = ProfileDialog(tmp_path, None)
    widget.show()
    app.processEvents()
    yield widget
    widget.close()
    widget.deleteLater()


def drag(canvas, index, offset):
    start = canvas.handles()[index].toPoint()
    QTest.mousePress(canvas, Qt.LeftButton, pos=start)
    QTest.mouseMove(canvas, start + offset / 2)
    QTest.mouseMove(canvas, start + offset)
    QTest.mouseRelease(canvas, Qt.LeftButton, pos=start + offset)


@pytest.mark.parametrize('mode', ['Extrude', 'Sweep', 'Revolve'])
def test_drag_undo_redo_bake_and_reopen(dialog, tmp_path, mode):
    dialog.mode.setCurrentText(mode)
    canvas = dialog.canvas
    initial = dialog.profile.toPlainText()
    handle = canvas.handles()[1].toPoint()
    QTest.mouseClick(canvas, Qt.LeftButton, pos=handle)
    assert canvas.selected == 1
    assert dialog.profile.toPlainText() == initial and not dialog.undo.isEnabled()
    drag(canvas, 1, QPoint(25, -9))
    edited = json.loads(dialog.profile.toPlainText())
    old_x, old_y = json.loads(initial)[1]
    assert edited[1][0] > old_x and edited[1][1] > old_y
    assert dialog.undo.isEnabled()
    QTest.keyClick(canvas, Qt.Key_Z, Qt.ControlModifier)
    assert dialog.profile.toPlainText() == initial
    assert not dialog.undo.isEnabled() and dialog.redo.isEnabled()
    dialog.redo.click()
    assert canvas.vertices[1] == tuple(edited[1])
    dialog.bake()
    assert dialog.result() == QDialog.Accepted
    settings = profile_settings(tmp_path, dialog.relative)
    assert settings == (mode, edited, json.loads(dialog.path.toPlainText()), dialog.detail.value())
    reopened = ProfileDialog(tmp_path, None, settings=settings)
    try:
        assert reopened.canvas.vertices == canvas.vertices
        assert not reopened.undo.isEnabled()
        reopened.bake()
        assert reopened.relative == dialog.relative
    finally:
        reopened.deleteLater()


def test_explicit_closure_insert_delete_and_drag(dialog):
    canvas = dialog.canvas
    original = '[[0, 0], [2, 0], [1, 1], [0, 0]]'
    dialog.profile.setPlainText(original)
    assert len(canvas.vertices) == 3 and not dialog.remove_point.isEnabled()
    drag(canvas, 0, QPoint(-15, -10))
    edited = json.loads(dialog.profile.toPlainText())
    assert edited[-1] == edited[0] != [0, 0]
    dialog.add_point.click()
    assert len(canvas.vertices) == 4 and canvas.selected == 1
    QTest.keyClick(canvas, Qt.Key_Left)
    QTest.keyClick(canvas, Qt.Key_Delete)
    result = json.loads(dialog.profile.toPlainText())
    assert result[0] == result[-1] and result[0] != edited[0]
    for _ in range(3):
        dialog.undo.click()
    assert dialog.profile.toPlainText() == original


def test_double_click_inserts_on_nearest_edge_and_histories_stay_local(dialog):
    canvas = dialog.canvas
    handles = canvas.handles()
    pos = ((handles[2] + handles[3]) / 2).toPoint() + QPoint(0, 12)
    QTest.mouseDClick(canvas, Qt.LeftButton, pos=pos)
    assert len(canvas.vertices) == 5 and canvas.selected == 3
    assert (canvas.handles()[3].toPoint() - pos).manhattanLength() <= 1
    dialog.mode.setCurrentText('Revolve')
    assert not dialog.undo.isEnabled()
    handles = canvas.handles()
    pos = ((handles[0] + handles[1]) / 2).toPoint()
    QTest.mouseDClick(canvas, Qt.LeftButton, pos=pos)
    assert len(canvas.vertices) == 5 and canvas.selected == 1
    assert 0 < canvas.vertices[1][1] < 0.4
    before = dialog.profile.toPlainText()
    drag(canvas, 1, QPoint(0, 100))
    assert dialog.profile.toPlainText() == before
    dialog.mode.setCurrentText('Extrude')
    assert canvas.selected == 3
    dialog.undo.click()
    assert len(canvas.vertices) == 4
    dialog.mode.setCurrentText('Revolve')
    assert dialog.profile.toPlainText() == before
    dialog.undo.click()
    assert len(canvas.vertices) == 4


@pytest.mark.parametrize('bad', ['[', '[[1, 2], [3, 4], [5, NaN]]', '[[1, 2], [1, 2], [3, 4]]'])
def test_invalid_json_preserved_for_correction(dialog, bad):
    initial = dialog.profile.toPlainText()
    dialog.profile.selectAll()
    dialog.profile.insertPlainText(bad)
    assert not dialog.canvas.vertices and not dialog.add_point.isEnabled()
    dialog.bake()
    assert dialog.relative is None and dialog.error.text()
    assert dialog.profile.toPlainText() == bad
    dialog.undo.click()
    assert dialog.profile.toPlainText() == initial
    assert dialog.add_point.isEnabled() and not dialog.error.text()


def test_revolve_point_limits(dialog):
    dialog.mode.setCurrentText('Revolve')
    dialog.profile.setPlainText('[[1,0],[1,1]]')
    assert not dialog.remove_point.isEnabled()
    dialog.profile.setPlainText(json.dumps([[1, y] for y in range(128)]))
    assert not dialog.add_point.isEnabled()
    dialog.remove_point.click()
    assert dialog.add_point.isEnabled()
