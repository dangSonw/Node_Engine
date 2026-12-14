"""Import and edit shared sprite atlases using transactional scene commands."""
from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
from uuid import uuid4
from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout)
from editor.core import sprites
from .pixel_art import PixelArtDialog


class SpriteEffectsDialog(QDialog):
    def __init__(self, binding, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Sprite effects')
        self.binding = deepcopy(binding)
        current = binding.get('effects', {})
        form = QFormLayout(self)
        self.ink = QCheckBox('Ink shading')
        self.ink.setChecked(current.get('ink', False))
        form.addRow(self.ink)
        self.fields = {}
        for key, label, low, high, initial in [
                ('cool', 'Cool mix', 0, 1, 0.), ('glow', 'Warm glow', 0, 8, 0.),
                ('point_gain', 'Point gain', 0, 8, 1.),
                ('displacement', 'UV displacement', -1, 1, [0., 0.]),
                ('frequency', 'Frequency (radians)', -4096, 4096, [0., 0.]),
                ('phase', 'Phase (radians)', -1e9, 1e9, 0.), ('edge', 'Edge weight', -1, 1, 0.)]:
            row = QHBoxLayout()
            values = current.get(key, initial)
            fields = []
            for index, value in enumerate(values if isinstance(values, list) else [values]):
                field = QDoubleSpinBox()
                field.setDecimals(6)
                field.setRange(low, high)
                field.setSingleStep(.001 if key == 'displacement' else .05)
                field.setValue(value)
                axis = (' X', ' Y')[index] if isinstance(values, list) else ''
                field.setAccessibleName(label + axis)
                row.addWidget(field)
                fields.append(field)
            self.fields[key] = fields
            form.addRow(label, row)
        hint = QLabel('Edge weight ranges from −1 (left) to +1 (right). Zero applies the wave everywhere. '
                      'Set Sprite Wave and Set Sprite Lighting can animate these values during play.')
        hint.setWordWrap(True)
        form.addRow(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel | QDialogButtonBox.Reset)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.Reset).clicked.connect(self.reset_effects)
        form.addRow(buttons)

    def reset_effects(self):
        self.binding.pop('effects', None)
        super().accept()

    def accept(self):
        effects = {'ink': self.ink.isChecked()}
        for key, fields in self.fields.items():
            values = [field.value() for field in fields]
            effects[key] = values if len(values) == 2 else values[0]
        sprites.validate_effects(effects)
        self.binding['effects'] = effects
        super().accept()


class SpriteAssetDialog(QDialog):
    def __init__(self, asset, project_root, parent=None, drafts=None):
        super().__init__(parent)
        self.drafts = drafts or {}
        self.setWindowTitle('Sprite Atlas'); self.asset = deepcopy(asset); self.project_root = project_root
        form = QFormLayout(self)
        self.fields = {}
        for key, label in [('name', 'Name'), ('texture', 'Image path'), ('columns', 'Columns'), ('rows', 'Rows'),
                           ('width', 'Width (world units)'), ('height', 'Height (world units)')]:
            field = QLineEdit(str(asset[key])); field.setAccessibleName('Sprite ' + key)
            form.addRow(label, field); self.fields[key] = field
        self.pivot = [QLineEdit(str(v)) for v in asset['pivot']]
        row = QHBoxLayout()
        for label, field in zip(('Pivot X', 'Pivot Y'), self.pivot):
            field.setAccessibleName('Sprite ' + label); row.addWidget(QLabel(label)); row.addWidget(field)
        form.addRow('Pivot (0–1, from bottom left)', row)
        self.filter = QComboBox(); self.filter.addItems(['nearest', 'linear', 'trilinear']); self.filter.setCurrentText(asset['filter'])
        self.filter.setToolTip('Trilinear uses mipmaps for single-frame images viewed at a distance.')
        form.addRow('Filter', self.filter)
        note = QLabel('Frames start at 0, from left to right and top to bottom. The grid must divide the image exactly.')
        note.setWordWrap(True); form.addRow(note)
        self.error = QLabel(); self.error.setWordWrap(True); form.addRow(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject); form.addRow(buttons)

    def accept(self):
        try:
            value = dict(self.asset, **{k: w.text().strip() for k, w in self.fields.items()},
                         pivot=[float(w.text()) for w in self.pivot], filter=self.filter.currentText())
            for key in ('columns', 'rows'): value[key] = int(value[key])
            for key in ('width', 'height'): value[key] = float(value[key])
            sprites.validate_assets([value])
            image = self.drafts.get(value['texture'])
            if image is None:
                sprites.texture_file(self.project_root, value)
            elif image.width() % value['columns'] or image.height() % value['rows']:
                raise ValueError('Sprite grid must divide texture dimensions exactly')
        except (ValueError, OSError) as error:
            self.error.setText(str(error)); return
        self.result_asset = value
        super().accept()


class SpriteLibraryDialog(QDialog):
    def __init__(self, scene, project_root, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Sprites'); self.resize(540, 420)
        self.result_scene = deepcopy(scene); self.project_root = Path(project_root)
        self.drafts = {}
        self.finished.connect(self.drafts.clear)
        layout = QVBoxLayout(self)
        self.list = QListWidget(); layout.addWidget(self.list)
        row = QHBoxLayout()
        for label, callback in [('Import Image…', self.create), ('Draw Pixel Art…', self.draw),
                                ('Edit Pixels…', self.edit_pixels), ('Edit…', self.edit), ('Remove', self.remove)]:
            button = QPushButton(label); button.clicked.connect(callback); row.addWidget(button)
        layout.addLayout(row)
        self.error = QLabel(); self.error.setWordWrap(True); layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject); layout.addWidget(buttons)
        self.refresh()

    def refresh(self, selected=None):
        self.list.clear()
        assets = sprites.scene_assets(self.result_scene)
        used = {asset['texture'] for asset in assets}
        for texture in self.drafts.keys() - used:
            del self.drafts[texture]
        for asset in assets:
            item = QListWidgetItem(f"{asset['name']} · {asset['columns'] * asset['rows']} frames")
            item.setData(Qt.ItemDataRole.UserRole, asset['id']); item.setToolTip(asset['texture']); self.list.addItem(item)
            if asset['id'] == selected: self.list.setCurrentItem(item)
        if self.list.currentRow() < 0 and self.list.count(): self.list.setCurrentRow(0)

    def create(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Import Sprite Image', str(self.project_root), 'Images (*.png *.jpg *.jpeg *.webp)')
        if path: self.import_image(path)

    def import_image(self, path):
        try:
            self.result_scene, sid = sprites.import_texture(self.result_scene, self.project_root, path)
        except (ValueError, OSError) as error:
            self.error.setText(str(error)); return
        self.error.clear(); self.refresh(sid)

    def draw(self):
        self._paint(PixelArtDialog(self))

    def edit_pixels(self):
        item = self.list.currentItem()
        if not item:
            self.error.setText('Select a PNG sprite to edit.')
            return
        sid = item.data(Qt.ItemDataRole.UserRole)
        asset = next(a for a in sprites.scene_assets(self.result_scene) if a['id'] == sid)
        texture = asset['texture']
        try:
            if Path(texture).suffix.lower() != '.png':
                raise ValueError('Edit Pixels requires a PNG sprite.')
            image = self.drafts.get(texture)
            if image is None:
                image = QImage(str(sprites.texture_file(self.project_root, asset)), 'PNG')
                if image.isNull():
                    raise ValueError('Cannot read the sprite PNG.')
        except (ValueError, OSError) as error:
            self.error.setText(str(error))
            return
        self._paint(PixelArtDialog(self, image=image, asset=asset), asset)

    def _paint(self, dialog, asset=None):
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            if asset is None:
                asset = sprites.new_asset('', dialog.name.text().strip())
                asset['texture'] = f"assets/sprites/{asset['id']}.png"
            else:
                # An immutable texture path keeps shared atlases and scene Undo intact.
                asset = dict(asset, texture=f'assets/sprites/{uuid4().hex}.png')
            self.result_scene = sprites.put_asset(self.result_scene, asset)
            self.drafts[asset['texture']] = QImage(dialog.canvas.image)
            self.error.clear()
            self.refresh(asset['id'])
        except ValueError as error:
            self.error.setText(str(error))
        finally:
            dialog.deleteLater()

    def accept(self):
        try:
            if self.drafts:
                self.save_drawings()
        except (ValueError, OSError) as error:
            self.error.setText(str(error))
            return
        super().accept()

    def save_drawings(self):
        root = self.project_root.resolve()
        assets = [asset for asset in sprites.scene_assets(self.result_scene)
                  if asset['texture'] in self.drafts]
        # Multiple atlas definitions can reference the same drawing.
        with ExitStack() as rollback:
            for texture in dict.fromkeys(asset['texture'] for asset in assets):
                target = root / texture
                if not target.resolve().is_relative_to(root / 'assets'):
                    raise ValueError('Sprite destination escapes project assets directory')
                buffer = QBuffer()
                if not buffer.open(QIODevice.WriteOnly) or not self.drafts[texture].save(buffer, 'PNG'):
                    raise OSError('Cannot encode sprite PNG')
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open('xb') as output:
                    rollback.callback(target.unlink, missing_ok=True)
                    output.write(buffer.data())
            for asset in assets:
                sprites.texture_file(root, asset)
            rollback.pop_all()

    def edit(self):
        if not (item := self.list.currentItem()): return
        sid = item.data(Qt.ItemDataRole.UserRole)
        asset = next(a for a in sprites.scene_assets(self.result_scene) if a['id'] == sid)
        dialog = SpriteAssetDialog(asset, self.project_root, self, self.drafts)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted: return
            self.result_scene = sprites.put_asset(self.result_scene, dialog.result_asset)
        except ValueError as error:
            self.error.setText(str(error)); return
        finally:
            dialog.deleteLater()
        self.error.clear(); self.refresh(sid)

    def remove(self):
        if not (item := self.list.currentItem()): return
        try:
            self.result_scene = sprites.remove_asset(self.result_scene, item.data(Qt.ItemDataRole.UserRole))
        except ValueError as error:
            self.error.setText(str(error)); return
        self.error.clear(); self.refresh()
