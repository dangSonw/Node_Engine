"""Build the Windows preview and a compiled demo using the selected toolchain."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
from time import perf_counter

from editor.core.codegen import generate_adapters
from editor.core.native_units import export_desktop
from editor.core.document import save_json, write_text_if_changed
from editor.core.projects import compile_project, project_snapshot
from editor.core.registry import ROOT
from editor.core.runtime_build import fingerprint, record
from editor.core.toolchain import find_tool


def digest_files(files):
    digest = hashlib.sha256()
    for path in files:
        digest.update(os.fsencode(path) + b'\0')
        with path.open('rb') as stream:
            digest.update(hashlib.file_digest(stream, 'sha256').digest())
    return digest.hexdigest()


def generate(project, generated):
    snapshot = project_snapshot(project)
    sources = [ROOT / 'nodes/registry.yaml', *sorted((ROOT / 'editor/core').rglob('*.py'))]
    inputs = hashlib.sha256(json.dumps(snapshot, ensure_ascii=False).encode()).hexdigest()
    key = [inputs, digest_files(sources)]
    adapters = ROOT / 'runtime/generated/adapters.generated.cpp'
    outputs = [generated / name for name in ('game.generated.cpp', 'node-code.generated.cpp', 'game.ir.json')]
    units = generated / 'native'
    outputs.extend([adapters, units / 'sources.txt'])

    def output_digest():
        return digest_files([*outputs, *sorted(units.glob('*.cpp'))])

    marker = generated / '.engine-graph.json'
    if marker.is_file() and all(path.is_file() for path in outputs):
        if marker.read_bytes() == json.dumps([key, output_digest()]).encode():
            print('Graph reused (scene, graph, registry, compiler and generated content match)')
            return
    print('Generating graph (new or changed inputs or outputs)')
    export_desktop(compile_project(snapshot), generated)
    write_text_if_changed(adapters, generate_adapters())
    write_text_if_changed(marker, json.dumps([key, output_digest()]))


def build(project, directory):
    start = perf_counter()
    generated = project.parent / 'generated'
    generate(project, generated)
    expected = fingerprint()
    graph_end = perf_counter()
    cmake, ninja, compiler = [find_tool(name) for name in ('cmake', 'ninja', 'clang++')]
    cc = compiler.with_name('clang' + compiler.suffix)
    env = dict(os.environ, PATH=str(compiler.parent) + os.pathsep + os.environ.get('PATH', ''))
    flags = ['-G', 'Ninja', f'-DCMAKE_MAKE_PROGRAM={ninja}', f'-DNODE_ENGINE_GENERATED={generated / "game.generated.cpp"}',
             f'-DNODE_ENGINE_GRAPH_UNITS={generated / "native/sources.txt"}',
             '-DNODE_ENGINE_SDL=ON', '-DCMAKE_BUILD_TYPE=Release']
    tools = [[str(path), path.stat().st_mtime_ns, path.stat().st_size] for path in (compiler, cc, cmake, ninja)]
    cache = directory / 'CMakeCache.txt'
    cached = {}
    if cache.is_file():
        for line in cache.read_text('utf8').splitlines():
            if line.startswith(('CMAKE_C_COMPILER:', 'CMAKE_CXX_COMPILER:')):
                cached[line.partition(':')[0]] = Path(line.partition('=')[2])
    compilers = {'CMAKE_C_COMPILER': cc, 'CMAKE_CXX_COMPILER': compiler}
    changed = any(cached[name] != path for name, path in compilers.items() if name in cached)
    marker = directory / '.engine-configure.json'
    try:
        previous = json.loads(marker.read_bytes())
    except (OSError, ValueError):
        previous = {}
    if not isinstance(previous, dict) or not isinstance(previous.get('tools'), list):
        previous = {}
    if (cache.is_file() and (directory / 'build.ninja').is_file()
            and previous == dict(tools=tools, flags=flags, cache=digest_files([cache]))):
        print('Configure reused (toolchain, options and CMake cache match). Ninja checks build inputs.')
    else:
        print('Configuring (new build, toolchain, options or CMake cache changed)', flush=True)
        if changed or (previous and previous['tools'][:2] != tools[:2]):
            # An in-place compiler upgrade can leave identical command lines in Ninja.
            if (directory / 'build.ninja').is_file():
                subprocess.run([ninja, '-C', directory, '-t', 'clean'], check=True, env=env)
            cached.clear()
            flags_for_run = ['--fresh', *flags]
        else:
            flags_for_run = flags.copy()
        # Even changing .exe to .EXE can make CMake discard all other -D options.
        for name, path in compilers.items():
            if name not in cached:
                flags_for_run.append(f'-D{name}={path}')
        subprocess.run([cmake, '-S', ROOT, '-B', directory, *flags_for_run], env=env, check=True)
        save_json(marker, dict(tools=tools, flags=flags, cache=digest_files([cache])))
    configure_end = perf_counter()
    # The configured generator is Ninja. It tracks CMake inputs and performs
    # automatic regeneration even when invoked without the CMake launcher.
    subprocess.run([ninja, '-C', directory, '-j', '2'], env=env, check=True)
    native_end = perf_counter()
    record(directory, expected)
    end = perf_counter()
    print(f'Graph and fingerprint {graph_end-start:.3f}s, tools and configure {configure_end-graph_end:.3f}s, '
          f'native {native_end-configure_end:.3f}s, verification {end-native_end:.3f}s, total {end-start:.3f}s')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, required=True)
    parser.add_argument('--build-directory', type=Path, required=True)
    args = parser.parse_args()
    build(args.project.resolve(), args.build_directory.resolve())
