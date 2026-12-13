"""One exclusive native test build per active pytest worker."""
from collections import Counter
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
from time import perf_counter

import pytest

from editor.core.codegen import generate_adapters
from editor.core.document import write_text_if_changed
from editor.core.registry import ROOT
from editor.core.toolchain import find_tool


@contextmanager
def build_directory(factory, config):
    if config.getoption('--clean-native'):
        yield factory.mktemp('native')
        return
    path = os.environ.get('NODE_ENGINE_NATIVE_TEST_BUILD')
    worker = os.environ.get('PYTEST_XDIST_WORKER', 'main')
    build = Path(path).resolve() if path else ROOT / '.cache/native-tests' / worker
    if path and worker != 'main':
        build = build / worker
    build.mkdir(parents=True, exist_ok=True)
    # OS locks disappear on exit, including an interrupted run. Competing local
    # sessions use a private build instead of writing another process's graph.
    with (build / '.pytest-native.lock').open('a+b') as lock:
        lock.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            build = factory.mktemp('native')
        yield build


def record_ninja_times(previous, current, timings, objects):
    # Ninja can rewrite the log in a different order before appending new work.
    if current.startswith(previous):
        lines = current[len(previous):].splitlines()
    else:
        retained = set(previous.splitlines())
        lines = []
        for line in current.splitlines():
            if line in retained:
                retained.remove(line)  # Compaction keeps one row per output.
            else:
                lines.append(line)

    # A single command can emit both a DLL and its import library.
    edges = set()
    for line in lines:
        fields = line.decode('utf8', 'replace').split('\t')
        if len(fields) < 5 or not fields[0].isdigit() or not fields[1].isdigit():
            continue
        start, end, _, name, command = fields[:5]
        name = name.replace('\\', '/')
        if name.endswith(('.o', '.obj', '.pch', '.gch')):
            phase = 'compile'
            if name.startswith('_') or '/deps/' in name:
                objects[name] += 1
        elif name.endswith(('.exe', '.dll', '.a', '.so', '.lib')) or name in ('node_game', 'node_preview'):
            phase = 'link'
        else:
            continue
        edge = start, end, command
        if edge not in edges:
            timings[phase] += (int(end) - int(start)) / 1000
            edges.add(edge)


@contextmanager
def native_build(factory, config):
    try:
        cmake, ninja, compiler = [find_tool(name) for name in ('cmake', 'ninja', 'clang++')]
    except RuntimeError as error:
        pytest.skip(str(error))
    env = dict(os.environ, PATH=str(compiler.parent) + os.pathsep + os.environ.get('PATH', ''))
    timings = Counter()
    objects = Counter()

    def checked(phase, args):
        start = perf_counter()
        result = subprocess.run(args, env=env, text=True, encoding='utf8', capture_output=True, timeout=1800)
        timings[phase] += perf_counter() - start
        assert result.returncode == 0, result.stdout + result.stderr

    with build_directory(factory, config) as build:
        generated = build / 'generated'
        write_text_if_changed(ROOT / 'runtime/generated/adapters.generated.cpp', generate_adapters())

        def run(inputs, frames, extra):
            for name in ('game.generated.cpp', 'node-code.generated.cpp'):
                write_text_if_changed(generated / name, (inputs / name).read_text('utf8'))
            if 'configure' not in timings:
                cc = compiler.with_name('clang' + compiler.suffix)
                checked('configure', [cmake, '-S', ROOT, '-B', build, '-G', 'Ninja',
                                      f'-DCMAKE_MAKE_PROGRAM={ninja}', f'-DCMAKE_CXX_COMPILER={compiler}',
                                      f'-DCMAKE_C_COMPILER={cc}', '-DNODE_ENGINE_SDL=OFF',
                                      '-DCMAKE_BUILD_TYPE=Release',
                                      f'-DNODE_ENGINE_GENERATED={generated / "game.generated.cpp"}'])
            log = build / '.ninja_log'
            previous = log.read_bytes() if log.is_file() else b''
            checked('build', [cmake, '--build', build, '--target', 'node_preview', 'node_game', '--parallel', '2'])
            record_ninja_times(previous, log.read_bytes(), timings, objects)
            suffix = '.exe' if os.name == 'nt' else ''

            def launch(name, *args):
                return subprocess.run([str(build / (name + suffix)), *args, '--frames', str(frames), *extra],
                                      env=env, capture_output=True, text=True, encoding='utf8', timeout=20)
            start = perf_counter()
            preview = launch('node_preview', '--ir', str(inputs / 'game.ir.json'))
            game = launch('node_game')
            timings['execution'] += perf_counter() - start
            return preview, game

        yield run
        reporter = config.pluginmanager.get_plugin('terminalreporter')
        if reporter:
            reporter.write_line(
                f"\nNative {build}: configure {timings['configure']:.2f}s, build {timings['build']:.2f}s "
                f"(Ninja task totals: compile {timings['compile']:.2f}s, link {timings['link']:.2f}s), "
                f"host execution {timings['execution']:.2f}s, dependency objects {len(objects)}, "
                f"duplicate builds {sum(objects.values()) - len(objects)}")
