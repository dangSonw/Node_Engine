import os
import subprocess
from time import monotonic, sleep
from zipfile import ZipFile

import pytest
from PySide6.QtCore import QSettings

from editor.core.app_sources import app_sources
from editor.core.app_starters import create_starter_project
from editor.core.app_widgets import insert_widget
from editor.core.document import load_project, save_json
from editor.core.live_design import content_change, content_delta, style_change
from editor.core.portable_layout import layout_html, export_android


def test_content_and_source_boundaries(tmp_path):
    markup='<rml><head/><body><p id="label">A<span>.</span></p><input id="field"/></body></rml>'
    after=content_change(markup,'#label','text','<B>')
    after=content_change(after,'#field','placeholder','New')
    styled=style_change(after,'#field','color','rgb(32, 48, 90)')
    assert content_delta(markup,styled)==[('label','text','A','<B>'),('field','placeholder',None,'New')]
    assert content_delta(after,markup.replace('input','textarea')) is None
    minimal='<rml><body><p id="label">A</p></body></rml>'
    assert content_delta(minimal,style_change(minimal,'#label','width','40px'))==[]
    with pytest.raises(ValueError):
        content_change(markup,'[data-action="new"]','text','wrong')
    sub=tmp_path/'project'
    sub.mkdir()
    (tmp_path/'outside.js').write_text('function f(){}')
    spec={'layout':'test','scripts':['../outside.js']}
    with pytest.raises(ValueError,match='project source'):
        app_sources(sub,{'portable_app':spec},'test')
    spec.update(scripts=[],icons=['calendar'])
    html=layout_html(markup,'Demo',sub,sources=app_sources(sub,{'portable_app':spec},'test'))
    assert 'NodeAppIcons={"calendar"' in html and 'nodeengine.portable.records' not in html
    for records in (False,True):
        rml=insert_widget(markup,'Editable saved list')[0] if records else markup
        page=layout_html(rml,'Demo',sub)
        archive=tmp_path/'app.zip'
        export_android(archive,page,'Demo','test')
        with ZipFile(archive) as z:
            assert ('app/src/main/java/RecordFiles.java' in z.namelist())==records
            assert ('nodeengine.portable.records' in page)==records


def test_live_saved_widgets(app,tmp_path):
    pytest.importorskip('PySide6.QtWebEngineWidgets')
    from editor.ui.main_window import MainWindow
    path=create_starter_project(tmp_path/'Records','Records','portable')
    manifest,_,scene=load_project(path)
    asset=scene['ui_assets'][0]
    for label in ('Saved preference','Editable saved list','Icon · calendar'):
        asset['rml'],_=insert_widget(asset['rml'],label)
    assert manifest['portable_app']['layout']==asset['id']
    manifest['portable_app']['android']={'package':'app.nodeengine.recordstest'}
    save_json(path,manifest)
    save_json(path.parent/'scenes/main.json',scene)
    w=MainWindow(path,QSettings(str(tmp_path/'options.ini'),QSettings.IniFormat))

    def wait(check, seconds=15):
        deadline=monotonic()+seconds
        while monotonic()<deadline:
            app.processEvents()
            if check():
                return
            sleep(.012)
        pytest.fail('Timed out: '+w.build_output.toPlainText()[-800:])

    try:
        w.open_live_app()
        live=w.live_app
        assert live is not None, w.console.toPlainText()
        wait(lambda:live.loaded)
        def js(code):
            result=[]
            live.page.runJavaScript(code,0,result.append)
            wait(lambda:len(result))
            return result[0]
        wait(lambda:js("document.querySelector('[ne-records] [role=status]')?.textContent")== '0 / 512')
        js("""window.list=document.querySelector('[ne-records]');document.querySelector('[ne-pref]').click();
              list.querySelector('[type=text]').value='First';list.querySelector('form').requestSubmit()""")
        wait(lambda:js("list.querySelector('li')?.textContent.includes('First')"))
        js("""window.editButton=list.querySelector('li button');editButton.click();
              list.querySelector('[type=text]').value='Second';list.querySelector('form').requestSubmit()""")
        wait(lambda:js("list.querySelector('li')?.textContent.includes('Second')"))
        assert js("editButton===list.querySelector('li button')")
        live.refresh(True)
        wait(lambda:live.loaded)
        wait(lambda:js("document.querySelector('[ne-records] li')?.textContent.includes('Second')"))
        assert js("document.querySelector('[ne-pref]').checked && !!document.querySelector('[aria-label=calendar] svg')")
        js("""window.list=document.querySelector('[ne-records]');list.querySelector('li button:last-child').click();
              list.querySelector('[value=Cancel]').click()""")
        assert js("list.querySelectorAll('li').length")==1
        js("""list.querySelector('li button:last-child').click();
              list.querySelector('dialog').dispatchEvent(new Event('close'));
              list.querySelector('[value=Confirm]').click()""")
        wait(lambda:js("list.querySelectorAll('li').length")==0)
        js("""window.restoreRows=rows=>{
                const file=new File([JSON.stringify({format:'NodeEngine.records',version:1,rows})],'backup.json',
                                    {type:'application/json'});
                const data=new DataTransfer();
                data.items.add(file);
                const input=list.querySelector('[type=file]');
                input.files=data.files;
                input.dispatchEvent(new Event('change'));
              };
              restoreRows([{id:'restored',text:'Restored'},{id:'other',text:'Other'}])""")
        wait(lambda:js("list.querySelector('dialog').open"))
        js("list.querySelector('[value=Confirm]').click()")
        wait(lambda:js("list.querySelector('li')?.textContent.includes('Restored')"))
        js("""window.originalRow=list.querySelector('li');
              restoreRows([{id:'other',text:'Other'},{id:'restored',text:'Renamed'}])""")
        wait(lambda:js("list.querySelector('dialog').open"))
        js("list.querySelector('[value=Confirm]').click()")
        wait(lambda:js("list.querySelector('li:last-child')?.textContent.includes('Renamed')"))
        assert js("originalRow===list.querySelector('li:last-child')")
        js("originalRow.querySelector('button').click()")
        assert js("list.querySelector('[type=text]').value")=='Renamed'
        js("""restoreRows([{id:'other',text:'Replacement'},{id:'restored',text:'New label'},
                           {id:'added',text:'<b>Literal</b>'}])""")
        wait(lambda:js("list.querySelector('dialog').open"))
        js("list.querySelector('[value=Confirm]').click()")
        wait(lambda:js("list.querySelectorAll('li').length")==3)
        assert js("""list.querySelector('li').firstChild.data==='Replacement ' &&
                     originalRow===list.querySelector('li:nth-child(2)') &&
                     originalRow.firstChild.data==='New label ' &&
                     list.querySelector('li:last-child').firstChild.data==='<b>Literal</b> '""")
        js("list.querySelector('li:last-child button').click()")
        assert js("list.querySelector('[type=text]').value")=='<b>Literal</b>'
        js("""window.lastButton=list.querySelector('li:last-child button');
              restoreRows([{id:'other',text:'Replacement'},{id:'added',text:'Changed'}])""")
        wait(lambda:js("list.querySelector('dialog').open"))
        js("list.querySelector('[value=Confirm]').click()")
        wait(lambda:js("list.querySelectorAll('li').length")==2)
        assert js("lastButton===list.querySelector('li:last-child button') && !originalRow.isConnected")
        js("lastButton.click()")
        assert js("list.querySelector('[type=text]').value")=='Changed'
        serial=os.environ.get('NODEENGINE_TEST_APP_EMULATOR')
        if serial:
            import re
            from editor.app_build import binary,sdk_home
            assert re.fullmatch(r'emulator-\d+',serial)
            adb=[binary(sdk_home()/'platform-tools','adb'),'-s',serial]
            pkg=manifest['portable_app']['android']['package']
            w.plugins.enable('nodescp')
            service=w.plugins.plugins['nodescp'].instance
            assert serial in service.dispatch('device.list',{})['android']
            assert service.dispatch('app.build',dict(device=serial,revision=service.revision()))['started']
            wait(lambda:service.last_build is not None,120)
            assert service.last_build,w.build_output.toPlainText()
            assert subprocess.check_output([*adb,'shell','pidof',pkg]).strip()
    finally:
        w.close()
