"""Exercise the actual LifePlan Designer on an isolated project copy."""
import argparse
import json
import math
from pathlib import Path
import shutil
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtNetwork import QLocalSocket
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from editor.ui.main_window import MainWindow
from editor.core.document import load_project
from editor.core.app_sources import app_sources
from editor.core.portable_layout import layout_html


def measure_updates(view, root, js, wait):
    """Measure from starting each save to observing the new value in WebEngine."""
    css=root/'src/style.css'
    function=root/'src/valid-interval.js'
    startup=root/'src/app.js'
    original={p:p.read_text('utf8') for p in (css,function,startup)}
    samples={key:[] for key in ('css','label','function','startup')}

    def measure(key, edit, condition):
        previous=view.page
        start=monotonic()
        edit()
        try:
            wait(lambda:not view.applying and not view.candidate and js(condition),key+' update')
        except AssertionError as error:
            raise AssertionError((condition,view.notice.text(),view.last_update)) from error
        elapsed=round(1000*(monotonic()-start),2)
        assert (previous is view.page)==(key!='startup')
        assert js("document.querySelector('#entry [name=title]')?.value")=='Unsaved QA'
        samples[key].append(dict(visibleMs=elapsed,**view.last_update))

    for index in range(1,6):
        measure('css',lambda:css.write_text(original[css]+f'\n#entry {{outline-offset:{index}px}}','utf8'),
                f"getComputedStyle(document.querySelector('#entry')).outlineOffset==='{index}px'")
        measure('label',lambda:view.apply('#brand','text',f'QA {index}'),
                f"document.getElementById('brand').textContent==='QA {index}.'")
        measure('function',lambda:function.write_text(f'function(){{return {index}}}','utf8'),
                f'lifeplanValidInterval()==={index}')
        measure('startup',lambda:startup.write_text(original[startup]+f'\nwindow.qaReload={index};','utf8'),
                f'window.qaReload==={index}')
    # Coalesced writes, atomic replacement and a second changed file in the same batch.
    for index in range(10,14):
        css.write_text(original[css]+f'\n#entry {{outline-offset:{index}px}}','utf8')
    replacement=css.with_suffix('.tmp')
    replacement.write_text(original[css]+'\n#entry {outline-offset:17px}','utf8')
    replacement.replace(css)
    function.write_text(original[function],'utf8')
    wait(lambda:js("getComputedStyle(document.querySelector('#entry')).outlineOffset==='17px' && "
                   "lifeplanValidInterval('09:00','10:00')===true"),'atomic and multi-file edit')
    assert view.sources==app_sources(root,view.window.project,view.layout_id)
    css.write_text(original[css],'utf8')
    startup.write_text(original[startup],'utf8')
    view.apply('#brand','text','LifePlan QA')
    wait(lambda:view.candidate is None and js("!window.qaReload && document.querySelector('#entry [name=title]')?.value==='Unsaved QA'"),
         'restore after simultaneous changes')
    assert view.sources==app_sources(root,view.window.project,view.layout_id)
    report={}
    for key,rows in samples.items():
        times=sorted(row['visibleMs'] for row in rows)
        report[key]=dict(medianMs=median(times),p95Ms=times[math.ceil(.95*len(times))-1],samples=rows)
    return report


def verify(project,report):
    app=QApplication.instance() or QApplication([])
    def wait(fn,label):
        deadline=monotonic()+16
        while monotonic()<deadline:
            app.processEvents()
            value=fn()
            if value:
                return value
            sleep(.01)
        raise AssertionError(label)
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        for name in ('scenes','graphs','src','platform','assets'):
            shutil.copytree(project.parent/name,root/name)
        path=root/project.name
        shutil.copyfile(project,path)
        window=MainWindow(settings=QSettings(str(root/'settings.ini'),QSettings.IniFormat))
        assert window.open_project(path)
        window.show()
        window.plugins.enable('nodescp')
        service=window.plugins.plugins['nodescp'].instance
        def request(method,**params):
            client=QLocalSocket()
            client.connectToServer(service.endpoint)
            assert client.waitForConnected(2000)
            client.write(json.dumps(dict(version=1,id=1,method=method,params=params)).encode()+b'\n')
            client.flush()
            wait(client.canReadLine,method)
            response=json.loads(bytes(client.readLine()))
            assert 'result' in response,response
            return response['result']
        registered=[]
        action=window.register_device_target('Test target',registered.append)
        action.trigger()
        assert registered==[path]
        action.deleteLater()
        window.actions['Play'].trigger()
        view=window.live_app
        assert view is not None,window.console.toPlainText()
        wait(lambda:view.loaded,view.notice.text() or 'WebView failed to load')
        def js(code):
            result=[]
            view.page.runJavaScript(code,0,lambda value:result.append(value))
            wait(lambda:len(result),'JS timeout')
            return result[0]
        wait(lambda:js("!!document.querySelector('#nav .add')"),'LifePlan navigation missing')
        view.sizes.setCurrentIndex(1)
        wait(lambda:abs(js('innerWidth')-393)<=2,'portrait viewport '+str([view.web.width(),js('innerWidth'),js('devicePixelRatio')]))
        view.inspect.click()
        js("document.querySelector('#nav .add').click()")
        wait(lambda:view.selection.get('selector'),'selection')
        selector=view.selection['selector']
        assert view.selection['matches']==1 and not js("!!document.querySelector('#entry')")
        pos=json.loads(js("JSON.stringify((()=>{let r=document.querySelector('#nav .add').getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]})())"))
        point=QPoint(round(pos[0]),round(pos[1]))
        target=view.web.focusProxy()
        QTest.mousePress(target,Qt.LeftButton,Qt.AltModifier,point)
        QTest.mouseMove(target,point+QPoint(8,-6))
        QTest.mouseRelease(target,Qt.LeftButton,Qt.AltModifier,point+QPoint(8,-6))
        wait(lambda:'8px' in view.asset()['rml'],'Alt-drag')
        window.adapter.graph.undo_stack().undo()
        wait(lambda:'8px' not in view.asset()['rml'],'undo drag')
        view.annotation.setText('Move the add button up')
        view.add_note()
        assert view.notes[-1]['selector']==selector
        t=monotonic()
        view.apply(selector,'margin-bottom','12px')
        wait(lambda:js("getComputedStyle(document.querySelector('#nav .add')).marginBottom")=='12px','style')
        latency=round((monotonic()-t)*1000,1)
        window.adapter.graph.undo_stack().undo()
        wait(lambda:js("getComputedStyle(document.querySelector('#nav .add')).marginBottom")!='12px','undo')
        window.adapter.graph.undo_stack().redo()
        wait(lambda:js("getComputedStyle(document.querySelector('#nav .add')).marginBottom")=='12px','redo')
        view.prop.setCurrentText('margin-bottom')
        view.value.setText('12px')
        report.parent.mkdir(parents=True,exist_ok=True)
        QTest.qWait(300)
        assert view.grab().save(str(report.with_suffix('.png')))
        view.inspect.click()
        revision=request('project.read')['revision']
        assert request('app.input',revision=revision,selector=selector)
        controls=request('app.tree')
        title='#entry [name="title"]'
        assert any(row['selector']==title for row in controls),controls
        assert request('app.input',revision=revision,selector=title,value='Unsaved QA')
        request('app.style',revision=revision,selector='#brand',property='text',value='LifePlan QA')
        wait(lambda:js("document.querySelector('#brand').textContent")=='LifePlan QA.','authored text')
        assert request('app.inspect')['notes'][0]['selector']==selector
        wait(lambda:js("document.querySelector('#entry [name=title]')?.value")=='Unsaved QA','draft')
        def changed_page(previous):
            wait(lambda:view.page is not previous and view.candidate is None,'structural update: '+view.notice.text())
            assert js("document.querySelector('#entry [name=title]')?.value")=='Unsaved QA'
        previous=view.page
        key=view.change_structure('#app','Heading')
        changed_page(previous)
        assert js('!!document.getElementById('+json.dumps(key)+')')
        previous=view.page
        window.adapter.graph.undo_stack().undo()
        changed_page(previous)
        assert not js('!!document.getElementById('+json.dumps(key)+')')
        previous=view.page
        startup=root/'src/app.js'
        startup.write_text(startup.read_text('utf8')+'\nwindow.__qaStartup=2;',encoding='utf8')
        changed_page(previous)
        assert js('window.__qaStartup')==2
        previous=view.page
        valid=startup.read_text('utf8')
        startup.write_text(valid+'\nfunction (',encoding='utf8')
        wait(lambda:'Update rejected' in view.notice.text(),'reject startup error')
        assert view.page is previous and js("document.querySelector('#entry [name=title]').value")=='Unsaved QA'
        startup.write_text(valid+'\nwindow.__qaStartup=3;',encoding='utf8')
        changed_page(previous)
        assert js('window.__qaStartup')==3
        timings=measure_updates(view,root,js,wait)
        view.apply(title,'placeholder','QA title')
        wait(lambda:js("document.querySelector('#entry [name=title]').placeholder")=='QA title','dynamic placeholder')
        js("document.querySelector('#entry [name=title]').setAttribute('placeholder','From app')")
        wait(lambda:js("document.querySelector('#entry [name=title]').placeholder")=='QA title','rerender override')
        view.apply(title,'placeholder','')
        wait(lambda:js("document.querySelector('#entry [name=title]').placeholder")=='From app','reset override')
        view.apply(title,'placeholder','QA title')
        wait(lambda:js("document.querySelector('#entry [name=title]').placeholder")=='QA title','restore override')
        source=root/'src/valid-interval.js'
        old=source.read_text('utf8')
        t=monotonic()
        source.write_text("function(start,end) { return false; }",encoding='utf8')
        wait(lambda:js("lifeplanValidInterval('09:00','10:00')") is False,'function hot reload')
        logic_latency=round((monotonic()-t)*1000,1)
        source.write_text('function (broken {',encoding='utf8')
        wait(lambda:'Invalid update' in view.notice.text(),'invalid update diagnostics')
        assert js("lifeplanValidInterval('09:00','10:00')") is False
        source.write_text(old,encoding='utf8')
        wait(lambda:js("lifeplanValidInterval('09:00','10:00')") is True,'recover function')
        stylesheet=root/'src/style.css'
        stylesheet.write_text(stylesheet.read_text('utf8')+'\n#entry {outline:3px solid red}',encoding='utf8')
        wait(lambda:js("getComputedStyle(document.querySelector('#entry')).outlineColor")=='rgb(255, 0, 0)','css watch')
        view.sizes.setCurrentIndex(3)
        wait(lambda:js('innerWidth > innerHeight'),'landscape')
        assert js("document.querySelector('#entry [name=title]').value")=='Unsaved QA'
        submit='#entry [type="submit"]'
        assert any(row['selector']==submit for row in request('app.tree'))
        assert request('app.input',selector=submit,revision=request('project.read')['revision'])
        wait(lambda:js("!document.querySelector('#entry') && document.querySelector('#workspace').textContent.includes('Unsaved QA')"),'NodeSCP saved activity')
        assert window.save_project()
        manifest,_,scene=load_project(path)
        asset=scene['ui_assets'][0]
        html=layout_html(asset['rml'],manifest['name'],root,sources=app_sources(root,manifest,asset['id']))
        assert f'{selector} {{ margin-bottom: 12px' in html and 'NE_PICK' not in html
        assert 'QA title' in html and 'neSetContentRules' in html
        result=dict(layout=asset['id'],selected=selector,styleApplyMs=latency,watchFunctionMs=logic_latency,
                    updates=timings,
                    passes=['F5 LifePlan','selection','annotation','CSS edit','undo','redo','function hot reload',
                            'rapid saves','atomic replacement','simultaneous source edits',
                            'bad function rollback','CSS file watcher','form and orientation','save and export',
                            'Alt-drag and undo','authored text','NodeSCP control tree and input',
                            'NodeSCP saved activity','plugin device action','insert running widget','undo structure',
                            'startup update with draft','generated content override','startup rollback','startup recovery','rerender override','reset override','exported override'])
        report.write_text(json.dumps(result,indent=2),encoding='utf8')
        print(json.dumps(result))
        view.close()
        app.processEvents()
        window.close()
        app.processEvents()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project',type=Path)
    parser.add_argument('report',type=Path)
    args=parser.parse_args()
    verify(args.project,args.report)
