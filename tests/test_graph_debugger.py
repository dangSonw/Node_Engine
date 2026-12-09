import time
import pytest
from PySide6.QtCore import QSettings
from editor.core.builder import GraphBuilder
from editor.core.document import create_project, save_json
from editor.core.registry import ROOT
from editor.ui.main_window import MainWindow


@pytest.mark.skipif(not (ROOT/'build/node_view.exe').is_file(), reason='Windows GPU preview required')
def test_breakpoint_watch_step_continue_and_stop(app, tmp_path):
    path = create_project(tmp_path/'Debug', 'Debug')
    b = GraphBuilder()
    b.add('start', 'On Game Start')
    b.add('first', 'Set Variable', Name='score', Value=7.)
    b.add('second', 'Set Variable', Name='score', Value=11.)
    b.connect('start','Out','first','In').connect('first','Out','second','In')
    save_json(path.parent/'graphs/gameplay.json', b.graph)
    w = MainWindow(path, QSettings(str(tmp_path/'settings.ini'), QSettings.IniFormat))
    messages = []
    w.runtime.message.connect(messages.append)
    def wait(check):
        deadline = time.monotonic()+16
        while time.monotonic()<deadline:
            app.processEvents()
            if check():
                return
            time.sleep(.01)
        pytest.fail(str(messages[-5:])+w.console.toPlainText()[-500:])
    try:
        w.show()
        w.adapter.focus('first')
        w.actions['Toggle Node Breakpoint'].trigger()
        panel = w.graph_debugger
        panel.watch.setText('score')
        w.play()
        wait(lambda: panel.halted)
        assert [m['node'] for m in messages if m.get('event')=='debug_break'] == ['first']
        panel.debug_step.click()
        wait(lambda: any(m.get('event')=='debug_break' and m.get('node')=='second' for m in messages))
        assert panel.values.topLevelItem(0).text(1) in ('7', '7.0')
        assert panel.history.count() >= 2
        panel.debug_continue.click()
        wait(lambda:w.runtime.state=='running' and not panel.halted)
        w.runtime.send('debug_history')
        wait(lambda:any(m.get('event')=='debug_history' and m['watches'].get('score')==11 for m in messages))
        w.runtime.send('stop')
        wait(lambda:w.runtime.state=='stopped')
        w.runtime.send('play')
        wait(lambda:panel.halted)
        w.runtime.send('stop')
        wait(lambda:not panel.halted and w.runtime.state=='stopped')
    finally:
        w.dirty=False
        w.close()
        wait(lambda:not w.runtime.active)
