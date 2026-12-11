"""Asset inspection, scene drop targets and offline previews."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from html import escape
from pathlib import Path
from PySide6.QtCore import Qt, QMimeData, Signal, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QImageReader, QPixmap
from PySide6.QtWidgets import (QComboBox,QDialog,QFormLayout,QHBoxLayout,QLabel,QLineEdit,
    QListWidget,QPushButton,QSpinBox,QSplitter,QTreeWidget,QTreeWidgetItem,QVBoxLayout,QWidget)
from editor.core.asset_report import asset_report
from editor.core.document import write_text_if_changed
from editor.core.portable_layout import layout_html
from editor.core.projects import project_child
from .scene_palette import PRESET_MIME, PresetList

MODEL_MIME='application/x-nodeengine-project-model'


class AssetList(QListWidget):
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


class AssetInspector(QDialog):
    def __init__(self,root,manifest,documents,selected,settings,parent):
        super().__init__(parent)
        self.root=root; self.records={}; self.selected=selected
        self.setWindowTitle('Asset Inspector'); self.resize(940,550)
        layout=QVBoxLayout(self); row=QHBoxLayout(); layout.addLayout(row)
        self.search=QLineEdit(); self.search.setPlaceholderText('Filter by path or consumer…')
        self.mode=QComboBox(); self.mode.addItems(['All assets','Import problems','Over budget','Models','Images'])
        row.addWidget(self.search,1); row.addWidget(self.mode)
        self.table=QTreeWidget(); self.table.setHeaderLabels(['Asset','KiB','Triangles','Image size'])
        self.details=QLabel('Reading project assets…'); self.details.setWordWrap(True)
        self.details.setTextFormat(Qt.PlainText); self.details.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.image=QLabel(); self.image.setAlignment(Qt.AlignCenter)
        self.preview=QPushButton('Orbit model in browser'); self.preview.clicked.connect(self.open_model)
        self.preview.hide()
        side=QWidget(); info=QVBoxLayout(side); info.addWidget(self.image); info.addWidget(self.details); info.addStretch(); info.addWidget(self.preview)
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
        worker=ThreadPoolExecutor(max_workers=1,thread_name_prefix='asset-inventory')
        future=worker.submit(asset_report,root,manifest,documents)
        worker.shutdown(wait=False)
        self.timer=QTimer(self)
        def receive():
            if not future.done(): return
            self.timer.stop()
            try: self.records=future.result(); self.populate()
            except (OSError,ValueError,TypeError) as error: self.details.setText(str(error))
        self.timer.timeout.connect(receive); self.timer.start(50)

    def over_budget(self,record):
        return record.triangles>self.mesh_budget.value() or max(record.dimensions,default=0)>self.texture_budget.value()

    def populate(self,*_):
        query=self.search.text().casefold(); mode=self.mode.currentIndex()
        self.table.clear()
        for path,record in sorted(self.records.items()):
            if query not in (path+' '+' '.join(sorted(record.users))).casefold(): continue
            if mode==1 and not record.problems or mode==2 and not self.over_budget(record): continue
            if mode==3 and Path(path).suffix.lower() not in ('.gltf','.glb'): continue
            if mode==4 and not record.dimensions: continue
            row=QTreeWidgetItem(self.table,[path,f'{record.size/1024:,.1f}',f'{record.triangles:,}' if record.triangles else '',
                                            ' × '.join(map(str,record.dimensions))])
            if path==self.selected: self.table.setCurrentItem(row)
        if not self.table.currentItem(): self.table.setCurrentItem(self.table.topLevelItem(0))
        self.table.resizeColumnToContents(0)
        if not self.table.currentItem(): self.details.setText('No matching assets.'); self.preview.hide(); self.image.clear()

    def inspect(self,item,*_):
        if item is None: return
        path=item.text(0); self.selected=path; record=self.records[path]
        self.image.clear()
        if record.dimensions:
            reader=QImageReader(str(project_child(self.root,path)))
            reader.setScaledSize(reader.size().scaled(240,145,Qt.KeepAspectRatio))
            self.image.setPixmap(QPixmap.fromImage(reader.read()))
        sections=[path]
        if record.problems: sections.append('Import problems\n'+'\n'.join(record.problems))
        if self.over_budget(record): sections.append('Exceeds the selected asset budget.')
        sections.append('Referenced by\n'+('\n'.join(sorted(record.users)) or 'No static references'))
        if record.dependencies: sections.append('Uses\n'+'\n'.join(sorted(record.dependencies)))
        self.details.setText('\n\n'.join(sections))
        self.preview.setVisible(Path(path).suffix.lower() in ('.glb','.gltf') and not record.problems)

    def open_model(self):
        try:
            open_model_preview(self.root,self.selected)
        except (ValueError,OSError,TypeError) as error: self.details.setText(str(error))


def open_model_preview(root,path):
    key=sha256(path.encode()).hexdigest()[:16]
    markup=f'<rml><body><div ne-model="{escape(path,quote=True)}" style="height:100%;width:100%;"></div></body></rml>'
    target=project_child(root,'generated/asset-preview/'+key+'.html')
    write_text_if_changed(target,layout_html(markup,Path(path).name,root))
    if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(target))): raise ValueError('Could not open the browser')
