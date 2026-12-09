"""Browse, preview, edit and place scene-owned component and prefab presets."""
from copy import deepcopy
from html import escape
from pathlib import Path
import json

from PySide6.QtCore import QMimeData, Qt
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
                               QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)
from editor.core.components import edit_instance
from editor.core.data_types import default_value
from editor.core.prefabs import PrefabLibrary, instantiate_scene_prefab
from editor.core.prefab_edits import reconcile_prefab_assets
from editor.core.scene import validate_scene

PRESET_MIME = 'application/x-nodeengine-scene-preset'


class PresetList(QListWidget):
    def mimeTypes(self):
        return [PRESET_MIME]

    def mimeData(self, items):
        data = QMimeData()
        if items:
            data.setData(PRESET_MIME, json.dumps(items[0].data(Qt.UserRole)).encode())
        return data


class ScenePalette(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Search prefabs and components…')
        layout.addWidget(self.search)
        pane = QSplitter()
        self.list = PresetList()
        self.list.setDragEnabled(True)
        self.preview = QTreeWidget()
        self.preview.setHeaderLabels(['Contents', 'Value'])
        pane.addWidget(self.list)
        pane.addWidget(self.preview)
        layout.addWidget(pane)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        self.insert = QPushButton('Add to scene')
        self.edit = QPushButton('Edit defaults…')
        self.orbit = QPushButton('Preview mesh…')
        for button in (self.insert, self.edit, self.orbit):
            bar.addWidget(button)
        bar.addStretch()
        self.search.textChanged.connect(self.populate)
        self.list.currentItemChanged.connect(self.describe)
        self.list.itemDoubleClicked.connect(self.add_current)
        self.insert.clicked.connect(self.add_current)
        self.edit.clicked.connect(self.edit_defaults)
        self.orbit.clicked.connect(self.open_preview)
        self.preview.currentItemChanged.connect(self.preview_selected)
        self.populate()

    def populate(self):
        previous = self.list.currentItem()
        key = previous.data(Qt.UserRole) if previous else None
        self.list.clear()
        query = self.search.text().casefold()
        for kind, library in [('Prefab','prefab_assets'),('Component','component_definitions')]:
            for asset in self.window.scene.get(library, []):
                if query not in (kind+' '+asset['name']).casefold():
                    continue
                item = QListWidgetItem(f"{asset['name']}   ·   {kind}")
                item.setData(Qt.UserRole,[kind,asset['id']])
                self.list.addItem(item)
                if item.data(Qt.UserRole)==key:
                    self.list.setCurrentItem(item)
        if not self.list.currentItem() and self.list.count():
            self.list.setCurrentRow(0)
        self.describe()

    def selection(self):
        item = self.list.currentItem()
        return item.data(Qt.UserRole) if item else (None, None)

    def library(self):
        scene = self.window.scene
        return PrefabLibrary(scene.get('prefab_assets',[]), scene.get('component_definitions',[]),
                             scene.get('material_assets',[]), scene.get('sprite_assets',[]))

    def describe(self, *_):
        self.preview.clear()
        kind, key = self.selection()
        self.edit.setEnabled(bool(kind))
        self.insert.setEnabled(bool(kind))
        self.insert.setText('Attach to entity' if kind=='Component' else 'Instantiate')
        self.orbit.setEnabled(False)
        if kind == 'Prefab':
            resolved = self.library().resolve(key)
            items = {}
            for e in resolved['entities']:
                item = QTreeWidgetItem([e['name'],Path(e.get('mesh','')).name])
                item.setData(0,Qt.UserRole,e.get('mesh',''))
                items[e['id']] = item
            for e in resolved['entities']:
                item = items[e['id']]
                parent = items.get(e.get('parent'))
                if parent is None: self.preview.addTopLevelItem(item)
                else: parent.addChild(item)
            self.preview.expandAll()
            self.preview.setCurrentItem(next((i for i in items.values() if i.data(0,Qt.UserRole)),items[resolved['root']]))
        elif kind == 'Component':
            schema = next(s for s in self.window.scene['component_definitions'] if s['id']==key)
            for p in schema['properties']:
                value=p.get('default',default_value(p['type']))
                self.preview.addTopLevelItem(QTreeWidgetItem([p['name']+' · '+p['type'],json.dumps(value,ensure_ascii=False)]))
        self.preview.resizeColumnToContents(0)

    def preview_selected(self, item, *_):
        self.orbit.setEnabled(bool(item and item.data(0,Qt.UserRole)))

    def open_preview(self):
        from .asset_browser import open_model_preview
        item = self.preview.currentItem()
        if item and item.data(0,Qt.UserRole):
            try:
                open_model_preview(self.window.project_path.parent,item.data(0,Qt.UserRole))
            except (ValueError,OSError) as error:
                self.window.statusBar().showMessage(str(error),5000)

    def add_current(self, *_):
        self.place(self.selection(), self.window.selected_entity_id() or '')

    def place(self, key, parent):
        kind, aid = key
        try:
            if kind == 'Prefab':
                scene, eid = instantiate_scene_prefab(self.window.scene, aid, parent=parent)
            elif kind == 'Component':
                if not parent:
                    raise ValueError('Select an entity or drop the component onto an entity in Hierarchy.')
                scene, eid = edit_instance(self.window.scene,parent,aid,'add'), parent
            else:
                return
            self.window.push_scene('Place '+kind,scene,eid)
        except (ValueError, KeyError) as error:
            self.window.statusBar().showMessage(str(error),5000)

    def edit_defaults(self):
        kind, key = self.selection()
        if not kind:
            return
        scene = self.window.scene
        target = 'component_definitions' if kind=='Component' else 'prefab_assets'
        entries = deepcopy(scene[target])
        entry = next(e for e in entries if e['id']==key)
        dialog = QDialog(self)
        dialog.setWindowTitle('Edit defaults · '+entry['name'])
        form = QFormLayout(dialog)
        fields = []
        if kind=='Component':
            for p in entry['properties']:
                field=QLineEdit(json.dumps(p.get('default',default_value(p['type'])),ensure_ascii=False))
                form.addRow(p['name']+' · '+p['type'],field)
                fields.append((p,'default',field))
        else:
            resolved = self.library().resolve(key)
            root = next(e for e in resolved['entities'] if e['id']==resolved['root'])
            patch = entry.setdefault('overrides',{}).setdefault(resolved['root'],{})
            for prop in ('position','rotation','scale','visible'):
                field = QLineEdit(json.dumps(root[prop]))
                form.addRow(prop.title(),field)
                fields.append((patch,prop,field))
        error = QLabel()
        form.addRow(error)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        form.addRow(buttons)
        def save():
            try:
                for container,prop,field in fields:
                    container[prop] = json.loads(field.text())
                if kind=='Prefab':
                    after = reconcile_prefab_assets(scene,entries)
                else:
                    after = deepcopy(scene)
                    after[target] = entries
                    validate_scene(after)
                self.window.push_scene('Edit preset defaults',after,self.window.selected_entity_id())
                dialog.accept()
            except (ValueError,TypeError) as problem:
                error.setText(str(problem))
        buttons.accepted.connect(save)
        buttons.rejected.connect(dialog.reject)
        dialog.exec()
        dialog.deleteLater()
