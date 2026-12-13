"""Exercise the real SDL keyboard path without redirecting input from the desktop."""
import ctypes
from ctypes import wintypes
import json
import math
import os
from pathlib import Path
import queue
import subprocess
import threading
import time

import pytest

from editor.core.codegen import export
from editor.core.projects import compile_project, project_snapshot
from editor.core.registry import ROOT


@pytest.mark.skipif(os.name != 'nt' or not (ROOT/'build/node_view.exe').exists(),
                    reason='Requires the Windows SDL preview')
def test_walk_after_menu_and_unmapped_key(tmp_path, monkeypatch):
    project = ROOT/'examples/Willowmere'
    export(compile_project(project_snapshot(project/'Willowmere.nen')), tmp_path)
    verify_walk([ROOT/'build/node_view.exe', '--ir', tmp_path/'game.ir.json',
                 '--project-root', project], monkeypatch)


def verify_walk(command, monkeypatch):
    user = ctypes.windll.user32
    post = user.PostMessageW
    post.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    monkeypatch.setenv('SDL_WINDOW_ACTIVATE_WHEN_SHOWN', '0')
    monkeypatch.setenv('SDL_VIDEO_WINDOW_POS', '-2500,-2500')
    monkeypatch.setenv('SDL_AUDIO_DRIVER', 'dummy')
    messages = queue.Queue()
    process = subprocess.Popen([*command, '--trace-walk'], cwd=Path(command[0]).parent,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, encoding='utf-8')

    def read():
        for line in process.stdout:
            if line.startswith('{'):
                messages.put(json.loads(line))
        messages.put(None)

    def wait_for(event, **fields):
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            message = messages.get(timeout=max(.1, deadline - time.monotonic()))
            assert message and message['event'] != 'node_error', message
            if message['event'] == event and all(message.get(k) == v for k, v in fields.items()):
                return message
        raise AssertionError((event, fields))

    def key(code, down):
        scan = user.MapVirtualKeyW(code, 0)
        flags = 1 | (scan << 16)
        if not down:
            flags |= 0xc0000000
        assert post(hwnd, 0x100 if down else 0x101, code, flags)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    try:
        hwnd = wait_for('window_handle')['handle']
        start = wait_for('walk_input', stage='start')
        key(ord('W'), True)
        first = wait_for('walk_input', stage='update', walk=-1, pressed=True)
        # Keypad 0 is a valid SDL key outside the graph button vocabulary.
        key(0x60, True)
        key(0x60, False)
        key(ord('W'), False)
        wait_for('walk_input', stage='update', released=True, walk=0)
        assert math.dist(first['camera'], start['camera']) > 0
        for opened in (True, False):
            key(0x09, True)
            key(0x09, False)
            wait_for('walk_input', stage='settings', settings=opened)
        key(ord('W'), True)
        second = wait_for('walk_input', stage='update', walk=-1, pressed=True)
        key(ord('W'), False)
        wait_for('walk_input', stage='update', released=True, walk=0)
        assert math.dist(second['camera'], first['camera']) > 0
        assert post(hwnd, 0x10, 0, 0)
        assert process.wait(timeout=20) == 0
        return start, first, second
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)
        reader.join(timeout=2)
        process.stdout.close()
