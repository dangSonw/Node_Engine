"""On-demand app preview. Qt WebEngine and designer instrumentation stay in the editor."""
import json
from pathlib import Path
import re
from time import monotonic
from uuid import uuid4
from xml.etree import ElementTree as ET

from PySide6.QtCore import QFileSystemWatcher, QTemporaryDir, QTimer, Qt, QUrl
from PySide6.QtWidgets import (QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QSplitter, QVBoxLayout, QWidget, QDialog)
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings, QWebEngineScript
from PySide6.QtWebEngineWidgets import QWebEngineView

from editor.core.app_sources import PreviewSources, app_sources
from editor.core.app_widgets import WIDGETS, widget_fragment
from editor.core.document import write_text_if_changed
from editor.core.live_design import (CONTENT, PROPERTIES, SELECTOR, authored_node, content_change, content_delta,
                                     content_rules, override_content, design_css, style_change)
from editor.core.portable_layout import ASSETS, layout_html
from editor.core.ui import put_asset


class PreviewPage(QWebEnginePage):
    def __init__(self, profile, owner):
        super().__init__(profile,owner.web)
        self.owner=owner
        self.error=''
        self.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessFileUrls,False)
        self.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls,False)

    def acceptNavigationRequest(self,url,kind,is_main):
        return is_main and url.toLocalFile()==str(self.owner.file.as_posix())

    def javaScriptConsoleMessage(self,level,message,line,source):
        if self is self.owner.candidate:
            if level==self.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
                self.error=message[:300]
                QTimer.singleShot(0,self.owner,lambda:self.owner.finish_swap(self,self.error))
            if message=='NE_RESTORED '+self.owner.ticket:
                QTimer.singleShot(0,self.owner,lambda:self.owner.finish_swap(self))
            return
        if self is not self.owner.page:
            return
        if message.startswith('NE_PICK ') and self.owner.inspect.isChecked():
            try:
                item=json.loads(message[8:])
                if not item['selector'] or re.fullmatch(SELECTOR,item['selector']):
                    self.owner.selection=item
                    self.owner.selected.setText(f"{item['name']} · {item['selector']} ({item['matches']})")
                    self.owner.read_property()
            except (KeyError,ValueError,TypeError):
                pass
        elif message.startswith('NE_DRAG ') and self.owner.inspect.isChecked():
            try:
                change=json.loads(message[8:])
                self.owner.apply_styles(change['selector'],change['styles'])
            except (KeyError,ValueError,TypeError) as error:
                self.owner.notice.setText(str(error))
        elif level==self.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
            self.owner.page_error=True
            self.owner.notice.setText(f'Line {line}: {message[:300]}')


class LiveApp(QDialog):
    def __init__(self,window):
        super().__init__(window)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle('Live App Designer')
        self.resize(880,780)
        self.window=window
        self.project_path=window.project_path
        assets=window.scene.get('ui_assets',[])
        if not assets:
            raise ValueError('Add a UI template to the scene first')
        self.layout_id=window.project.get('portable_app',{}).get('layout',assets[0]['id'])
        self.directory=QTemporaryDir()
        if not self.directory.isValid():
            raise OSError('Could not create the editor preview directory')
        self.file=Path(self.directory.path())/'preview.html'
        self.loaded=False
        self.page_error=False
        self.sources=None
        self.source_cache=PreviewSources()
        self.scheduled_at=None
        self.last_update={}
        self.markup=''
        self.selection={}
        self.notes=[]
        self.generation=0
        self.applying=False
        self.candidate=None
        self.ticket=''
        self.refresh_pending=False
        layout=QVBoxLayout(self)
        bar=QHBoxLayout()
        layout.addLayout(bar)
        self.inspect=QPushButton('Select element')
        self.inspect.setCheckable(True)
        self.inspect.setToolTip('Click to inspect. Alt-drag to reposition the selected control.')
        self.inspect.toggled.connect(self.inspect_mode)
        bar.addWidget(self.inspect)
        self.sizes=QComboBox()
        self.sizes.addItems(['Fit','Phone · 393','Compact · 320','Landscape · 847','Tablet · 800'])
        self.sizes.currentIndexChanged.connect(self.resize_preview)
        bar.addWidget(self.sizes)
        reload_button=QPushButton('Reload app')
        reload_button.clicked.connect(lambda:self.refresh(True))
        bar.addWidget(reload_button)
        save=QPushButton('Save project')
        save.clicked.connect(window.save_project)
        bar.addWidget(save)
        panes=QSplitter()
        layout.addWidget(panes,1)
        self.web=QWebEngineView()
        panes.addWidget(self.web)
        self.profile=QWebEngineProfile(self.web)
        instrumentation=QWebEngineScript()
        instrumentation.setName('Live App session')
        instrumentation.setWorldId(0)
        instrumentation.setInjectionPoint(QWebEngineScript.DocumentCreation)
        instrumentation.setSourceCode((ASSETS/'live-state.js').read_text('utf8'))
        self.profile.scripts().insert(instrumentation)
        self.page=PreviewPage(self.profile,self)
        self.web.setPage(self.page)
        self.page.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessFileUrls,False)
        self.page.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls,False)
        self.page.loadFinished.connect(self.on_load)
        side=QWidget()
        form=QFormLayout(side)
        self.selected=QLabel('Select a control in the running app.')
        self.selected.setWordWrap(True)
        form.addRow(self.selected)
        self.prop=QComboBox()
        self.prop.addItems((*PROPERTIES,*CONTENT))
        form.addRow('Property',self.prop)
        self.value=QLineEdit()
        self.value.setPlaceholderText('e.g. 12px')
        self.value.returnPressed.connect(lambda:self.edit(self.value.text()))
        form.addRow('Value',self.value)
        self.prop.currentTextChanged.connect(self.read_property)
        for label,callback in [('Apply',lambda:self.edit(self.value.text())),('Reset property',lambda:self.edit('')),
                               ('Undo',lambda:window.adapter.graph.undo_stack().undo()),
                               ('Redo',lambda:window.adapter.graph.undo_stack().redo())]:
            btn=QPushButton(label)
            btn.clicked.connect(callback)
            form.addRow(btn)
        self.widget_type=QComboBox()
        for category in WIDGETS.values():
            self.widget_type.addItems(list(category))
        form.addRow('Widget',self.widget_type)
        actions=QHBoxLayout()
        for label,remove in [('Insert',False),('Remove',True)]:
            btn=QPushButton(label)
            btn.clicked.connect(lambda _=False,r=remove:self.edit_structure(r))
            actions.addWidget(btn)
        form.addRow(actions)
        self.annotation=QLineEdit()
        self.annotation.setMaxLength(500)
        self.annotation.setPlaceholderText('Describe the change for AI')
        form.addRow(self.annotation)
        note=QPushButton('Pin note to selection')
        note.clicked.connect(self.add_note)
        form.addRow(note)
        panes.addWidget(side)
        panes.setSizes([540,240])
        self.notice=QLabel()
        self.notice.setWordWrap(True)
        layout.addWidget(self.notice)
        self.watch=QFileSystemWatcher(self)
        self.timer=QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(45)
        self.timer.timeout.connect(self.refresh)
        self.watch.fileChanged.connect(self.schedule)
        self.watch.directoryChanged.connect(self.schedule)
        self.refresh(True)

    def asset(self):
        return next((a for a in self.window.scene.get('ui_assets',[]) if a['id']==self.layout_id),None)

    def resize_preview(self,index):
        width=[0,393,320,847,800][index]
        if width:
            self.resize(max(width+300,680),480 if index==3 else 800)
        self.web.setMinimumWidth(width)
        self.web.setMaximumWidth(width or 16777215)

    def schedule(self,path=None):
        if path:
            self.source_cache.invalidate(path)
        self.scheduled_at=monotonic()
        self.timer.start()

    def on_load(self,ok):
        self.loaded=ok
        if ok:
            self.page.runJavaScript((ASSETS/'live-designer.js').read_text('utf8'),1)
            self.inspect_mode(self.inspect.isChecked())
            if not self.page_error:
                self.notice.setText('Running · styles, authored labels and declared functions update live')
        else:
            self.notice.setText('Preview failed to load')
        if ok:
            self.schedule()

    def inspect_mode(self,active):
        if self.loaded:
            self.page.runJavaScript('globalThis.neInspect?.('+json.dumps(active)+')',1)

    def set_watch(self,paths):
        wanted={str(p) for path in paths for p in (path,path.parent)}
        current=set(self.watch.files()+self.watch.directories())
        if current-wanted:
            self.watch.removePaths(list(current-wanted))
        if wanted-current:
            self.watch.addPaths(list(wanted-current))

    def refresh(self,force=False):
        asset=self.asset()
        if self.window.project_path!=self.project_path or not asset:
            self.close()
            return
        try:
            if self.candidate is not None or (self.applying and not force):
                self.refresh_pending=True
                return
            debounce=(monotonic()-self.scheduled_at)*1000 if self.scheduled_at else 0
            self.scheduled_at=None
            if force:
                self.source_cache=PreviewSources()
            sources=app_sources(self.project_path.parent,self.window.project,self.layout_id,cache=self.source_cache)
            markup=asset['rml']
            self.set_watch(sources.paths)
            if force:
                html=layout_html(markup,self.window.project['name'],self.project_path.parent,sources=sources)
                write_text_if_changed(self.file,html)
                self.loaded=False
                self.applying=False
                self.refresh_pending=False
                self.page_error=False
                self.selection={}
                self.markup,self.sources=markup,sources
                self.generation+=1
                self.web.setUrl(QUrl.fromLocalFile(str(self.file)))
                return
            if not self.loaded or (markup==self.markup and self.sources==sources):
                return
            self.last_update=dict(debounceMs=round(debounce,2),
                                  filesRead=[p.name for p in self.source_cache.reads],mode='patch')
            if (sources.scripts!=self.sources.scripts or set(sources.functions)!=set(self.sources.functions)
                    or sources.icons!=self.sources.icons or sources.language!=self.sources.language):
                self.swap_page(markup,sources)
                return
            edits=content_delta(self.markup,markup) if markup!=self.markup else []
            if edits is None:
                self.swap_page(markup,sources)
                return
            # Define all replacement functions before publishing any of them.
            functions=',\n'.join(f'{json.dumps(k)}:({v}\n)' for k,v in sources.functions.items()
                        if v!=self.sources.functions[k])
            overrides=''
            if markup!=self.markup:
                rules=content_rules(ET.fromstring(markup))
                if rules!=content_rules(ET.fromstring(self.markup)):
                    overrides=(ASSETS/'app-content.js').read_text('utf8')+'\nneSetContentRules('+json.dumps(rules)+');'
                design=design_css(markup)
                if design!=design_css(self.markup):
                    overrides+='document.getElementById("ne-design").textContent='+json.dumps(design)+';'
            if sources.styles!=self.sources.styles:
                overrides+='document.getElementById("ne-project-css").textContent='+json.dumps(sources.styles)+';'
            script=(
                '(()=>{const updated={'+functions+'}; const edits='+json.dumps(edits)+';'
                'for(const [id,p,old] of edits){const el=document.getElementById(id);if(!el)return false;'
                'const prev=p==="text"?(el.firstChild?.nodeType===3?el.firstChild.data:null):el.getAttribute(p);'
                'if(prev!==old)return false;}'
                'for(const [id,p,old,v] of edits){const el=document.getElementById(id);'
                'if(p==="text"){if(el.firstChild?.nodeType===3){if(v===null)el.firstChild.remove();else el.firstChild.data=v;}'
                'else if(v!==null)el.prepend(document.createTextNode(v));}'
                'else if(v===null)el.removeAttribute(p);else el.setAttribute(p,v);}'
                'Object.assign(globalThis,updated);'+overrides+'return true;})()')
            self.generation+=1
            self.applying=True
            version=self.generation
            def applied(ok):
                if version!=self.generation or not self.loaded:
                    return
                self.applying=False
                if ok is True:
                    self.markup,self.sources=markup,sources
                    if self.inspect.isChecked():
                        self.page.runJavaScript('globalThis.neRefresh?.()',1)
                        self.read_property()
                    self.notice.setText('Updated live · session kept')
                else:
                    self.notice.setText('Invalid update or app-managed content · previous version is still running')
                if self.refresh_pending:
                    self.refresh_pending=False
                    self.schedule()
            self.page.runJavaScript(script,0,applied)
        except (ValueError,OSError,ET.ParseError) as e:
            self.notice.setText(str(e))

    def edit(self,value):
        try:
            self.apply(self.selection.get('selector',''),self.prop.currentText(),value)
        except (ValueError,ET.ParseError) as e:
            self.notice.setText(str(e))

    def swap_page(self,markup,sources):
        self.last_update['mode']='swap'
        html=layout_html(markup,self.window.project['name'],self.project_path.parent,sources=sources)
        write_text_if_changed(self.file,html)
        self.ticket=uuid4().hex
        page=PreviewPage(self.profile,self)
        self.candidate=page
        self.next_version=(markup,sources)
        self.notice.setText('Updating app and restoring the current session…')

        def captured(state):
            if page is not self.candidate:
                return
            if not isinstance(state,str) or page.error:
                self.finish_swap(page,page.error or 'Could not capture the current session')
                return
            script=('neRestoreSession(JSON.parse('+json.dumps(state)+')).then(()=>console.info('+
                    json.dumps('NE_RESTORED '+self.ticket)+')).catch(e=>console.error(e.message))')
            page.runJavaScript(script,0)

        def loaded(ok):
            if self.candidate is not page:
                return
            if not ok or page.error:
                self.finish_swap(page,page.error or 'Page load failed')
            else:
                self.web.setEnabled(False)
                self.page.runJavaScript('neCaptureSession()',0,captured)
        page.loadFinished.connect(loaded)
        QTimer.singleShot(8000,page,lambda:self.finish_swap(page,page.error or 'Session restore timed out'))
        page.setUrl(QUrl.fromLocalFile(str(self.file)))

    def finish_swap(self,page,error=''):
        if page is not self.candidate:
            return
        self.candidate=None
        self.web.setEnabled(True)
        if error or page.error:
            self.notice.setText('Update rejected · '+(error or page.error))
            page.deleteLater()
        else:
            old=self.page
            old.setParent(self)
            self.page=page
            self.web.setPage(page)
            old.deleteLater()
            page.loadFinished.connect(self.on_load)
            self.markup,self.sources=self.next_version
            self.generation+=1
            page.runJavaScript((ASSETS/'live-designer.js').read_text('utf8'),1)
            self.inspect_mode(self.inspect.isChecked())
            selector=self.selection.get('selector')
            if selector:
                def restored(found):
                    if page is self.page and self.selection.get('selector')==selector:
                        if found:
                            self.read_property()
                        else:
                            self.selection={}
                            self.selected.setText('Select a control in the running app.')
                page.runJavaScript('globalThis.neReselect?.('+json.dumps(selector)+')',1,restored)
            self.notice.setText('Updated live · session restored')
        if self.refresh_pending:
            self.refresh_pending=False
            self.schedule()

    def apply(self,selector,prop,value):
        self.apply_styles(selector,{prop:value})

    def edit_structure(self,remove=False):
        try:
            from .game_ui import widget_asset
            widget=None if remove else self.widget_type.currentText()
            resource=widget_asset(self,widget,self.project_path.parent)
            if resource is not None:
                self.change_structure(self.selection.get('selector',''),widget,resource)
        except (ValueError,KeyError,StopIteration,ET.ParseError) as error:
            self.notice.setText(str(error) or 'Unknown widget')

    def change_structure(self,selector,widget,asset_path=''):
        asset=self.asset()
        tree=ET.fromstring(asset['rml'],parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True)))
        body=tree.find('body')
        if body is None:
            raise ValueError('Layout needs a body')
        node=authored_node(tree,selector)
        if selector and node is None and widget is None:
            self.apply(selector,'display','none')
            return
        if selector and node is None:
            raise ValueError('Pick an authored container for structure edits. Generated controls support content and style overrides.')
        parent=next((p for p in body.iter() if node is not None and node in list(p)),body)
        if widget is None:
            if node is None:
                raise ValueError('Select a widget to remove')
            parent.remove(node)
        else:
            snippet,key=widget_fragment(asset['rml'],widget,asset_path)
            fragment=ET.fromstring(snippet)
            if node is None:
                body.append(fragment)
            elif node.tag in ('div','section','panel','form','details','dialog'):
                node.append(fragment)
            else:
                parent.insert(list(parent).index(node)+1,fragment)
        markup=ET.tostring(tree,encoding='unicode')
        layout_html(markup,self.window.project['name'],self.project_path.parent,sources=self.sources)
        self.window.push_scene('Remove widget' if widget is None else 'Insert '+widget,
                put_asset(self.window.scene,{**asset,'rml':markup}),self.window.selected_entity_id())
        self.refresh()
        return None if widget is None else key

    def read_property(self,*_):
        prop=self.prop.currentText()
        value=self.selection.get('props',{}).get(prop,'')
        selector=self.selection.get('selector')
        if prop in CONTENT and self.asset():
            node=authored_node(ET.fromstring(self.asset()['rml']), selector)
            if node is not None and not (prop=='text' and not (node.text or '').strip()):
                value=node.text if prop=='text' else node.get(prop)
            rules=content_rules(ET.fromstring(self.asset()['rml']))
            value=next((v for s,p,v in rules if s==selector and p==prop),value)
        elif selector and self.loaded:
            script=('(()=>{const el=document.querySelector('+json.dumps(selector)+');'
                    'return el && getComputedStyle(el).getPropertyValue('+json.dumps(prop)+');})()')
            def show(current):
                if (self.loaded and self.selection.get('selector')==selector and self.prop.currentText()==prop
                        and isinstance(current,str) and not self.value.hasFocus()):
                    self.value.setText(current)
            self.page.runJavaScript(script,1,show)
        self.value.setText(value or '')

    def apply_styles(self,selector,styles):
        asset=self.asset()
        if not asset:
            raise ValueError('The selected layout no longer exists')
        markup=asset['rml']
        for prop,value in styles.items():
            change=style_change
            if prop in CONTENT:
                node=authored_node(ET.fromstring(markup),selector)
                dynamic=node is None or (prop=='text' and not (node.text or '').strip())
                change=override_content if dynamic else content_change
            markup=change(markup,selector,prop,value)
        if markup!=asset['rml']:
            scene=put_asset(self.window.scene,{**asset,'rml':markup})
            self.window.push_scene(f'Style {selector}',scene,self.window.selected_entity_id())
            self.refresh()

    def add_note(self):
        text=self.annotation.text().strip()
        if self.selection and text:
            capture=Path(self.directory.path())/(uuid4().hex+'.png')
            saved=self.web.grab().scaledToWidth(min(self.web.width(),720)).save(str(capture))
            self.notes.append({k:v for k,v in self.selection.items() if k!='props'})
            self.notes[-1].update(layout=self.layout_id,generation=self.generation,note=text,image=str(capture) if saved else None)
            if len(self.notes)>32:
                old=self.notes.pop(0)
                if old.get('image'):
                    Path(old['image']).unlink(missing_ok=True)
            self.annotation.clear()
            self.notice.setText('Note available to NodeSCP · app.inspect')

    def closeEvent(self,event):
        if self.candidate is not None:
            self.candidate.deleteLater()
            self.candidate=None
        self.loaded=False
        self.generation+=1
        self.timer.stop()
        super().closeEvent(event)
