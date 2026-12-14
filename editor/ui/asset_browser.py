"""Asset inspection, scene drop targets and offline previews."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from html import escape
from pathlib import Path
from PySide6.QtCore import Qt, QMimeData, Signal, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QImageReader, QPixmap
from PySide6.QtWidgets import (QComboBox,QDialog,QFileDialog,QHBoxLayout,QLabel,QLineEdit,
    QListWidget,QMenu,QMessageBox,QPushButton,QSpinBox,QSplitter,QTreeWidget,QTreeWidgetItem,QVBoxLayout,QWidget)
from editor.core.asset_report import asset_report
from editor.core.assets import model_digests, reimport_model
from editor.core.document import write_text_if_changed
from editor.core.portable_layout import layout_html
from editor.core.projects import project_child
from editor.core.vector_art import SOURCE_SUFFIX
from .scene_palette import PRESET_MIME, PresetList

MODEL_MIME='application/x-nodeengine-project-model'


def vector_source(root, path):
    if path.endswith(SOURCE_SUFFIX):
        return path
    if path.endswith('.png'):
        source = path[:-4] + SOURCE_SUFFIX
        if (root / source).is_file():
            return source
    return None


def edit_vector(window, parent, source=None):
    from .vector_art import VectorArtDialog
    try:
        dialog = VectorArtDialog(window, source, parent)
    except (OSError, ValueError) as error:
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.warning(parent, 'Open Vector Art', str(error))
        return
    try:
        if dialog.exec() == QDialog.Accepted:
            window.push_scene('Save vector sprite', dialog.result_scene, window.selected_entity_id())
            window.refresh_assets()
            return dialog.saved_source
    finally:
        dialog.deleteLater()


class AssetList(QListWidget):
    def contextMenuEvent(self, event):
        window = self.window()
        if not getattr(window, 'project_path', None):
            return
        item = self.itemAt(event.pos())
        source = vector_source(window.project_path.parent, item.data(Qt.UserRole)) if item else None
        menu = QMenu(self)
        create = menu.addAction('Draw Vector Art…')
        if source:
            menu.addAction('Edit Vector Art…')
        action = menu.exec(event.globalPos())
        if action:
            edit_vector(window, self, None if action == create else source)
        menu.deleteLater()

    def mimeTypes(self): return [MODEL_MIME]

    def mimeData(self,items):
        data=QMimeData()
        if items:
            path=items[0].data(Qt.UserRole)
            if Path(path).suffix.lower() in ('.gltf','.glb'): data.setData(MODEL_MIME,path.encode())
        return data


class SceneHierarchy(QTreeWidget):
    modelDropped=Signal(str,str)
    presetDropped=Signal(object,str)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setDragDropMode(QTreeWidget.DragDropMode.DropOnly)

    def dragEnterEvent(self,event):
        if isinstance(event.source(),AssetList) and event.mimeData().hasFormat(MODEL_MIME): event.acceptProposedAction()
        elif isinstance(event.source(),PresetList) and event.mimeData().hasFormat(PRESET_MIME): event.acceptProposedAction()

    def dragMoveEvent(self,event):
        self.dragEnterEvent(event)

    def dropEvent(self,event):
        item=self.itemAt(event.position().toPoint())
        parent=(item.data(0,Qt.UserRole) or '') if item else ''
        if isinstance(event.source(),PresetList) and event.mimeData().hasFormat(PRESET_MIME):
            import json
            self.presetDropped.emit(json.loads(bytes(event.mimeData().data(PRESET_MIME))),parent)
        elif isinstance(event.source(),AssetList) and event.mimeData().hasFormat(MODEL_MIME):
            self.modelDropped.emit(bytes(event.mimeData().data(MODEL_MIME)).decode(),parent)
        else:
            return
        event.setDropAction(Qt.CopyAction)
        event.accept()


ASSET_BUDGETS = [('Triangles / mesh','mesh',1,100000000,250000), ('Texture edge (px)','texture',1,65536,4096)]


def inspect_project_assets(root, manifest, documents):
    records = asset_report(root, manifest, documents)
    return records, model_digests(root, records)


class AssetInspector(QDialog):
    def __init__(self,root,manifest,documents,selected,settings,parent):
        super().__init__(parent)
        self.root=root; self.records={}; self.selected=selected
        self.manifest, self.documents, self.settings = manifest, documents, settings
        self.reimporting = False
        self.relinking = False
        self.move_target = None
        self.setWindowTitle('Asset Inspector'); self.resize(940,550)
        layout=QVBoxLayout(self); row=QHBoxLayout(); layout.addLayout(row)
        self.search=QLineEdit(); self.search.setPlaceholderText('Filter by path or consumer…')
        self.mode=QComboBox(); self.mode.addItems(['All assets','Import problems','Over budget','Models','Images'])
        row.addWidget(self.search,1); row.addWidget(self.mode)
        draw = QPushButton('Draw Vector Art…')
        draw.clicked.connect(lambda: self.vector_editor())
        row.addWidget(draw)
        self.table=QTreeWidget(); self.table.setHeaderLabels(['Asset','KiB','Triangles','Image size'])
        self.details=QLabel('Reading project assets…'); self.details.setWordWrap(True)
        self.details.setTextFormat(Qt.PlainText); self.details.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.image=QLabel(); self.image.setAlignment(Qt.AlignCenter)
        self.preview=QPushButton('Orbit model in Inspector'); self.preview.clicked.connect(self.open_model)
        self.preview.hide()
        self.reimport = QPushButton('Reimport Model…')
        self.reimport.setToolTip('Replace this model and its private dependencies for all instances on disk.')
        self.reimport.clicked.connect(self.choose_replacement)
        self.reimport.hide()
        self.relink = QPushButton('Relink Missing Model…')
        self.relink.setToolTip('Copy the moved model and missing dependencies back to their original project paths.')
        self.relink.clicked.connect(lambda: self.choose_replacement(relink=True))
        self.relink.hide()
        self.move_model = QPushButton('Move Model…')
        self.move_model.setToolTip('Move or rename this file and update saved references across the project.')
        self.move_model.clicked.connect(self.choose_move)
        self.move_model.hide()
        self.reverse_move = QPushButton('Reverse Last Move…')
        self.reverse_move.clicked.connect(self.reverse_last_move)
        self.reverse_move.hide()
        self.instances=QComboBox()
        self.instances.setAccessibleName('Instances in current scene')
        self.instances.activated.connect(self.goto_instance)
        self.viewer=None
        side=QWidget(); info=QVBoxLayout(side); info.addWidget(self.image); info.addWidget(self.details); info.addStretch(); info.addWidget(self.preview)
        info.addWidget(self.instances)
        info.addWidget(self.relink)
        info.addWidget(self.reimport)
        info.addWidget(self.move_model)
        info.addWidget(self.reverse_move)
        self.edit_drawing = QPushButton('Edit Vector Art…')
        self.edit_drawing.clicked.connect(lambda: self.vector_editor(vector_source(self.root, self.selected)))
        self.edit_drawing.hide()
        info.addWidget(self.edit_drawing)
        self.side_layout=info
        panes=QSplitter(); panes.addWidget(self.table); panes.addWidget(side); panes.setSizes([610,300]); layout.addWidget(panes,1)
        budgets=QHBoxLayout(); layout.addLayout(budgets)
        for label,key,minimum,maximum,default in ASSET_BUDGETS:
            field=QSpinBox(); field.setRange(minimum,maximum)
            field.setValue(settings.value('budget/'+key,default,type=int)); field.setKeyboardTracking(False)
            field.setAccessibleName(label); budgets.addWidget(QLabel(label)); budgets.addWidget(field)
            setattr(self,key+'_budget',field)
            field.valueChanged.connect(lambda n,k=key:settings.setValue('budget/'+k,n))
            field.valueChanged.connect(self.populate)
        budgets.addStretch()
        self.table.currentItemChanged.connect(self.inspect)
        self.search.textChanged.connect(self.populate); self.mode.currentIndexChanged.connect(self.populate)
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.receive)
        self.scan()

    def scan(self):
        self.start_job(inspect_project_assets, self.root, self.manifest, self.documents)

    def vector_editor(self, source=None):
        window = self.parent()
        saved = edit_vector(window, self, source)
        if saved:
            self.documents[window.scene_id] = dict(self.documents[window.scene_id], scene=window.scene)
            self.search.clear()
            self.mode.setCurrentIndex(0)
            self.selected = saved.removesuffix(SOURCE_SUFFIX) + '.png'
            self.scan()

    def start_job(self, function, *args, **kwargs):
        worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='asset-inventory')
        self.future = worker.submit(function, *args, **kwargs)
        worker.shutdown(wait=False)
        self.timer.start(50)

    def receive(self):
        if not self.future.done():
            return
        self.timer.stop()
        updating = self.reimporting
        relinking = self.relinking
        destination = self.move_target
        self.move_target = None
        self.reimporting = False
        self.relinking = False
        self.setEnabled(True)
        try:
            result = self.future.result()
        except Exception as error:
            action = 'Move' if destination else 'Relink' if relinking else 'Reimport' if updating else 'Asset inspection'
            self.details.setText(f'{action} failed: {error}')
            return
        if destination:
            self.finish_move(destination, *result)
            return
        if not updating:
            self.records, digests = result
            for path, digest in digests.items():
                self.settings.setValue(self.digest_key(path), digest)
            self.populate()
            return
        self.settings.setValue(self.source_key(), self.incoming)
        if not result:
            self.inspect(self.table.currentItem())
            self.details.setText('Already up to date.\n\n' + self.details.text())
            return
        selected = self.selected
        self.table.clear()
        self.selected = selected
        self.records = {}
        if relinking:
            self.mode.setCurrentIndex(0)
            self.search.clear()
        self.details.setText('Refreshing model references…')
        self.scan()
        window = self.parent()
        window.refresh_assets()
        action = 'Relinked' if relinking else 'Reimported'
        window.console.appendPlainText(f'{action} {self.selected} ({result} files updated).')
        if window.editing_scene:
            if window.runtime.ready:
                try:
                    window.reload_preview(window.edit_scene_ir(), False)
                except (ValueError, RuntimeError) as error:
                    window.console.appendPlainText(f'Model updated. Preview refresh failed: {error}')
            else:
                window.sync_scene_on_connect = True

    def source_key(self):
        key = sha256(str(self.root / self.selected).encode()).hexdigest()
        return 'model-sources/' + key

    def digest_key(self, path):
        return 'model-digests/' + sha256(str(self.root / path).encode()).hexdigest()

    def previous_move(self):
        window = self.parent()
        move = getattr(window, 'last_model_move', None)
        if move and move.project == window.project_path and move.destination == self.selected:
            return move

    def reverse_last_move(self):
        move = self.previous_move()
        if move:
            self.choose_move(reverse=move)

    def choose_move(self, *, reverse=None):
        from editor.core.model_move import move_model_with_history
        if self.timer.isActive() or not self.table.currentItem():
            return
        window = self.parent()
        if window.builder.busy or (window.runtime.active and not window.editing_scene):
            self.details.setText('Stop Play and finish builds before moving a model.')
            return
        if window.signature() != window.saved_signature:
            self.details.setText('Save the project before moving a model.')
            return
        if reverse:
            destination = reverse.original
            resume = False
            title = 'Reverse last model move?'
        else:
            extension = Path(self.selected).suffix.lower()
            path, _ = QFileDialog.getSaveFileName(
                self, 'Move model within assets', str(self.root / self.selected), f'Model (*{extension})',
                options=QFileDialog.Option.DontConfirmOverwrite)
            if not path:
                return
            try:
                destination = Path(path).relative_to(self.root / 'assets')
            except ValueError:
                self.details.setText('Choose a destination inside this project’s assets folder.')
                return
            destination = 'assets/' + destination.as_posix()
            if Path(self.selected) == Path(destination):
                return
            resume = Path(path).exists()
            title = 'Resume an interrupted move?' if resume else 'Move model?'
        detail = ('The destination already exists. Resume only for an interrupted move with identical files.\n\n'
                  if resume else '')
        detail += (f'{self.selected}\n→ {destination}\n\n'
                   'This updates saved scene, graph and prefab references, then reopens the project '
                   'and clears Undo history. Old checkpoints may become incompatible. '
                   'Check paths built dynamically in code or graphs.')
        if QMessageBox.question(self, title, detail, QMessageBox.Yes | QMessageBox.Cancel,
                                QMessageBox.Cancel) != QMessageBox.Yes:
            return
        if (window.signature() != window.saved_signature or window.builder.busy
                or (window.runtime.active and not window.editing_scene)
                or (reverse and self.previous_move() is not reverse)):
            self.details.setText('The project changed. Save and refresh the asset list before moving.')
            return
        self.move_target = destination
        self.details.setText('Moving model and updating project references…')
        self.setEnabled(False)
        self.start_job(move_model_with_history, window.project_path, self.selected, destination,
                       expected=window.project_disk_bytes, digest=self.settings.value(self.digest_key(self.selected)),
                       resume=resume, reverse=reverse)

    def finish_move(self, destination, retained, history):
        window = self.parent()
        window.last_model_move = history
        original = self.selected
        incoming = self.settings.value(self.source_key())
        self.selected = destination
        if incoming:
            self.settings.setValue(self.source_key(), incoming)
        self.settings.setValue(self.digest_key(destination), self.settings.value(self.digest_key(original)))
        window.console.appendPlainText(f'Moved {original} to {destination}.')
        if history:
            window.console.appendPlainText('Select the moved model in Asset Inspector to reverse this move.')
        if retained:
            window.console.appendPlainText('Original files changed or in use. Kept ' + ', '.join(retained))
        self.accept()
        if window.runtime.active:
            window.pending_project_scene = window.scene_id
            window.switch_project(window.project_path)
        else:
            window.open_project(window.project_path, window.scene_id)

    def choose_replacement(self, *, relink=False):
        if self.timer.isActive() or not self.table.currentItem():
            return
        window = self.parent()
        if window.builder.busy or (window.runtime.active and not window.editing_scene):
            self.details.setText('Stop Play and wait for builds to finish before replacing a model.')
            return
        extension = Path(self.selected).suffix.lower()
        title = f'Relink {self.selected} from' if relink else f'Reimport {self.selected} for all instances'
        path, _ = QFileDialog.getOpenFileName(
            self, title,
            self.settings.value(self.source_key(), str(self.root)), f'Matching model (*{extension})')
        if not path:
            return
        self.incoming = path
        self.details.setText('Validating replacement and dependencies…')
        self.reimporting = True
        self.relinking = relink
        self.setEnabled(False)
        self.start_job(reimport_model, path, self.root, self.selected, self.records,
                       relink=relink, expected_digest=self.settings.value(self.digest_key(self.selected)))

    def reject(self):
        if not self.reimporting and not self.move_target:
            super().reject()

    def over_budget(self,record):
        return record.triangles>self.mesh_budget.value() or max(record.dimensions,default=0)>self.texture_budget.value()

    def populate(self,*_):
        query=self.search.text().casefold(); mode=self.mode.currentIndex()
        selected = self.selected
        self.table.clear()
        for path,record in sorted(self.records.items()):
            if query not in (path+' '+' '.join(sorted(record.users))).casefold(): continue
            if mode==1 and not record.problems or mode==2 and not self.over_budget(record): continue
            if mode==3 and Path(path).suffix.lower() not in ('.gltf','.glb'): continue
            if mode==4 and not record.dimensions: continue
            row=QTreeWidgetItem(self.table,[path,f'{record.size/1024:,.1f}',f'{record.triangles:,}' if record.triangles else '',
                                            ' × '.join(map(str,record.dimensions))])
            if path==selected: self.table.setCurrentItem(row)
        if not self.table.currentItem(): self.table.setCurrentItem(self.table.topLevelItem(0))
        self.table.resizeColumnToContents(0)
        if not self.table.currentItem(): self.details.setText('No matching assets.'); self.preview.hide(); self.image.clear()

    def inspect(self,item,*_):
        if self.viewer is not None:
            self.viewer.deleteLater()
            self.viewer=None
        self.instances.clear()
        self.instances.hide()
        self.reimport.hide()
        self.relink.hide()
        self.move_model.hide()
        self.reverse_move.hide()
        self.edit_drawing.hide()
        self.preview.hide()
        if item is None: return
        path=item.text(0); self.selected=path; record=self.records[path]
        self.image.clear()
        if record.dimensions:
            reader=QImageReader(str(project_child(self.root,path)))
            reader.setScaledSize(reader.size().scaled(240,145,Qt.KeepAspectRatio))
            self.image.setPixmap(QPixmap.fromImage(reader.read()))
        self.instances.addItem('Go to scene instance…',None)
        for e in getattr(self.parent(),'scene',{}).get('entities',[]):
            if e.get('mesh')==path: self.instances.addItem(e.get('name',e['id']),e['id'])
        self.instances.setVisible(self.instances.count()>1)
        sections=[path]
        if record.problems: sections.append('Import problems\n'+'\n'.join(record.problems))
        model = Path(path).suffix.lower() in ('.glb', '.gltf')
        missing = model and path.startswith('assets/') and 'File missing' in record.problems
        if missing:
            if self.settings.contains(self.digest_key(path)):
                sections.append('Relink checks the model and dependencies against the last inspection.')
            else:
                sections.append(f'No previous fingerprint. Relink by original filename ({Path(path).name}) only.')
            sections.append('Relink copies files back to the original paths. Use Reimport for a different model.')
        if self.over_budget(record): sections.append('Exceeds the selected asset budget.')
        sections.append('Referenced by\n'+('\n'.join(sorted(record.users)) or 'No static references'))
        if record.dependencies: sections.append('Uses\n'+'\n'.join(sorted(record.dependencies)))
        self.details.setText('\n\n'.join(sections))
        self.preview.setVisible(model and not record.problems)
        self.relink.setVisible(missing)
        self.reimport.setVisible(model and path.startswith('assets/'))
        self.move_model.setVisible(model and path.startswith('assets/') and not record.problems)
        previous = self.previous_move()
        if previous and not record.problems:
            self.reverse_move.setToolTip('Restore the model and saved references to ' + previous.original)
            self.reverse_move.show()
        self.edit_drawing.setVisible(bool(vector_source(self.root, path)))

    def goto_instance(self,index):
        eid=self.instances.itemData(index)
        if eid:
            self.accept()
            w=self.parent()
            w.refresh_hierarchy(eid)
            w.frame_selected_entity()

    def open_model(self):
        try:
            if self.viewer: return
            self.viewer=model_widget(self.root,self.selected,self)
            self.side_layout.insertWidget(0,self.viewer,1)
            self.preview.hide()
        except (ValueError,OSError,TypeError) as error: self.details.setText(str(error))


def model_widget(root,path,parent):
    from PySide6.QtWebEngineWidgets import QWebEngineView
    source=model_preview_file(root,path)
    view=QWebEngineView(parent)
    view.setMinimumHeight(170)
    view.load(QUrl.fromLocalFile(str(source)))
    return view


def model_preview_file(root,path):
    key=sha256(path.encode()).hexdigest()[:16]
    markup=f'<rml><body><div ne-model="{escape(path,quote=True)}" style="height:100%;width:100%;"></div></body></rml>'
    target=project_child(root,'generated/asset-preview/'+key+'.html')
    write_text_if_changed(target,layout_html(markup,Path(path).name,root))
    return target


def open_model_preview(root,path):
    if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(model_preview_file(root,path)))): raise ValueError('Could not open the browser')
