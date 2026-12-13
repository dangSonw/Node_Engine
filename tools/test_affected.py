"""Run focused pytest selections for known local edits, with a full-suite fallback."""
import argparse
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]


def affected(paths):
    tests = set()
    for path in paths:
        if path.startswith('editor/ui/'):
            tests.update(ROOT.glob('tests/test_*editor.py'))
            tests.update(ROOT.glob('tests/test_scene*.py'))
            if path == 'editor/ui/creator_library.py':
                tests.add(ROOT / 'tests/test_creator_library.py')
            if path == 'editor/ui/cutscene.py':
                tests.update(ROOT.glob('tests/test_cutscene*.py'))
            for name in ('app_layouts', 'live_design', 'post_processing'):
                tests.add(ROOT / f'tests/test_{name}.py')
        elif path in ('editor/core/exploration.py', 'runtime/src/app.cpp', 'runtime/src/input.cpp'):
            for name in ('walk_input', 'exploration', 'input', 'input_events', 'camera',
                         'world_streaming_native', 'temporal_rendering'):
                tests.add(ROOT / f'tests/test_{name}.py')
        elif path.startswith(('runtime/shaders/', 'runtime/src/display.', 'runtime/include/display.', 'runtime/src/reflections.',
                              'runtime/src/shadow_map.', 'runtime/src/temporal_aa.', 'runtime/src/play_settings.')):
            tests.update(ROOT.glob('tests/test_*gpu.py'))
            tests.update(ROOT.glob('tests/test_temporal*.py'))
            for name in ('landscape', 'lighting', 'water', 'reflections', 'materials', 'camera', 'textures', 'post_processing',
                         'world_streaming_native', 'walk_input', 'exploration'):
                tests.add(ROOT / f'tests/test_{name}.py')
        elif path.startswith('packaging/windows/') or path in ('editor/build_worker.py', 'editor/app_build.py',
                                                               'editor/android_build.py', 'editor/core/android_cache.py',
                                                               'tools/build.py', 'tools/build.ps1'):
            for name in ('build_assets', 'runtime_build', 'app_layouts', 'app_build', 'model_resources', 'installer',
                         'android_incremental'):
                tests.add(ROOT / f'tests/test_{name}.py')
        elif path.startswith('tests/test_') and path.endswith('.py') and (ROOT / path).is_file():
            tests.add(ROOT / path)
        else:
            return []
    if any(not test.is_file() for test in tests):
        return []
    return sorted(test.relative_to(ROOT).as_posix() for test in tests)


def changes():
    for command in (['diff', '--name-only', '-z', 'HEAD'], ['ls-files', '-oz', '--exclude-standard']):
        output = subprocess.check_output(['git', *command], cwd=ROOT)
        yield from filter(None, output.decode('utf8').split('\0'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('paths', nargs='*', type=Path, help='Repository-relative edited paths, default Git changes')
    parser.add_argument('--list', action='store_true', help='Print the selected command without running it')
    args = parser.parse_args()
    files = [path.as_posix() for path in args.paths] or changes()
    selection = affected(files)
    command = [sys.executable, '-m', 'pytest', '-q', *(selection or ['tests'])]
    print(subprocess.list2cmdline(command), flush=True)
    if not args.list:
        sys.exit(subprocess.call(command, cwd=ROOT))
