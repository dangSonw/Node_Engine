"""Edit reusable game UI templates using the shared scene undo transaction."""
from copy import deepcopy
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QTextCursor, QDesktopServices
from PySide6.QtWidgets import (QDialog,QDialogButtonBox,QFileDialog,QFormLayout,QHBoxLayout,
    QLabel,QLineEdit,QListWidget,QListWidgetItem,QPlainTextEdit,QPushButton,QVBoxLayout,
    QTreeWidgetItem,QSplitter,QWidget,QTabWidget,QComboBox)
from editor.core import ui
from editor.core.app_widgets import WIDGETS, insert_widget, widget_fragment
from xml.etree import ElementTree as ET
from .layout_designer import (
    LayoutTree, WidgetPalette, THEMES, VARIANTS, tree_document, place_element, apply_theme, apply_variant,
)
from editor.core.portable_layout import layout_html, export_android
from editor.core.app_sources import app_sources
from editor.core.document import write_text_if_changed
from pathlib import Path


def widget_asset(parent, label, root):
    if label not in ('Project image','3D model (portable)','Annotated 3D model'):
        return ''
    if root is None:
        raise ValueError('Open a project to select an asset.')
    pattern='Images (*.png *.jpg *.jpeg)' if label=='Project image' else 'Models (*.glb *.gltf)'
    file,_=QFileDialog.getOpenFileName(parent,'Select project asset',str(root/'assets'),pattern)
    if not file:
        return None
    path=Path(file).resolve()
    if not path.is_relative_to((root/'assets').resolve()):
        raise ValueError('Select a file inside the project assets folder.')
    return path.relative_to(root.resolve()).as_posix()


class TemplateDialog(QDialog):
    def __init__(self,asset,parent=None,root=None):
        super().__init__(parent); self.setWindowTitle('App layout'); self.resize(940,650)
        self.root=Path(root) if root is not None else None
        self.asset=deepcopy(asset)
        layout=QVBoxLayout(self); form=QFormLayout()
        self.name=QLineEdit(asset['name']); self.name.setAccessibleName('Template name')
        form.addRow('Name',self.name); form.addRow('ID',QLabel(asset['id'])); layout.addLayout(form)
        self.markup=QPlainTextEdit(asset['rml']); self.markup.setAccessibleName('Template RML')
        panes=QSplitter(); layout.addWidget(panes,1)
        sidebar=QWidget(); side=QVBoxLayout(sidebar); side.setContentsMargins(0,0,4,0)
        search=QLineEdit(); search.setPlaceholderText('Find widget…'); search.setClearButtonEnabled(True)
        side.addWidget(search)
        self.palette=WidgetPalette(); self.palette.setHeaderLabel('Widgets'); self.palette.setDragEnabled(True); side.addWidget(self.palette)
        for category,items in WIDGETS.items():
            group=QTreeWidgetItem(self.palette,[category])
            for label in items:
                QTreeWidgetItem(group,[label])
        self.palette.expandAll()
        search.textChanged.connect(self.filter_widgets)
        self.palette.itemDoubleClicked.connect(self.add_widget)
        insert=QPushButton('Insert widget'); insert.clicked.connect(lambda:self.add_widget(self.palette.currentItem())); side.addWidget(insert)
        self.tabs=QTabWidget()
        structure=QWidget(); page=QVBoxLayout(structure); page.setContentsMargins(0,4,0,0)
        self.tree=LayoutTree(); page.addWidget(self.tree,1)
        self.tree.dropped.connect(self.drop_element)
        tools=QHBoxLayout()
        self.theme=QComboBox(); self.theme.addItems(THEMES)
        self.variant=QComboBox(); self.variant.addItems(VARIANTS)
        self.theme.setPlaceholderText('Document style')
        self.variant.setPlaceholderText('Select element')
        for label,combo,callback in [('Theme',self.theme,self.set_theme),('Variant',self.variant,self.set_variant)]:
            combo.setAccessibleName(label)
            tools.addWidget(QLabel(label)); tools.addWidget(combo)
            combo.activated.connect(callback)
        tools.addStretch()
        for label,callback in [('Undo',self.markup.undo),('Redo',self.markup.redo)]:
            btn=QPushButton(label); btn.clicked.connect(callback); tools.addWidget(btn)
        page.addLayout(tools)
        self.tabs.addTab(structure,'Structure'); self.tabs.addTab(self.markup,'RML')
        panes.addWidget(sidebar); panes.addWidget(self.tabs); panes.setSizes([205,685])
        note=QLabel('Drag widgets into a container, or drop at the edge of a row to reorder. Use element IDs in the graph. The HTML / Android section runs in portable layouts.')
        note.setWordWrap(True); layout.addWidget(note)
        self.error=QLabel(); self.error.setWordWrap(True); layout.addWidget(self.error)
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject)
        if self.root is not None:
            preview=buttons.addButton('Preview in browser',QDialogButtonBox.ActionRole)
            preview.clicked.connect(self.preview_layout)
            for label,android in [('Export HTML…',False),('Android Studio ZIP…',True)]:
                btn=buttons.addButton(label,QDialogButtonBox.ActionRole)
                btn.clicked.connect(lambda checked=False,android=android:self.export_layout(android))
        layout.addWidget(buttons)
        self.markup.textChanged.connect(self.refresh_structure)
        self.tabs.currentChanged.connect(self.refresh_structure)
        self.tree.currentItemChanged.connect(self.show_variant)
        self.refresh_structure()

    def refresh_structure(self,*_):
        if self.tabs.currentIndex()!=0: return
        try: root=tree_document(self.markup.toPlainText())
        except (ValueError,ET.ParseError) as error:
            self.tree.clear(); self.error.setText(str(error)); return
        self.tree.load(root.find('body'))
        style=root.find("head/style[@id='ne-theme']")
        self.theme.setCurrentIndex(self.theme.findText(style.get('data-theme','')) if style is not None else -1)
        self.variant.setCurrentIndex(-1)

    def show_variant(self,item,*_):
        if item is None: return
        from .layout_designer import item_at
        root=tree_document(self.markup.toPlainText())
        node=item_at(root.find('body'),item.data(0,Qt.UserRole))
        classes=node.get('class','').split()
        self.variant.setCurrentText(next((v for v in VARIANTS if 'ne-'+v.lower() in classes),'Default'))

    def replace_markup(self,markup):
        cursor=self.markup.textCursor()
        cursor.select(QTextCursor.Document); cursor.insertText(markup)

    def write_structure(self,root):
        self.replace_markup(ET.tostring(root,encoding='unicode'))

    def set_theme(self,*_):
        try:
            root=tree_document(self.markup.toPlainText())
            apply_theme(root,self.theme.currentText()); self.write_structure(root)
        except (ValueError,ET.ParseError) as error: self.error.setText(str(error))

    def set_variant(self,*_):
        item=self.tree.currentItem()
        if item is None:
            self.error.setText('Select an element first.'); return
        root=tree_document(self.markup.toPlainText()); path=item.data(0,Qt.UserRole)
        apply_variant(root,path,self.variant.currentText())
        if root.find("head/style[@id='ne-theme']") is None: apply_theme(root,'Harbor')
        self.write_structure(root)

    def drop_element(self,value,path,where):
        if isinstance(value,str):
            self.insert_control(value,path,where)
        else:
            try:
                root=tree_document(self.markup.toPlainText())
                place_element(root,path,source=value,where=where)
                self.write_structure(root)
            except (ValueError,ET.ParseError) as error: self.error.setText(str(error))

    def filter_widgets(self,query):
        for index in range(self.palette.topLevelItemCount()):
            group=self.palette.topLevelItem(index)
            for row in range(group.childCount()):
                item=group.child(row)
                item.setHidden(query.casefold() not in (group.text(0)+' '+item.text(0)).casefold())
            group.setHidden(all(group.child(row).isHidden() for row in range(group.childCount())))

    def add_widget(self,item,*_):
        if item is None or item.parent() is None: return
        current=self.tree.currentItem() if self.tabs.currentIndex()==0 else None
        self.insert_control(item.text(0),current.data(0,Qt.UserRole) if current else None)

    def insert_control(self,label,path=None,where='inside'):
        try:
            resource=widget_asset(self,label,self.root)
            if resource is None:
                return
            markup=self.markup.toPlainText()
            if path is None:
                markup,key=insert_widget(markup,label,resource)
            else:
                block,key=widget_fragment(markup,label,resource)
                root=tree_document(markup)
                place_element(root,path,fragment=block,where=where)
                markup=ET.tostring(root,encoding='unicode')
        except (ValueError,ET.ParseError) as error:
            self.error.setText(str(error)); return
        self.replace_markup(markup)
        self.markup.moveCursor(QTextCursor.Start)
        self.markup.find(f'id="{key}"')
        self.error.setText(f'Inserted {key}')

    def export_layout(self,android):
        title=self.name.text().strip() or 'Application'
        extension='zip' if android else 'html'
        dest,_=QFileDialog.getSaveFileName(self,'Export current layout',str(self.root/f'layout.{extension}'),f'Layout (*.{extension})')
        if not dest: return
        try:
            content=self.portable_document(title)
            if android: export_android(dest,content,title,self.asset['id'],project=self.owning_project(),root=self.root)
            else: write_text_if_changed(dest,content)
            self.error.setText(f'Exported {dest}')
        except (ValueError,OSError) as error:
            self.error.setText(str(error))

    def owning_project(self):
        window=self.parentWidget()
        while window is not None and not getattr(window,'project_path',None):
            window=window.parentWidget()
        return window.project if window is not None else None

    def portable_document(self,title):
        return layout_html(self.markup.toPlainText(),title,self.root,sources=app_sources(self.root,self.owning_project() or {},self.asset['id']))

    def preview_layout(self):
        try:
            path=self.root/'generated'/'layout-preview'/(self.asset['id']+'.html')
            write_text_if_changed(path,self.portable_document(self.name.text()))
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                raise ValueError('Windows could not open the layout preview.')
        except (ValueError,OSError) as error:
            self.error.setText(str(error))

    def accept(self):
        value=dict(self.asset,name=self.name.text().strip(),rml=self.markup.toPlainText())
        try: ui.validate_assets([value])
        except ValueError as error: self.error.setText(str(error)); return
        self.asset=value; super().accept()


class UiLibraryDialog(QDialog):
    def __init__(self,scene,root,parent=None):
        super().__init__(parent); self.setWindowTitle('UI Templates'); self.resize(620,440)
        self.result_scene=deepcopy(scene); self.root=root
        layout=QVBoxLayout(self); self.list=QListWidget(); layout.addWidget(self.list)
        self.list.itemDoubleClicked.connect(self.edit)
        row=QHBoxLayout()
        for label,fn in [('New HUD',self.create),('Edit…',self.edit),('Import RML…',self.choose),('Remove',self.remove)]:
            button=QPushButton(label); button.clicked.connect(fn); row.addWidget(button)
        layout.addLayout(row)
        note=QLabel('Create Widget instantiates a template. Use a unique widget name, then address controls by their element ID. Removing a template can leave missing graph references.')
        note.setWordWrap(True); layout.addWidget(note)
        self.error=QLabel(); self.error.setWordWrap(True); layout.addWidget(self.error)
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject); layout.addWidget(buttons)
        self.refresh()

    def refresh(self,selected=None):
        self.list.clear()
        for a in ui.scene_assets(self.result_scene):
            item=QListWidgetItem(a['name']); item.setData(Qt.UserRole,a['id']); item.setToolTip(a['id']); self.list.addItem(item)
            if a['id']==selected: self.list.setCurrentItem(item)
        if self.list.currentRow()<0 and self.list.count(): self.list.setCurrentRow(0)

    def put(self,asset):
        try: self.result_scene=ui.put_asset(self.result_scene,asset)
        except ValueError as error: self.error.setText(str(error)); return
        self.error.clear(); self.refresh(asset['id'])

    def create(self): self.put(ui.new_asset())

    def edit(self,*_):
        if not (item:=self.list.currentItem()): return
        asset=next(a for a in ui.scene_assets(self.result_scene) if a['id']==item.data(Qt.UserRole))
        dialog=TemplateDialog(asset,self,root=self.root)
        if dialog.exec()==QDialog.Accepted: self.put(dialog.asset)
        dialog.deleteLater()

    def choose(self):
        path,_=QFileDialog.getOpenFileName(self,'Import UI Template',str(self.root),'RmlUi template (*.rml)')
        if not path: return
        try:
            source=Path(path)
            if source.stat().st_size>1024*1024: raise ValueError('UI template exceeds 1 MiB')
            self.put(ui.new_asset(source.stem,source.read_text('utf-8-sig')))
        except (ValueError,OSError) as error: self.error.setText(str(error))

    def remove(self):
        if not (item:=self.list.currentItem()): return
        self.result_scene['ui_assets']=[a for a in ui.scene_assets(self.result_scene) if a['id']!=item.data(Qt.UserRole)]
        self.refresh()
