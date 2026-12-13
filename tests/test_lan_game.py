"""Native SDL processes exchange graph values over real loopback UDP."""
import os
from pathlib import Path
import socket
import subprocess
import time
import uuid

import pytest

from editor.core.builder import GraphBuilder
from editor.core.data_types import declaration
from editor.core.document import default_scene, save_json
from editor.core.registry import ROOT
from editor.services import RuntimeClient


VIEWER = Path(os.environ.get('NODE_ENGINE_LAN_VIEWER', ROOT / 'build/node_view.exe')).resolve()
pytestmark = pytest.mark.skipif(not VIEWER.is_file(), reason='Requires a native SDL viewer')


def game_graph(key, value, remote_key):
    scene = default_scene()
    scene['variables'] = {'received': declaration('string', '')}
    graph = GraphBuilder()
    graph.add('start', 'On Game Start')
    graph.add('publish', 'Publish Replicated Value', Key=key, Value=value)
    graph.add('local', 'Publish Replicated Value', Key='private', Value='local-only')
    graph.connect('start', 'Out', 'publish', 'In').connect('publish', 'Out', 'local', 'In')
    graph.add('update', 'On Update')
    graph.add('read', 'Get Replicated Value', Key=remote_key)
    graph.add('store', 'Set String Variable', Name='received')
    graph.connect('update', 'Out', 'store', 'In').connect('read', 'Value', 'store', 'Value')
    return graph.compile(scene)


@pytest.fixture
def lan(app, tmp_path):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(('127.0.0.1', 0))
        endpoint = f'127.0.0.1:{probe.getsockname()[1]}'
    errors = []
    sessions = []
    states = {}

    def wait(check):
        deadline = time.monotonic() + 15
        while not check():
            app.processEvents()
            assert time.monotonic() < deadline, (errors, states)
            time.sleep(.01)

    def launch(role, program):
        runtime = RuntimeClient()
        sessions.append(runtime)
        runtime.log.connect(errors.append)

        def message(event):
            if event['event'] == 'snapshot':
                states[runtime] = event['state']
            elif event['event'] == 'node_error':
                errors.append(event)

        runtime.message.connect(message)
        ir = tmp_path / f'{role}-{len(sessions)}.json'
        save_json(ir, program)
        assert runtime.server.listen('node-engine-test-' + uuid.uuid4().hex)
        runtime.process.start(str(VIEWER), [
            '--ir', str(ir), '--project-root', str(tmp_path), '--socket', runtime.server.fullServerName(),
            f'--{role}-game', endpoint,
        ])
        wait(lambda: runtime.ready)
        runtime.send('render_preferences', play_fps=30)
        runtime.send('play')
        return runtime

    def observe(runtime, expected):
        states.pop(runtime, None)

        def check():
            if runtime in states and states[runtime]['variables']['received']['value'] == expected:
                return True
            runtime.send('snapshot')
            return False

        wait(check)
        return states[runtime]['replication']

    yield launch, observe, wait

    for runtime in sessions:
        runtime.shutdown()
    wait(lambda: all(not runtime.active for runtime in sessions))
    assert not errors


def test_lan_native_join_timeout_and_reconnect(lan):
    launch, observe, wait = lan
    join = launch('join', game_graph('input/move', 'trái', 'state/score'))
    host = launch('host', game_graph('state/score', '42', 'peer/1/input/move'))
    server = observe(host, 'trái')
    client = observe(join, '42')
    assert server['authority'] == 'server' and client['authority'] == 'owner'
    assert server['values']['peer/1/connected'] == client['values']['net/slot'] == '1'
    assert 'peer/1/input/private' not in server['values']
    assert 'state/private' not in client['values']
    assert server['revision'] == client['revision'] == 3

    join.send('pause')
    expired = observe(host, '')
    assert expired['revision'] == 4
    assert not any(k.startswith('peer/') for k in expired['values'])
    join.send('play')
    assert observe(host, 'trái')['revision'] == 5
    host.shutdown()
    wait(lambda: not host.active)
    lost = observe(join, '')
    assert 'net/slot' not in lost['values'] and 'state/score' not in lost['values']
    restarted = launch('host', game_graph('state/score', '73', 'peer/1/input/move'))
    assert observe(join, '73')['values']['net/slot'] == '1'
    assert observe(restarted, 'trái')['values']['peer/1/connected'] == '1'


def test_lan_reuse_expired_slot_preserves_other_player(lan):
    launch, observe, wait = lan
    host = launch('host', game_graph('state/score', '42', 'peer/1/input/move'))
    first = launch('join', game_graph('input/move', 'left', 'state/score'))
    assert observe(first, '42')['values']['net/slot'] == '1'
    second = launch('join', game_graph('input/move', 'right', 'state/score'))
    steady = observe(second, '42')
    assert steady['values']['net/slot'] == '2'
    together = observe(host, 'left')
    assert together['values']['peer/2/input/move'] == 'right'

    first.shutdown()
    wait(lambda: not first.active)
    expired = observe(host, '')
    assert not any(k.startswith('peer/1/') for k in expired['values'])
    assert expired['values']['peer/2/input/move'] == 'right'
    assert expired['revision'] == together['revision'] + 1

    replacement = launch('join', game_graph('input/move', 'up', 'state/score'))
    assert observe(replacement, '42')['values']['net/slot'] == '1'
    rejoined = observe(host, 'up')
    assert rejoined['values']['peer/2/input/move'] == 'right'
    assert rejoined['revision'] == expired['revision'] + 1
    assert observe(second, '42') == steady


def test_lan_rejects_invalid_endpoints():
    for endpoint in ('localhost:7777', '127.0.0.1:0', '127.0.0.1:65536', '127.0.0.1:4x', '0.0.0.0:77'):
        run = subprocess.run([VIEWER, '--join-game', endpoint], capture_output=True, timeout=10)
        assert run.returncode and b'IPv4:port' in run.stderr
