from copy import deepcopy

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QWidget

from editor.core.compiler import compile_graph
from editor.core.document import create_project, load_project
from editor.core.feature_pipeline import validate_feature_document
from editor.ui.main_window import MainWindow
from editor.ui.weather import WeatherDialog, WeatherZonesDialog


ZONE = {"min": [-1, -2], "max": [3, 4], "dry_seconds": 12.123456789}


@pytest.mark.parametrize("weather", [
    None, [], {}, {"kind": "Rain"}, {"kind": []},
    {"kind": "rain", "particles": 1.5}, {"kind": "rain", "particles": 32769},
    {"kind": "rain", "particles": True}, {"kind": "storm", "seed": -1},
    {"kind": "rain", "friction_multiplier": -.01}, {"kind": "storm", "friction_multiplier": 2.01},
    {"kind": "rain", "dry_seconds": -.01}, {"kind": "snow", "dry_seconds": 86401},
    {"kind": "fog", "seed": 1000001}, {"kind": "fog", "seed": 42.0},
    {"kind": "snow", "wind_x": -40.01}, {"kind": "dust", "wind_z": 40.01},
    {"kind": "drizzle", "intensity": float("nan")}, {"kind": "storm", "intensity": False},
    {"kind": "snow", "surface": 1.01}, {"kind": "blizzard", "surface": -0.1},
    {"kind": "storm", "lightning": 1}, {"kind": "rain", "lightning": True},
    {"kind": "rain", "intensity_variable": "missing"},
    {"kind": "rain", "intensity_variable": "flag"},
    {"kind": "rain", "intensity_variable": "é" * 65},
    {"kind": "rain", "intensity_variable": ""},
    {"kind": "rain", "zones": None}, {"kind": "rain", "zones": {}},
    {"kind": "dust", "zones": [ZONE]}, {"kind": "fog", "zones": [ZONE]},
    {"kind": "storm", "zones": [ZONE] * 9}, {"kind": "rain", "zones": [None]},
])
def test_invalid_weather(weather):
    scene = {"features": {"3d": {"weather": weather}},
             "variables": {"flag": {"type": "bool", "value": True}, "é" * 65: 1.0}}
    with pytest.raises(ValueError, match="(?i)weather"):
        validate_feature_document(scene)


@pytest.mark.parametrize("zone", [
    {"min": [0, 0], "max": [1, 1]}, dict(ZONE, extra=1), dict(ZONE, min=None),
    dict(ZONE, min=[-1]), dict(ZONE, max=[3, 4, 5]), dict(ZONE, max=[False, 4]),
    dict(ZONE, min=[-1000001, 0]), dict(ZONE, max=[3, float("inf")]),
    dict(ZONE, min=[1, 2], max=[1.00000001, 3]), dict(ZONE, max=[1, -3]),
    dict(ZONE, dry_seconds=True), dict(ZONE, dry_seconds=-1), dict(ZONE, dry_seconds=86401),
    dict(ZONE, surface=float("nan")), dict(ZONE, surface="1"), dict(ZONE, surface=1.01),
])
def test_invalid_weather_zone(zone):
    with pytest.raises(ValueError, match="Weather zone 2"):
        validate_feature_document({"features": {"3d": {"weather": {"kind": "rain", "zones": [ZONE, zone]}}}})


def test_weather_zones_table_and_validation(app):
    dialog = WeatherZonesDialog(None, [ZONE] * 7, 0)
    dialog.add.click()
    assert dialog.table.rowCount() == 8 and not dialog.add.isEnabled()
    assert not dialog.down.isEnabled()
    dialog.table.item(7, 5).setText("0")
    dialog.up.click()
    assert dialog.table.item(6, 5).text() == "0"
    dialog.down.click()
    assert dialog.table.item(7, 5).text() == "0"
    dialog.table.setCurrentCell(0, 1)
    assert not dialog.up.isEnabled()
    dialog.remove.click()
    assert dialog.add.isEnabled()
    dialog.table.item(6, 0).setText("bad")
    dialog.accept()
    assert not dialog.result() and "Weather zone 7" in dialog.error.text()
    dialog.table.item(6, 0).setText("1")
    dialog.accept()
    assert not dialog.result() and "float32" in dialog.error.text()
    dialog.table.item(6, 0).setText("-1000000")
    dialog.accept()
    assert dialog.result()
    assert dialog.zones == [ZONE] * 6 + [dict(min=[-1000000, -1], max=[1, 1], dry_seconds=0, surface=0)]
    dialog.deleteLater()


def test_weather_presets_and_disabled_scene(app):
    window = QWidget()
    window.scene = {"variables": {}}
    dialog = WeatherDialog(window)
    assert dialog.result_scene() == window.scene
    assert not dialog.fields["particles"].isEnabled()
    for kind, x, z in [
        ("drizzle", .8, 0), ("rain", 2, 0), ("storm", 9, 2), ("snow", .7, 0),
        ("blizzard", 7, 2), ("dust", 6, 1), ("fog", 1, 0),
    ]:
        dialog.kind.setCurrentIndex(dialog.kind.findData(kind))
        assert {key: field.value() for key, field in dialog.fields.items()} == {
            "wind_x": x, "wind_z": z, "particles": 8192, "seed": 42, "intensity": 1, "surface": 1,
            "friction_multiplier": 1, "dry_seconds": 0,
        }
        assert dialog.lightning.isEnabled() == (kind == "storm")
        assert dialog.zones.isEnabled() == (kind not in ("fog", "dust"))
        assert not dialog.lightning.isChecked()
        scene = validate_feature_document(dialog.result_scene())
        assert scene["features"]["3d"]["weather"] == {"kind": kind}
    dialog.kind.setCurrentIndex(0)
    assert dialog.result_scene() == window.scene
    window.deleteLater()


def test_weather_preserves_precision_and_preset_edits(app):
    window = QWidget()
    storm = {"kind": "storm", "intensity": .7654321, "wind_x": -4.12345, "lightning": True}
    window.scene = {"features": {"3d": {"weather": storm, "atmosphere": {"preset": "Day"}}},
                    "variables": {"amount": .75, "count": {"type": "int", "value": 1},
                                  "flag": {"type": "bool", "value": True}, "é" * 65: 1}}
    before = deepcopy(window.scene)
    dialog = WeatherDialog(window)
    assert dialog.result_scene() == before
    assert dialog.intensity_variable.count() == 3
    dialog.intensity_variable.setCurrentIndex(dialog.intensity_variable.findData("count"))
    dialog.fields["particles"].setValue(0)
    dialog.kind.setCurrentText("Snow")
    assert not dialog.lightning.isChecked()
    dialog.kind.setCurrentText("Storm")
    expected = {**storm, "particles": 0, "intensity_variable": "count"}
    assert validate_feature_document(dialog.result_scene())["features"]["3d"]["weather"] == expected
    dialog.kind.setCurrentIndex(0)
    assert dialog.result_scene()["features"]["3d"] == {"atmosphere": {"preset": "Day"}}
    dialog.reject()
    assert window.scene == before
    window.deleteLater()


def test_weather_undo_save_and_compile(app, tmp_path, monkeypatch):
    path = create_project(tmp_path / "Weather", "Weather")
    window = MainWindow(path, QSettings(str(tmp_path / "settings.ini"), QSettings.IniFormat))
    try:
        window.scene["variables"]["é" * 64] = .75
        before = deepcopy(window.scene)
        dialog = WeatherDialog(window)
        dialog.kind.setCurrentText("Storm")
        dialog.lightning.setChecked(True)
        dialog.intensity_variable.setCurrentIndex(dialog.intensity_variable.findData("é" * 64))
        values = {"wind_x": -40, "wind_z": 40, "particles": 32768, "seed": 1000000,
                  "surface": 0, "intensity": .6, "friction_multiplier": .4, "dry_seconds": 15}
        for key, value in values.items():
            dialog.fields[key].setValue(value)
        def add_zone(zones):
            zones.add.click()
            zones.table.item(0, 2).setText("1.23456789")
            zones.accept()
            return zones.result()

        monkeypatch.setattr(WeatherZonesDialog, "exec", add_zone)
        dialog.zones.click()
        expected = dict(values, kind="storm", lightning=True, intensity_variable="é" * 64,
                        zones=[dict(min=[-1, -1], max=[1.23456789, 1], dry_seconds=15)])
        dialog.kind.setCurrentText("Fog")
        assert dialog.result_scene()["features"]["3d"]["weather"] == {"kind": "fog"}
        dialog.kind.setCurrentText("Storm")
        assert dialog.result_scene()["features"]["3d"]["weather"] == expected
        assert window.scene == before
        window.push_scene("Edit weather", dialog.result_scene())
        stack = window.adapter.graph.undo_stack()
        stack.undo()
        assert window.scene == before
        stack.redo()
        assert window.scene["features"]["3d"]["weather"] == expected
        assert window.save_project()
    finally:
        window.dirty = False
        window.close()
    _, graph, scene = load_project(path)
    assert scene["features"]["3d"]["weather"] == expected
    assert compile_graph(graph, scene)["scene"]["features"]["3d"]["weather"] == expected
