"""Search the open project's authored content and the editor's node registry."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import os
from pathlib import Path
import stat
from threading import Event
from xml.etree import ElementTree

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QDialog, QFileDialog,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSplitter,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from editor.core import creator_package, materials, sprites
from editor.core.animation_clips import clip_names
from editor.core.asset_report import scene_references
from editor.core.assets import model_document, model_resource_paths
from editor.core.projects import project_child
from editor.core.scene import asset_path


@dataclass
class Entry:
    kind: str
    name: str
    value: str
    source: str
    details: str = ''
    users: set = field(default_factory=set)
    path: str = ''
    definitions: tuple = ()

    def description(self):
        lines = dict.fromkeys([self.name, self.source, self.value, self.details])
        return '\n'.join(filter(None, lines)) + '\n\nStatic references\n' + (
            '\n'.join(sorted(self.users)) or 'None found')


def _file_kind(path):
    media = creator_package.media_kind(path)
    if media:
        return media
    if path.name.lower().endswith('.prefab.json'):
        return 'Prefab'
    if path.suffix.lower() in ('.rml', '.html', '.css'):
        return 'Layout'
    return 'File'


def _asset_sizes(root, cancelled):
    """Use directory metadata for this scan only. Resolve links separately."""
    pending = [project_child(root, 'assets')]
    while pending and not cancelled.is_set():
        directory = pending.pop()
        prefix = directory.relative_to(root)
        try:
            with os.scandir(directory) as children:
                for child in children:
                    if cancelled.is_set():
                        return
                    try:
                        info = child.stat(follow_symlinks=False)
                        reparse = os.name == 'nt' and info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                        if child.is_symlink() or (reparse and Path(child.path).resolve() != Path(child.path)):
                            if child.is_file():
                                yield (prefix / child.name).as_posix(), None
                        elif stat.S_ISDIR(info.st_mode):
                            pending.append(Path(child.path))
                        elif stat.S_ISREG(info.st_mode):
                            yield (prefix / child.name).as_posix(), info.st_size
                    except OSError:
                        continue
        except OSError:
            # A directory can disappear after opening, during iteration.
            continue


def _file_entries(root, files, clip_users, cancelled):
    sizes = dict(_asset_sizes(root, cancelled))
    for relative in sizes:
        files[relative]
    # Model dependencies may already have an entry. Keep their reference sets live.
    pending = list(files)
    for relative in pending:
        if cancelled.is_set():
            return
        path = Path(relative)
        item = Entry(_file_kind(path), path.name, relative, relative, users=files[relative], path=relative)
        try:
            asset_path(relative)
            size = sizes.get(relative)
            if size is None or item.kind == 'Model':
                target = project_child(root, relative)
                size = target.stat().st_size if target.is_file() else None
            if size is None:
                item.details = 'File missing'
            else:
                item.details = f'{size:,} bytes'
                if item.kind == 'Model':
                    doc = model_document(target)
                    clips = list(clip_names(doc))
                    item.details += f'\n{len(clips)} animation clips'
                    for name in clips:
                        yield Entry('Animation', name, name, relative, 'glTF clip',
                                    clip_users[relative, name], relative)
                    for resource in model_resource_paths(target, doc):
                        dependency = resource.relative_to(root).as_posix()
                        if dependency not in files:
                            pending.append(dependency)
                        files[dependency].add(relative)
        except (OSError, ValueError, TypeError, RecursionError) as error:
            item.details += f'\nMetadata unavailable — {error}'
        yield item


def _graph_references(graph, scope, entities, users, files, clip_users):
    # Connected inputs keep their old literal in the editor document.
    connected = {tuple(link['to']) for link in graph.get('links', [])}
    for node in graph.get('nodes', []):
        owner = f"{scope} / {node['id']}"
        users['Node', node['type']].add(owner)
        values = {key: value for key, value in node.get('values', {}).items()
                  if isinstance(value, str) and value and (node['id'], key) not in connected}
        if node['type'] == 8010 and 'Mesh' in values:
            files[values['Mesh']].add(owner)
        if node['type'] in (13002, 13011, 13015) and 'Clip' in values:
            mesh = entities.get(values.get('Entity'), {}).get('mesh')
            if mesh:
                clip_users[mesh, values['Clip']].add(owner)
        if node['type'] == 13017 and 'State' in values:
            users['State', values['State']].add(owner)
        for port in ('Prefab', 'Template', 'Sound', 'Sprite', 'Material'):
            if port in values and node['type'] < 100_000:
                users[port, values[port]].add(owner)


def _scene_entries(sid, document, portable, files, clip_users, users):
    scene, graph = document['scene'], document['graph']
    entities = {entity['id']: entity for entity in scene.get('entities', [])}
    for path, owner in scene_references(scene):
        if path:
            files[path].add(f'{sid} / {owner}')
    _graph_references(graph, sid, entities, users, files, clip_users)
    for function in graph.get('functions', []):
        _graph_references(function['graph'], f"{sid} / {function['name']}", entities, users, files, clip_users)
        signature = []
        for side in ('inputs', 'outputs'):
            ports = ', '.join(f"{p['name']} ({p['type']})" for p in function[side])
            if ports:
                signature.append(f'{side.title()}  {ports}')
        yield Entry('Function', function['name'], str(function['id']), sid,
                    '\n'.join(signature), users['Node', function['id']])

    for layout in scene.get('ui_assets', []):
        if layout['id'] == portable.get('layout'):
            users['Template', layout['id']].add('Portable app')
        try:
            tree = ElementTree.fromstring(layout['rml'])
            ids = [element.get('id') for element in tree.iter() if element.get('id')]
            details = 'Element IDs\n' + '\n'.join(ids) if ids else ''
            for element in tree.iter():
                if element.tag in ('audio', 'video', 'source') and element.get('src', '').startswith('assets/'):
                    files[element.get('src')].add(f"{sid} / {layout['name']}")
        except ElementTree.ParseError as error:
            details = f'RML — {error}'
        yield Entry('Layout', layout['name'], layout['id'], sid, details, users['Template', layout['id']])

    for instance in scene.get('prefab_instances', []):
        users['Prefab', instance['prefab']].add(f"{sid} / {instance['root']}")
    for prefab in scene.get('prefab_assets', []):
        if prefab.get('base'):
            users['Prefab', prefab['base']].add(f"{sid} / {prefab['name']} (variant)")
        for nested in prefab.get('nested', []):
            users['Prefab', nested['prefab']].add(f"{sid} / {prefab['name']} (nested)")
        yield Entry('Prefab', prefab['name'], prefab['id'], sid,
                    f"Base  {prefab['base']}" if prefab.get('base') else '', users['Prefab', prefab['id']])

    for sound in scene.get('audio_assets', []):
        yield Entry('Audio', sound['name'], sound['id'], sid, sound['file'],
                    users['Sound', sound['id']], sound['file'], (sound,))
    for entity in entities.values():
        for key, kind in (('sprite', 'Sprite'), ('material', 'Material'), ('sprite_state', 'Sprite state')):
            if entity.get(key):
                users[kind, entity[key]['asset']].add(f"{sid} / {entity['id']}")
    for material in materials.scene_assets(scene):
        yield Entry('Material', material['name'], material['id'], sid, users=users['Material', material['id']])
    atlas = {item['id']: item for item in sprites.scene_assets(scene)}
    for sprite in atlas.values():
        yield Entry('Sprite', sprite['name'], sprite['id'], sid, sprite['texture'],
                    users['Sprite', sprite['id']], sprite['texture'], (sprite,))
    for machine in scene.get('sprite_state_assets', []):
        users['Sprite', machine['sprite']].add(f"{sid} / {machine['name']}")
        details = f"Sprite states · {machine['fps']} fps\n" + '\n'.join(machine['states'])
        sprite = atlas[machine['sprite']]
        yield Entry('Animation', machine['name'], machine['id'], sid, details,
                    users['Sprite state', machine['id']], sprite['texture'], (sprite, machine))
    animation = scene.get('features', {}).get('3d', {}).get('animation') or {}
    for name, state in (animation.get('states') or {}).items():
        clip = state if isinstance(state, str) else state['clip']
        yield Entry('Animation', name, name, sid, f'State · clip {clip}', users['State', name])


def library_entries(root, manifest, documents, active, specs, categories, cancelled):
    files = defaultdict(set)
    clip_users = defaultdict(set)
    references = {}
    entries = []
    portable = manifest.get('portable_app') or {}
    for relative in manifest.get('assets', []):
        if isinstance(relative, str) and relative:
            files[relative].add('Project manifest')
    for name, path in portable.get('functions', {}).items():
        entries.append(Entry('Function', name, name, 'Portable app', path, {'Portable app'}, path))
        files[path].add(f'Portable function / {name}')
    for key in ('styles', 'scripts'):
        for path in portable.get(key, []):
            files[path].add('Portable app')
    for sid, doc in documents.items():
        if cancelled.is_set():
            return []
        references[sid] = defaultdict(set)
        entries.extend(_scene_entries(sid, doc, portable, files, clip_users, references[sid]))
    for spec in specs:
        if spec.function_id:
            continue
        # Custom event/component/type IDs can have different meanings in each scene.
        scoped = spec.event_id or spec.component_id or spec.user_type
        users = set()
        for sid, refs in references.items():
            if not scoped or active == sid:
                users.update(refs.get(('Node', spec.id), ()))
        category = categories.get(spec.category, str(spec.category))
        source = f'{active} / {category}' if scoped else category
        details = [f'{spec.workflow} · {spec.kind}']
        for label, ports in (('Inputs', spec.inputs), ('Outputs', spec.outputs)):
            if ports:
                details.append(label + '\n' + '\n'.join(f'{p.name} ({p.type})' for p in ports))
        entries.append(Entry('Node', spec.name, str(spec.id), source, '\n\n'.join(details), users))
    entries.extend(_file_entries(root, files, clip_users, cancelled))
    return sorted(entries, key=lambda e: (e.kind == 'Node', e.kind, e.name.casefold(), e.source))


class CreatorLibraryDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.setWindowTitle('Creator Library')
        self.resize(980, 560)
        layout = QVBoxLayout(self)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText('Search names, IDs, ports, paths or references…')
        self.search.setClearButtonEnabled(True)
        self.kind = QComboBox()
        self.kind.setAccessibleName('Content type')
        filters.addWidget(self.search, 1)
        filters.addWidget(self.kind)
        layout.addLayout(filters)
        self.table = QTreeWidget()
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setHeaderLabels(['Name', 'Type', 'Scene / category / path'])
        self.table.setRootIsDecorated(False)
        self.table.setUniformRowHeights(True)
        self.table.setColumnWidth(0, 230)
        self.table.setColumnWidth(1, 100)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setAccessibleName('Details and static references')
        panes = QSplitter()
        panes.addWidget(self.table)
        panes.addWidget(self.details)
        panes.setSizes([610, 350])
        layout.addWidget(panes, 1)
        actions = QHBoxLayout()
        self.status = QLabel('Reading project library…')
        self.copy = QPushButton('Copy ID')
        self.preview = QPushButton('Preview…')
        self.preview.setAutoDefault(False)
        self.preview.clicked.connect(self.preview_media)
        actions.addWidget(self.preview)
        self.reveal = QPushButton('Show in Assets')
        self.export_button = QPushButton('Export package…')
        self.export_button.setToolTip('Select media, recipes, sprites or clips. Include all files referenced by a recipe.')
        self.recipe_button = QPushButton('Preview recipe…')
        self.recipe_button.setVisible(False)
        self.recipe_button.clicked.connect(self.preview_recipe)
        self.import_button = QPushButton('Import package…')
        self.import_button.setToolTip('Preview files and asset IDs before adding them to the current scene.')
        close = QPushButton('Close')
        actions.addWidget(self.status, 1)
        for button in (self.recipe_button, self.import_button, self.export_button, self.reveal, self.copy, close):
            button.setAutoDefault(False)
            actions.addWidget(button)
        layout.addLayout(actions)
        self.rows = []
        self._visible_rows = bytearray()
        self.search.textChanged.connect(self.filter_rows)
        self.kind.currentIndexChanged.connect(self.filter_rows)
        self.table.currentItemChanged.connect(self.inspect)
        self.table.itemSelectionChanged.connect(self.update_export)
        self.export_button.clicked.connect(self.export_selected)
        self.import_button.clicked.connect(self.choose_package)
        self.copy.clicked.connect(self.copy_value)
        self.reveal.clicked.connect(self.show_asset)
        close.clicked.connect(self.reject)
        self.root = window.project_path.parent
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.receive)
        self.finished.connect(self.timer.stop)
        self.cancelled = Event()
        self.finished.connect(self.cancelled.set)
        self.writing = False
        self.read_library()
        self.search.setFocus()

    def read_library(self):
        window = self.parent()
        self.asset_rows = {window.assets.item(i).data(Qt.UserRole): i for i in range(window.assets.count())}
        self.table.clear()
        self.rows.clear()
        self._visible_rows.clear()
        self.kind.clear()
        self.kind.addItem('All types')
        self.inspect()
        self.import_button.setEnabled(False)
        self.update_export()
        documents = dict(window.project_documents)
        documents[window.scene_id] = dict(graph=window.adapter.document(), scene=window.scene)
        self.run_job(self.populate, library_entries, self.root, window.project, documents,
                     window.scene_id, tuple(window.adapter.available_specs()),
                     window.adapter.registry.categories, self.cancelled)

    def run_job(self, callback, function, *args):
        self.callback = callback
        self.writing = function in (creator_package.write_package, creator_package.import_package)
        if function != library_entries:
            self.setEnabled(False)
        worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='creator-library')
        self.future = worker.submit(function, *args)
        worker.shutdown(wait=False)
        self.timer.start(40)

    def reject(self):
        if not self.writing:
            super().reject()

    def receive(self):
        if not self.future.done():
            return
        self.timer.stop()
        self.setEnabled(True)
        self.writing = False
        self.import_button.setEnabled(not self.parent().builder.busy)
        try:
            self.callback(self.future.result())
        except Exception as error:
            self.status.setText('Library operation failed')
            self.details.setPlainText(str(error))

    def populate(self, entries):
        self.kind.addItems(sorted({entry.kind for entry in entries}))
        for entry in entries:
            row = QTreeWidgetItem([entry.name, entry.kind, entry.source])
            row.setData(0, Qt.UserRole, entry)
            self.rows.append((row, entry.kind, (entry.kind + ' ' + entry.description()).casefold()))
        self.table.addTopLevelItems([row for row, _, _ in self.rows])
        self._visible_rows = bytearray([1]) * len(self.rows)
        self.filter_rows()

    def filter_rows(self):
        if self.timer.isActive():
            return
        words = self.search.text().casefold().split()
        kind = self.kind.currentText() if self.kind.currentIndex() else ''
        first = None
        count = 0
        # Skip the Qt call for rows whose visibility did not change.
        for index, (row, category, content) in enumerate(self.rows):
            match = not kind or kind == category
            if match:
                for word in words:
                    if word not in content:
                        match = False
                        break
            if match != self._visible_rows[index]:
                row.setHidden(not match)
                self._visible_rows[index] = match
            if match:
                first = first or row
                count += 1
        current = self.table.currentItem()
        if current is None or current.isHidden():
            self.table.setCurrentItem(first)
        self.status.setText(f'{count:,} of {len(self.rows):,} items')
        self.update_export()
        if not count:
            self.details.setPlainText('No matching items.')

    def current(self):
        row = self.table.currentItem()
        return row.data(0, Qt.UserRole) if row and not row.isHidden() else None

    def selected_entries(self):
        return [row.data(0, Qt.UserRole) for row in self.table.selectedItems() if not row.isHidden()]

    def update_export(self):
        selected = self.selected_entries()
        self.export_button.setEnabled(bool(selected) and all(
            entry.path.startswith('assets/') and creator_package.media_kind(Path(entry.path))
            for entry in selected))

    def export_selected(self):
        items = self.selected_entries()
        filename, _ = QFileDialog.getSaveFileName(
            self, 'Export selected content', str(self.root.parent / (self.root.name + '.nepack')),
            'NodeEngine media package (*.nepack)')
        if filename:
            self.status.setText('Packing selected media…')
            paths = {item.path for item in items}
            definitions = [asset for item in items for asset in item.definitions]
            self.run_job(self.exported, creator_package.write_package, filename, self.root, paths, definitions)

    def exported(self, count):
        self.status.setText(f'Exported {count:,} files')

    def choose_package(self):
        source, _ = QFileDialog.getOpenFileName(
            self, 'Preview media package', str(self.root.parent), 'NodeEngine media package (*.nepack)')
        if source:
            self.status.setText('Comparing files and IDs…')
            self.source = source
            self.run_job(self.confirm_package, creator_package.preview_package,
                         source, self.root, self.parent().scene)

    def confirm_package(self, plan):
        sections = [('Conflicts', plan.conflicts), ('New files', plan.additions),
                    ('Reused files', plan.reused), ('Register in scene', plan.registrations)]
        details = '\n\n'.join(label + '\n' + '\n'.join(items) for label, items in sections if items)
        self.details.setPlainText(details)
        if plan.conflicts:
            self.status.setText(f'Import stopped · {len(plan.conflicts)} conflicts')
            return
        if not plan.additions and not plan.registrations:
            self.status.setText('All items already present')
            return
        summary = (f'Add {len(plan.additions)} files ({plan.size:,} bytes), reuse {len(plan.reused)} '
                   f'and register {len(plan.registrations)} assets in {self.parent().scene_id}?')
        dialog = QMessageBox(QMessageBox.Question, 'Import media package', summary,
                             QMessageBox.Ok | QMessageBox.Cancel, self)
        dialog.setDetailedText(details)
        dialog.setDefaultButton(QMessageBox.Cancel)
        if dialog.exec() == QMessageBox.Ok:
            self.status.setText('Verifying and adding media…')
            self.run_job(self.imported, creator_package.import_package,
                         self.source, self.root, self.parent().scene, plan)
        else:
            self.status.setText('Import cancelled')

    def imported(self, scene):
        window = self.parent()
        window.push_scene('Import media package', scene, window.selected_entity_id())
        window.refresh_assets()
        window.console.appendPlainText(f'Imported {Path(self.source).name}. Save the scene to keep asset registrations.')
        self.search.clear()
        self.status.setText('Refreshing project library…')
        self.read_library()

    def preview_recipe(self):
        from editor.plugins import creator_recipe
        entry = self.current()
        if not entry or entry.kind != 'NodeSCP Recipe':
            return
        try:
            text = creator_recipe.read_recipe(self.root, entry.path)
            ids = {}
            for key in sorted(set(creator_recipe.SLOTS.findall(text))):
                value, ok = QInputDialog.getText(self, 'Recipe identifier', key, text=key)
                if not ok:
                    return
                ids[key] = value
            preview = creator_recipe.run(self.parent(), entry.path, ids)
            summary = '\n'.join(f"{key}  +{len(change['added'])}" for key, change in preview['changes'].items())
            dialog = QMessageBox(QMessageBox.Question, 'Apply recipe', summary,
                                 QMessageBox.Apply | QMessageBox.Cancel, self)
            dialog.setDefaultButton(QMessageBox.Cancel)
            dialog.setDetailedText(preview['code'])
            if dialog.exec() == QMessageBox.Apply:
                creator_recipe.run(self.parent(), entry.path, ids, approved=preview['fingerprint'], apply=True)
                self.read_library()
        except (ValueError, OSError, RuntimeError, TypeError, KeyError) as error:
            self.details.setPlainText(str(error))
            self.status.setText('Recipe stopped')

    def inspect(self):
        entry = self.current()
        self.recipe_button.setVisible(bool(entry and entry.kind == 'NodeSCP Recipe'))
        self.preview.setVisible(bool(entry and entry.kind in ('Audio', 'Video') and entry.path))
        self.copy.setEnabled(entry is not None)
        self.reveal.setEnabled(bool(entry and entry.path in self.asset_rows))
        if entry:
            self.details.setPlainText(entry.description())
            label = 'Copy ID'
            if entry.path == entry.value:
                label = 'Copy path'
            elif (entry.kind == 'Animation' and entry.name == entry.value) or entry.source == 'Portable app':
                label = 'Copy name'
            self.copy.setText(label)

    def preview_media(self):
        from .media_preview import preview_media
        entry = self.current()
        if entry and entry.kind in ('Audio', 'Video'):
            preview_media(self, self.root, entry.path, self.parent().scene)

    def copy_value(self):
        entry = self.current()
        if entry:
            QApplication.clipboard().setText(entry.value)
            self.status.setText('Copied to clipboard')

    def show_asset(self):
        entry = self.current()
        if entry and entry.path in self.asset_rows:
            window = self.parent()
            window.docks['OutputDock'].show()
            window.output_tabs.setCurrentWidget(window.asset_page)
            window.asset_filter.clear()
            window.assets.setCurrentRow(self.asset_rows[entry.path])
            self.accept()
