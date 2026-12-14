"""NodeSCP must preserve the snapshot and isolation provided by fresh processes."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from PySide6.QtCore import QObject, QSettings

from editor.core.app_starters import create_starter_project
from editor.core.document import create_project
from editor.core.registry import ROOT
from editor.plugins.replay_worker import ReplayWorker
from editor.ui.main_window import MainWindow
from tests.test_nodescp import until


def test_old_executable_falls_back_once(app, tmp_path):
    owner = QObject(app)
    worker = ReplayWorker(owner)
    marker = tmp_path / 'marker'
    try:
        # Python rejects --worker but accepts the one-shot command.
        for i in (1, 2):
            errors = []
            worker.run(Path(sys.executable), tmp_path,
                       ['-c', "open('marker','a').write('x')"], errors.append, reusable=True)
            until(app, lambda: bool(errors))
            assert errors == [None] and worker.unsupported and worker.process is None
            assert marker.read_text() == 'x' * i
    finally:
        worker.stop()
        owner.deleteLater()


@pytest.fixture
def service(app, tmp_path, monkeypatch):
    host = ROOT / 'build' / ('node_preview.exe' if os.name == 'nt' else 'node_preview')
    if not host.is_file():
        pytest.skip('Requires node_preview')
    window = MainWindow(create_project(tmp_path / 'project', 'Replay'),
                        QSettings(str(tmp_path / 'prefs.ini'), QSettings.IniFormat))
    try:
        window.plugins.enable('nodescp')
        plugin = window.plugins.plugins['nodescp'].instance
        monkeypatch.setattr(window, 'preview_executable', lambda ir: host)
        yield plugin
    finally:
        window.dirty = False
        window.close()


def test_worker_reset_errors_revision_and_shutdown(app, service, monkeypatch):
    replies = []
    monkeypatch.setattr(service, 'reply', lambda *args, **kwargs: replies.append(kwargs))
    worker = service.replay_worker

    def replay(frames, **extra):
        service.run_replay(None, 0, dict(revision=service.revision(), frames=frames, **extra))
        until(app, lambda: bool(replies))
        return replies.pop()

    first = replay(8, graph="start>>sets(score=10)")['result']
    assert first['variables']['score'] == 10 and first['frame'] == 8
    assert worker.process is not None
    pid = worker.process.processId()
    assert pid and worker.idle.isActive()
    second = replay(2)['result']
    assert second['frame'] == 2 and second['variables'].get('score', 0) == 0
    assert worker.process.processId() == pid
    assert 'error' in replay(2, input=[{'bad': True}])
    assert worker.process is None
    assert replay(2)['result'] == second

    revision = service.revision()
    service.run_replay(None, 1, dict(revision=revision, frames=4))
    service.dispatch('edit.apply', dict(revision=revision, operations="start>>sets(score=90)"))
    until(app, lambda: bool(replies))
    assert 'revision' in replies.pop()['error']
    with pytest.raises(ValueError, match='revision'):
        service.run_replay(None, 2, dict(revision=revision, frames=4))
    assert replay(3)['result']['variables']['score'] == 90

    worker.idle.start(1)
    until(app, lambda: worker.process is None)
    service.run_replay(None, 3, dict(revision=service.revision(), frames=10000))
    root = Path(service.replay[1].path())
    service.cancel_replay()
    assert not root.exists() and service.replay is None and worker.process is None
    assert not replies
    assert replay(2)['result']['variables']['score'] == 90
    service.window.plugins.disable('nodescp')
    assert worker.process is None


def test_worker_protocol_rejects_incomplete_request_and_closes_on_eof(service):
    host = service.window.preview_executable(None)
    proc = subprocess.run([host, '--worker'], input=b'[]\n', capture_output=True, timeout=5)
    assert proc.returncode == 0
    greeting, error = proc.stdout.splitlines()
    assert greeting == b'node-preview/1'
    assert '--save-root' in json.loads(error)['message']


def test_worker_project_transition_and_ui_reset(app, service, tmp_path, monkeypatch):
    replies = []
    monkeypatch.setattr(service, 'reply', lambda *args, **kwargs: replies.append(kwargs))

    def replay(ui):
        service.run_replay(None, 0, dict(revision=service.revision(), frames=3, ui=ui))
        until(app, lambda: bool(replies))
        return replies.pop()['result']

    replay([])
    worker = service.replay_worker
    original = worker.process
    path = create_starter_project(tmp_path / 'settings', 'Settings', 'app2d')
    service.window.open_project(path)
    layout = service.window.scene['ui_assets'][0]['id']
    markup = ('<rml><head><style>body {font-family:node-ui;font-size:16px;}'
              '#apply {position:absolute;left:10px;top:10px;width:100px;height:30px;}'
              '</style></head><body><input id="apply" type="button" value="Apply"/>'
              '<input type="text" id="name" value="Ready"/><p id="status">Idle</p></body></rml>')
    service.dispatch('edit.apply', dict(revision=service.revision(), operations=[
        dict(op='ui.put', id=layout, name='Settings', rml=markup),
        dict(op='variable.set', name='clicks', value=0),
        dict(op='graph', code='status>>sets(clicks=1)'),
    ]))
    before = replay([])
    assert worker.process is not original
    current = worker.process
    clicked = replay([dict(frame=0, type='move', x=40, y=20),
                      dict(frame=0, type='button', button=0, down=True),
                      dict(frame=0, type='button', button=0, down=False)])
    assert clicked['variables']['clicks'] == 1 and before['variables']['clicks'] == 0
    assert replay([]) == before and worker.process is current
