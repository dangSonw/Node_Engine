"""Find the native build tools shared by the editor and its verification programs."""
import os
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[2]


def find_tool(name):
    patterns = {"cmake":"cmake-*/bin/cmake.exe", "ninja":"ninja.exe", "clang++":"llvm-mingw-*/bin/clang++.exe"}
    candidates = []
    if os.name == 'nt' and name in patterns:
        candidates.extend(sorted((ROOT/'toolchains').glob(patterns[name]), reverse=True))
    if located := shutil.which(name):
        candidates.append(Path(located))
    candidates.append(Path.home()/'.local/bin'/(name+('.exe' if os.name=='nt' else '')))
    if os.name == 'nt' and name=='clang++':
        candidates.extend(sorted((Path.home()/'AppData/Local/Programs').glob(patterns[name]),reverse=True))
    if name=='cmake':
        executable='cmake.exe' if os.name=='nt' else 'cmake'
        candidates.extend(Path(entry.strip('"'))/executable for entry in os.get_exec_path() if entry)
    if os.name == 'nt' and name=='cmake':
        if prefix := os.environ.get('ProgramFiles'):
            candidates.append(Path(prefix)/'CMake/bin/cmake.exe')
        cache = ROOT/'build/CMakeCache.txt'
        try:
            lines = cache.read_text('utf8').splitlines()
        except (OSError, UnicodeError):
            lines = ()
        for line in lines:
            if line.startswith('CMAKE_COMMAND:INTERNAL='):
                cached = Path(line.partition('=')[2])
                if cached.is_absolute() and cached.name.lower() == 'cmake.exe':
                    candidates.append(cached)
    for candidate in dict.fromkeys(candidates):
        if not candidate.is_file():
            continue
        if name=='cmake':
            try:
                probe=subprocess.run([str(candidate),'--version'],capture_output=True,timeout=5,
                                     creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            except (OSError,subprocess.TimeoutExpired):
                continue
            if probe.returncode or not probe.stdout.startswith(b'cmake version'):
                continue
        return candidate
    raise RuntimeError(f'Required build tool is missing or cannot start: {name}')
