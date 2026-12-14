"""Incremental and standalone graph code generation must agree on dependencies."""
from copy import deepcopy
import json

from editor.core.codegen import quoted, export_runtime
from editor.core.compiler import compile_graph
from editor.core.native_units import export_desktop
from tests.test_functions import action_function, double_function, graph, node, link


def test_incremental_edits_do_not_touch_callers_or_other_scenes(tmp_path):
    double = double_function()
    action = action_function(double)
    g = graph([node('start', 1001), node('call', action['id'], Number=8)],
              [link('start', 'Out', 'call', 'In')], [double, action])
    program = compile_graph(g)
    ir = dict(version=1, entry_scene='main', scenes={'main': program, 'other': deepcopy(program)})
    source, manifest = export_desktop(ir, tmp_path)
    native = manifest.parent
    files = [native / name for name in manifest.read_text('utf8').splitlines()]
    assert len(files) == 10
    assert all(file.read_text('utf8') in source.read_text('utf8') for file in files)
    before = {file: file.stat().st_mtime_ns for file in [source, manifest, *files]}
    export_desktop(ir, tmp_path)
    assert all(file.stat().st_mtime_ns == stamp for file, stamp in before.items())
    g['functions'][0]['graph']['nodes'][1]['values']['B'] = 3
    ir['scenes']['main'] = compile_graph(g)
    export_desktop(ir, tmp_path)
    changed = [file.name for file in files if file.stat().st_mtime_ns != before[file]]
    assert len(changed) == 2 and 'program_data.cpp' in changed
    assert any(name.endswith(f"_function_{double['id']}.cpp") for name in changed)
    assert manifest.stat().st_mtime_ns == before[manifest]
    del ir['scenes']['other']
    export_desktop(ir, tmp_path)
    assert len(manifest.read_text('utf8').splitlines()) == 6
    assert json.loads((tmp_path / 'game.ir.json').read_bytes()) == ir


def test_ir_runtime_export_avoids_native_source(tmp_path):
    ir = compile_graph(graph([]))
    export_runtime(ir, tmp_path)
    assert {p.name for p in tmp_path.iterdir()} == {'game.ir.json', 'node-code.generated.cpp'}
    assert quoted('Việt\x007"\\\n\x7f') == r'"Việt\0007\"\\\012\177"'
