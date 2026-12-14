"""Library import must use the ordinary editor and native execution paths."""
import json
import subprocess
from copy import deepcopy

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from editor.core.builder import GraphBuilder
from editor.core.document import create_project, default_scene, save_json
from editor.core.registry import ROOT
from editor.core.script_library import import_library
from editor.core.ui import new_asset
from editor.ui.main_window import MainWindow

MOTION = ROOT / 'examples/formulas/motion.js'


def test_named_module_import(tmp_path):
    helper = tmp_path/'smooth.mjs'
    helper.write_text('export const OFFSET = -2; export const shift = x => x + OFFSET;')
    entry = tmp_path/'main.js'
    entry.write_text("import {shift as adjust} from './smooth.mjs'; export const moved = t => adjust(t);")
    definitions = import_library(entry)
    assert [f['name'] for f in definitions] == ['main.smooth.shift', 'main.moved']
    assert definitions[1]['graph']['nodes'][2]['type'] == definitions[0]['id']
    GraphBuilder(functions=definitions).compile()
    helper.write_text("import {moved} from './main.js'; export const shift = x => moved(x);")
    with pytest.raises(ValueError, match='Circular'):
        import_library(entry)


def test_import_undo_save_reopen(app, tmp_path, monkeypatch):
    path = create_project(tmp_path / 'scene', 'Scene')
    window = MainWindow(path, settings=QSettings(str(tmp_path/'settings.ini'), QSettings.IniFormat))
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *a: (str(MOTION), ''))
    monkeypatch.setattr(QInputDialog, 'getText', lambda *a, **kw: ('motion', True))
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.Yes)
    errors = []
    monkeypatch.setattr(QMessageBox, 'warning', lambda *a: errors.append(a[-1]))
    window.actions['Import Script Library…'].trigger()
    assert not errors
    definitions = window.adapter.functions
    assert len(definitions) == 5
    stack = window.adapter.graph.undo_stack()
    stack.undo()
    assert not window.adapter.functions
    stack.redo()
    assert window.adapter.functions == definitions
    assert window.save_project()
    window.open_project(path)
    assert window.adapter.functions == definitions
    assert import_library(MOTION, definitions) == definitions
    window.close()


def test_reimport_retains_ids_and_rejects_manual_edits(tmp_path):
    source = tmp_path / 'curves.mjs'
    source.write_text('export const square = t => t*t;')
    lib = import_library(source)
    source.write_text('export const square = t => t**2;')
    updated = import_library(source, lib)
    assert updated[0]['id'] == lib[0]['id']
    assert updated != lib
    edited = deepcopy(updated)
    edited[0]['graph']['nodes'][0]['position'] = [1, 2]
    with pytest.raises(ValueError, match='edited'):
        import_library(source, edited)
    source.write_text('export const square = other => other**2;')
    with pytest.raises(ValueError, match='signature'):
        import_library(source, updated)


@pytest.mark.parametrize('extension, source', [
    ('js', 'export const run = t => document.getElementById(t);'),
    ('js', 'export async function f(t) {return t;}'),
    ('js', 'const f = x => f(x);'),
    ('js', 'function test(t){while(t){} return 0;}'),
    ('py', 'import os\ndef f(t): return t'),
    ('py', 'def f(t): return f(t)'),
    ('py', 'def f(t): return t if t else 0'),
    ('py', 'def f(t): return t % 2'),
])
def test_reject_unsupported_code(tmp_path, extension, source):
    file = tmp_path / ('bad.' + extension)
    file.write_text(source)
    with pytest.raises(ValueError):
        import_library(file)


@pytest.mark.skipif(not (ROOT/'build/node_preview.exe').is_file(), reason='Native preview required')
def test_native_script_results_drive_hud(tmp_path):
    source = tmp_path / 'curves.py'
    source.write_text('import math\ndef wave(t: float):\n    return math.cos(t * math.pi)\n')
    definitions = import_library(source, import_library(MOTION))
    graph = GraphBuilder(functions=definitions)
    graph.add('start', 'On Game Start')
    graph.add('fade', 'motion.fade', t=0.25)
    graph.add('wave', 'curves.wave', t=1.)
    graph.add('sum', 'Add')
    graph.add('score', 'Set Variable', Name='score')
    graph.add('create', 'Create Widget', Template='hud')
    graph.add('read', 'Get Widget Text', Element='score')
    graph.add('copy', 'Set String Variable', Name='label')
    graph.connect('fade', 'Result', 'sum', 'A').connect('wave', 'Result', 'sum', 'B')
    graph.connect('sum', 'Value', 'score', 'Value').connect('read', 'Value', 'copy', 'Value')
    graph.connect('start', 'Out', 'score', 'In').connect('score', 'Out', 'create', 'In')
    graph.connect('create', 'Out', 'copy', 'In')
    scene = default_scene()
    scene['variables']['score'] = 0.
    markup = ('<rml><head><style>body {font-family:node-ui;}</style></head>'
              '<body><p id="score" ne-bind-text="score"/></body></rml>')
    scene['ui_assets'] = [dict(new_asset(rml=markup), id='hud')]
    ir = graph.compile(scene)
    assert 'source_import' not in json.dumps(ir)
    assert 'bindings' not in scene['ui_assets'][0]
    save_json(tmp_path/'game.ir.json', ir)
    result = subprocess.run([ROOT/'build/node_preview.exe', '--ir', tmp_path/'game.ir.json',
                             '--frames', '2'], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    variables = json.loads(result.stdout)['variables']
    assert variables['score'] == -0.84375
    assert variables['label']['value'] == '-0.84375'
