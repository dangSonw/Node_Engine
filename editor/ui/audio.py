"""Import and name scene-owned sound assets with the shared scene undo command."""
from copy import deepcopy
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog,QDialogButtonBox,QFileDialog,QHBoxLayout,QInputDialog,
    QLabel,QListWidget,QListWidgetItem,QPushButton,QVBoxLayout,QComboBox,QDoubleSpinBox,
    QTableWidget,QHeaderView)
from editor.core import audio
from editor.core.physics import SURFACE_PRESETS


class ContactSoundsDialog(QDialog):
    fields = ('first', 'second', 'dry', 'wet', 'min_speed', 'volume')

    def __init__(self, scene, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Contact sounds')
        self.resize(850, 350)
        self.assets = audio.validate_assets(scene.get('audio_assets', []))
        self.rules = audio.contact_sounds(scene)
        self.surfaces = {None: 'Any'}
        for name, preset in SURFACE_PRESETS.items():
            self.surfaces[preset['friction'], preset['restitution']] = name
        for entity in scene['entities']:
            body = entity.get('rigid_body')
            if body:
                self.add_surface((body['friction'], body['restitution']))
        for rule in self.rules:
            for key in ('first', 'second'):
                if rule[key]:
                    self.add_surface(tuple(rule[key]))

        layout = QVBoxLayout(self)
        note = QLabel('The first matching pair in either order controls each impact. '
                      'Min speed measures how fast the surfaces approach along the contact normal in units/s.')
        note.setWordWrap(True)
        layout.addWidget(note)
        self.table = QTableWidget(0, len(self.fields))
        self.table.setHorizontalHeaderLabels(['Surface A', 'Surface B', 'Dry', 'Wet', 'Min speed', 'Volume'])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        layout.addWidget(self.table)
        for rule in self.rules:
            self.add_rule(rule)
        self.error = QLabel()
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.addButton('Add pair', QDialogButtonBox.ActionRole).clicked.connect(lambda: self.add_rule())
        buttons.addButton('Remove pair', QDialogButtonBox.ActionRole).clicked.connect(self.remove_rule)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def add_surface(self, pair):
        self.surfaces.setdefault(pair, f'Manual ({pair[0]}, {pair[1]})')

    def add_rule(self, rule=None):
        row = self.table.rowCount()
        if row >= audio.MAX_CONTACT_SOUNDS:
            self.error.setText(f'At most {audio.MAX_CONTACT_SOUNDS} contact sounds are allowed')
            return
        if rule is None:
            rule = dict(first=None, second=None, dry=next(iter(self.assets), ''), wet='', min_speed=1., volume=1.)
        self.table.insertRow(row)
        for col, key in enumerate(self.fields):
            if key in ('min_speed', 'volume'):
                widget = QDoubleSpinBox()
                widget.setDecimals(6)
                widget.setSingleStep(.1)
                if key == 'min_speed':
                    widget.setRange(.01, 10000)
                else:
                    widget.setRange(0, 1)
                widget.setValue(rule[key])
            else:
                widget = QComboBox()
                if key in ('first', 'second'):
                    for pair, name in self.surfaces.items():
                        widget.addItem(name, list(pair) if pair else None)
                else:
                    if key == 'wet':
                        widget.addItem('Use dry', '')
                    for sid, asset in self.assets.items():
                        widget.addItem(asset['name'], sid)
                for index in range(widget.count()):
                    if widget.itemData(index) == rule[key]:
                        widget.setCurrentIndex(index)
                        break
            self.table.setCellWidget(row, col, widget)
        self.table.setCurrentCell(row, 0)

    def remove_rule(self):
        if self.table.currentRow() >= 0:
            self.table.removeRow(self.table.currentRow())

    def accept(self):
        rules = []
        for row in range(self.table.rowCount()):
            rule = {}
            for col, key in enumerate(self.fields):
                widget = self.table.cellWidget(row, col)
                rule[key] = widget.currentData() if isinstance(widget, QComboBox) else widget.value()
            rules.append(rule)
        try:
            audio.validate_contact_sounds(rules, self.assets)
        except ValueError as error:
            self.error.setText(str(error))
            return
        self.rules = rules
        super().accept()


class SoundLibraryDialog(QDialog):
    def __init__(self,scene,root,parent=None):
        super().__init__(parent); self.setWindowTitle('Sounds'); self.resize(540,420)
        self.result_scene=deepcopy(scene); self.root=root
        layout=QVBoxLayout(self); self.list=QListWidget(); layout.addWidget(self.list)
        row=QHBoxLayout()
        preview = QPushButton('Preview…')
        preview.setEnabled(False)
        preview.clicked.connect(self.preview)
        self.list.currentRowChanged.connect(lambda i: preview.setEnabled(i >= 0))
        row.addWidget(preview)
        for label,fn in [('Import Sound…',self.choose),('Rename…',self.rename),('Remove',self.remove),
                         ('Contact sounds…',self.edit_contacts)]:
            button=QPushButton(label); button.clicked.connect(fn); row.addWidget(button)
        layout.addLayout(row)
        note=QLabel('Select sounds in Play Sound nodes. A voice name identifies each independently controlled playback. Preview validates encoded audio. Removing an asset can leave missing graph references.')
        note.setWordWrap(True); layout.addWidget(note)
        self.error=QLabel(); self.error.setWordWrap(True); layout.addWidget(self.error)
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject); layout.addWidget(buttons)
        self.refresh()

    def refresh(self,selected=None):
        self.list.clear()
        for a in audio.scene_assets(self.result_scene):
            item=QListWidgetItem(a['name']); item.setData(Qt.UserRole,a['id']); item.setToolTip(a['file']); self.list.addItem(item)
            if a['id']==selected: self.list.setCurrentItem(item)
        if self.list.currentRow()<0 and self.list.count(): self.list.setCurrentRow(0)

    def preview(self):
        from .media_preview import preview_media
        item = self.list.currentItem()
        if item:
            preview_media(self, self.root, item.toolTip(), self.result_scene)

    def choose(self):
        path,_=QFileDialog.getOpenFileName(self,'Import Sound',str(self.root),'Sounds (*.wav *.ogg *.mp3 *.flac)')
        if path: self.import_sound(path)

    def import_sound(self,path):
        try: self.result_scene,sid=audio.import_sound(self.result_scene,self.root,path)
        except (ValueError,OSError) as error: self.error.setText(str(error)); return
        self.error.clear(); self.refresh(sid)

    def rename(self):
        if not (item:=self.list.currentItem()): return
        sid=item.data(Qt.UserRole); old=next(a for a in audio.scene_assets(self.result_scene) if a['id']==sid)
        label,ok=QInputDialog.getText(self,'Rename Sound','Name',text=old['name'])
        if not ok: return
        try: self.result_scene=audio.put_asset(self.result_scene,dict(old,name=label.strip()))
        except ValueError as error: self.error.setText(str(error)); return
        self.error.clear(); self.refresh(sid)

    def remove(self):
        if not (item:=self.list.currentItem()): return
        if any(item.data(Qt.UserRole) in (rule['dry'], rule['wet']) for rule in audio.contact_sounds(self.result_scene)):
            self.error.setText('Remove this sound from Contact sounds first.')
            return
        self.result_scene['audio_assets']=[a for a in audio.scene_assets(self.result_scene) if a['id']!=item.data(Qt.UserRole)]
        self.error.clear()
        self.refresh()

    def edit_contacts(self):
        if not audio.scene_assets(self.result_scene):
            self.error.setText('Import a sound first.')
            return
        dialog = ContactSoundsDialog(self.result_scene, self)
        if dialog.exec() != QDialog.Accepted:
            return
        self.error.clear()
        if dialog.rules:
            features = self.result_scene.setdefault('features', {})
            features.setdefault('gameplay', {})['contact_sounds'] = dialog.rules
        else:
            self.result_scene.get('features', {}).get('gameplay', {}).pop('contact_sounds', None)
