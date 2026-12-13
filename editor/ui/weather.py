"""Scene weather controls shared by preview and game export."""
from copy import deepcopy

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFormLayout, QHeaderView, QLabel, QPushButton, QSpinBox, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from editor.core.feature_pipeline import (
    MAX_WEATHER_ZONES, WEATHER_CONTROLS, WEATHER_WIND, WEATHER_ZONE_KINDS,
    validate_weather_zones, weather_multiplier_valid,
)


class WeatherZonesDialog(QDialog):
    def __init__(self, parent, zones, drying_time):
        super().__init__(parent)
        self.setWindowTitle("Surface zones")
        self.resize(720, 360)
        self.drying_time = drying_time
        layout = QVBoxLayout(self)
        note = QLabel(
            f"Set up to {MAX_WEATHER_ZONES} rectangles in world coordinates. "
            "The first match wins. Min is included and max is excluded. "
            "Drying time overrides the scene value. Leave the surface multiplier blank for 1.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Min X", "Min Z", "Max X", "Max Z", "Drying (s)", "Surface ×"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        layout.addWidget(self.table)
        self.error = QLabel()
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.add = buttons.addButton("Add zone", QDialogButtonBox.ActionRole)
        self.remove = buttons.addButton("Remove", QDialogButtonBox.ActionRole)
        self.up = buttons.addButton("Move up", QDialogButtonBox.ActionRole)
        self.down = buttons.addButton("Move down", QDialogButtonBox.ActionRole)
        self.add.clicked.connect(lambda: self._append(
            {"min": [-1, -1], "max": [1, 1], "dry_seconds": self.drying_time}))
        self.remove.clicked.connect(self._remove)
        self.up.clicked.connect(lambda: self._move(-1))
        self.down.clicked.connect(lambda: self._move(1))
        self.table.currentCellChanged.connect(self._update_buttons)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        for zone in zones:
            self._append(zone)
        self._update_buttons()

    def _update_buttons(self):
        row, total = self.table.currentRow(), self.table.rowCount()
        self.add.setEnabled(total < MAX_WEATHER_ZONES)
        self.remove.setEnabled(row >= 0)
        self.up.setEnabled(row > 0)
        self.down.setEnabled(0 <= row < total - 1)

    def _append(self, zone):
        row = self.table.rowCount()
        self.table.insertRow(row)
        values = [*zone["min"], *zone["max"], zone["dry_seconds"], zone.get("surface", "")]
        for col, value in enumerate(values):
            self.table.setItem(row, col, QTableWidgetItem(str(value)))
        self.table.setCurrentCell(row, 0)

    def _remove(self):
        self.table.removeRow(self.table.currentRow())
        self._update_buttons()

    def _move(self, step):
        row = self.table.currentRow()
        target = row + step
        for col in range(self.table.columnCount()):
            item = self.table.takeItem(row, col)
            self.table.setItem(row, col, self.table.takeItem(target, col))
            self.table.setItem(target, col, item)
        self.table.setCurrentCell(target, 0)

    def accept(self):
        zones = []
        for row in range(self.table.rowCount()):
            cells = [self.table.item(row, col).text().strip() for col in range(self.table.columnCount())]
            try:
                zone = dict(min=list(map(float, cells[:2])), max=list(map(float, cells[2:4])),
                            dry_seconds=float(cells[4]))
                if cells[5]:
                    zone["surface"] = float(cells[5])
            except ValueError:
                self.error.setText(f"Weather zone {row + 1} needs numeric bounds and drying time. "
                                   "Use a number or leave the surface multiplier blank.")
                return
            zones.append(zone)
        try:
            validate_weather_zones(zones)
        except ValueError as error:
            self.error.setText(str(error))
            return
        self.zones = zones
        super().accept()


class WeatherDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.setWindowTitle("Weather")
        self.setMinimumWidth(360)
        self.scene = window.scene
        current = self.scene.get("features", {}).get("3d", {}).get("weather")
        self.drafts = {current["kind"]: current.copy()} if current else {}
        self.active_kind = None

        form = QFormLayout(self)
        self.kind = QComboBox()
        self.kind.addItem("Disabled", "")
        for kind in WEATHER_WIND:
            self.kind.addItem(kind.capitalize(), kind)
        form.addRow("Preset", self.kind)

        self.fields = {}
        for key, (label, low, high, _) in WEATHER_CONTROLS.items():
            if key in ("particles", "seed"):
                field = QSpinBox()
                field.setSingleStep(256 if key == "particles" else 1)
            else:
                field = QDoubleSpinBox()
                field.setDecimals(3)
                field.setSingleStep(0.1 if key.startswith("wind_") else 0.05)
            field.setRange(low, high)
            self.fields[key] = field
            form.addRow(label, field)
        self.fields["surface"].setToolTip("Strength of wet surfaces or snow cover")
        self.fields["dry_seconds"].setToolTip(
            "Time for full rain or snow coverage to fade after precipitation stops. "
            "0 follows the intensity immediately.")
        self.fields["friction_multiplier"].setToolTip(
            "Scale contact friction on exposed ground in rain or snow. "
            "1 keeps dry friction. Intensity and surface strength blend the effect.")

        self.intensity_variable = QComboBox()
        self.intensity_variable.addItem("None", "")
        for name, value in self.scene.get("variables", {}).items():
            if weather_multiplier_valid(name, value):
                self.intensity_variable.addItem(name, name)
        self.intensity_variable.setToolTip("Multiply intensity by a numeric scene variable")
        form.insertRow(2, "Intensity multiplier", self.intensity_variable)
        self.lightning = QCheckBox("Lightning flashes")
        form.addRow(self.lightning)
        self.zones = QPushButton()
        self.zones.clicked.connect(self._edit_zones)
        form.addRow("Surface zones", self.zones)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

        if current:
            self.kind.setCurrentIndex(self.kind.findData(current["kind"]))
        self.kind.currentIndexChanged.connect(self._select_preset)
        self._select_preset()

    def _select_preset(self):
        if self.active_kind:
            self.drafts[self.active_kind] = self._current_weather()
        kind = self.kind.currentData()
        self.active_kind = kind
        for field in self.fields.values():
            field.setEnabled(bool(kind))
        self.intensity_variable.setEnabled(bool(kind))
        self.lightning.setEnabled(kind == "storm")
        self.zones.setEnabled(kind in WEATHER_ZONE_KINDS)
        self._zone_label()
        if not kind:
            self.lightning.setChecked(False)
            return

        draft = self.drafts.setdefault(kind, {"kind": kind})
        wind_x, wind_z = WEATHER_WIND[kind]
        defaults = {key: control[3] for key, control in WEATHER_CONTROLS.items()}
        defaults.update(wind_x=wind_x, wind_z=wind_z)
        self.initial = {}
        for key, field in self.fields.items():
            field.setValue(draft.get(key, defaults[key]))
            self.initial[key] = field.value()
        name = draft.get("intensity_variable", "")
        self.intensity_variable.setCurrentIndex(self.intensity_variable.findData(name))
        self.lightning.setChecked(draft.get("lightning", False))

    def _zone_label(self):
        count = len(self.drafts.get(self.active_kind, {}).get("zones", []))
        self.zones.setText(f"Edit zones ({count})…")

    def _edit_zones(self):
        draft = self._current_weather()
        zones = draft.get("zones", [])
        dialog = WeatherZonesDialog(self, zones, draft.get("dry_seconds", 0))
        if dialog.exec() and dialog.zones != zones:
            if dialog.zones:
                self.drafts[self.active_kind]["zones"] = dialog.zones
            else:
                self.drafts[self.active_kind].pop("zones", None)
            self._zone_label()

    def _current_weather(self):
        draft = self.drafts[self.active_kind].copy()
        # Keep omitted defaults and precision beyond the spin box's display.
        for key, field in self.fields.items():
            if field.value() != self.initial[key]:
                draft[key] = field.value()
        if name := self.intensity_variable.currentData():
            draft["intensity_variable"] = name
        else:
            draft.pop("intensity_variable", None)
        if self.lightning.isChecked() or "lightning" in draft:
            draft["lightning"] = self.lightning.isChecked()
        return draft

    def result_scene(self):
        scene = deepcopy(self.scene)
        if self.active_kind:
            three_d = scene.setdefault("features", {}).setdefault("3d", {})
            three_d["weather"] = self._current_weather()
        else:
            scene.get("features", {}).get("3d", {}).pop("weather", None)
        return scene
