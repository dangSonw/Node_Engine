"""Runs outside the GUI process; build output streams through QProcess."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from .core.registry import ROOT
from .core.compiler import compile_graph
from .core.projects import compile_project
from .core.codegen import export, generate_adapters
from .core.document import write_text_if_changed
from .core.runtime_build import fingerprint, record
from .core.assets import model_dependencies
from .core.scene import asset_path


def find_tool(name):
    bundled = {"cmake": "cmake-*/bin/cmake.exe", "ninja": "ninja.exe", "clang++": "llvm-mingw-*/bin/clang++.exe"}
    if os.name == "nt" and name in bundled:
        installed = sorted((ROOT / "toolchains").glob(bundled[name]))
        if installed:
            return installed[-1]
    path = shutil.which(name)
    if name == 'cmake' and os.name == 'nt':
        # A moved Python/uv installation can leave a discoverable launcher that
        # can no longer start CMake. The shared runtime cache records its binary.
        cache = ROOT/'build/CMakeCache.txt'
        candidates = [path, Path.home()/'.local/bin/cmake.exe']
        if cache.is_file():
            candidates.extend(line.partition('=')[2] for line in cache.read_text('utf-8').splitlines()
                              if line.startswith('CMAKE_COMMAND:INTERNAL='))
        for candidate in dict.fromkeys(candidates):
            if candidate and Path(candidate).is_file() and Path(candidate).name.lower()=='cmake.exe':
                try:
                    probe=subprocess.run([str(candidate),'--version'],capture_output=True,timeout=5)
                    if probe.returncode==0 and probe.stdout.startswith(b'cmake version'):
                        return Path(candidate)
                except (OSError,subprocess.TimeoutExpired):
                    continue
        raise RuntimeError('Cannot launch CMake. Check the installed CMake executable and PATH.')
    if path:
        return Path(path)
    local = Path.home() / ".local/bin" / (name + (".exe" if os.name == "nt" else ""))
    if local.exists():
        return local
    if name == "clang++" and os.name == "nt":
        candidates = sorted((Path.home() / "AppData/Local/Programs").glob("llvm-mingw-*/bin/clang++.exe"))
        if candidates:
            return candidates[-1]
    raise RuntimeError(f"Required build tool is missing: {name}")


def stage_assets(project_root,destination,scene=None,*,fresh=False):
    """Replace the generated asset copy, including files removed from the source."""
    project_root=Path(project_root).resolve(); destination=Path(destination)
    if fresh:
        # A separate packaging workspace is created exclusively for this export.
        # Never run the replacement path over pre-existing files in that case.
        if destination.is_symlink() or destination.absolute()!=destination.resolve() or not destination.is_dir() or any(destination.iterdir()):
            raise RuntimeError('Fresh asset staging requires an empty local directory')
    elif destination.resolve()!=project_root/'build' or destination.is_symlink():
        raise RuntimeError('Asset staging requires the project build directory')
    target=destination/'assets'
    if target.is_symlink() or target.resolve()!=destination.resolve()/'assets':
        raise RuntimeError('Build assets directory cannot be a link')
    destination=destination.resolve()
    def regular(root,relative):
        asset_path(relative)
        path=root/relative
        for part in (path,*path.parents):
            if part==root: break
            if part.is_symlink() or part.resolve()!=part:
                raise RuntimeError(f'Staged resource cannot be a link: {relative}')
        if path.exists() and not path.is_file():
            raise RuntimeError(f'Staged resource must be a file: {relative}')
        return path
    extra={}
    scene=scene or {}
    documents=scene if isinstance(scene,list) else [scene]
    for descriptor in [part for doc in documents for part in (doc,*doc.get('prefab_templates',[]))]:
        for entity in descriptor.get('entities',[]):
            mesh=entity.get('mesh','')
            if not mesh: continue
            source=regular(project_root,mesh)
            for dependency in model_dependencies(source):
                name=dependency.relative_to(project_root).as_posix()
                regular(project_root,name)
                if not name.startswith('assets/'): extra[name]=dependency
    # Only files recorded by an earlier staging run may be replaced or removed.
    manifest=regular(destination,'.model-assets.json')
    previous=json.loads(manifest.read_text('utf-8')) if manifest.exists() else {}
    if not isinstance(previous,dict): raise RuntimeError('Invalid staged model manifest')
    for name,digest in previous.items():
        path=regular(destination,name)
        if name.startswith('assets/') or not isinstance(digest,str):
            raise RuntimeError('Invalid staged model manifest')
        if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
            raise RuntimeError(f'Staged model was modified; preserve or move it before rebuilding: {name}')
    for name in extra:
        path=regular(destination,name)
        if name=='.model-assets.json' or (path.exists() and name not in previous):
            raise RuntimeError(f'Model resource conflicts with an existing build file: {name}')
    with tempfile.TemporaryDirectory(prefix='.assets-',dir=destination) as temporary:
        prepared=Path(temporary)/'assets'; source=project_root/'assets'
        if source.is_symlink() or source.resolve()!=source:
            raise RuntimeError('Source assets directory cannot be a link')
        if source.is_dir():
            for entry in source.rglob('*'):
                if entry.is_symlink() or entry.resolve()!=entry:
                    raise RuntimeError('Source assets cannot contain links')
            shutil.copytree(source,prepared)
        staged=Path(temporary)/'models'; hashes={}
        for name,source in extra.items():
            copied=staged/name; copied.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(source,copied)
            hashes[name]=hashlib.sha256(copied.read_bytes()).hexdigest()
        manifest_copy=Path(temporary)/'manifest.json'
        manifest_copy.write_text(json.dumps(hashes,sort_keys=True),encoding='utf-8')
        if target.exists(): shutil.rmtree(target)
        if prepared.exists(): prepared.replace(target)
        for name in previous.keys()-extra.keys():
            regular(destination,name).unlink(missing_ok=True)
        for name in extra:
            path=regular(destination,name); path.parent.mkdir(parents=True,exist_ok=True)
            (staged/name).replace(path)
        manifest_copy.replace(manifest)


def build(project, request):
    project = Path(project).resolve()
    data = json.loads(Path(request).read_text("utf-8"))
    ir = compile_project(data)
    from .core.game_window import game_window, build_icon
    from .core.project_format import load_manifest
    settings = game_window(data if 'game_window' in data else load_manifest(project))
    generated = project.parent / "generated"
    source = export(ir, generated)
    from .core.codegen import quoted
    config_source = generated/'game-window.generated.cpp'
    encoded = quoted(json.dumps(settings,ensure_ascii=False,separators=(',',':')))
    write_text_if_changed(config_source, '#include "values.hpp"\nrt::Json GameWindowSettings() { return rt::Json::parse('+encoded+'); }\n')
    hook_source = generated / 'node-code.generated.cpp'
    hook_hash = hashlib.sha256(hook_source.read_bytes()).hexdigest()
    write_text_if_changed(ROOT / "runtime/generated/adapters.generated.cpp", generate_adapters())
    native_fingerprint = fingerprint()
    destination = project.parent / "build"
    cmake, ninja, compiler = [find_tool(n) for n in ("cmake", "ninja", "clang++")]
    env = os.environ.copy()
    env["PATH"] = str(compiler.parent) + os.pathsep + env.get("PATH", "")
    # Existing SDL/fastgltf builds already selected a C compiler. Overriding it
    # causes CMake to discard the cache (including the supplied Ninja path).
    cache=destination/'CMakeCache.txt'
    has_c_compiler=cache.exists() and any(line.startswith('CMAKE_C_COMPILER:FILEPATH=')
                                        for line in cache.read_text('utf-8').splitlines())
    c_options=[] if has_c_compiler else [f"-DCMAKE_C_COMPILER={compiler.with_name('clang' + compiler.suffix)}"]
    if os.name == 'nt':
        c_options.append(f"-DNODE_ENGINE_GAME_ICON={build_icon(project.parent, settings, generated)}")
    commands = [
        [cmake, "-S", ROOT, "-B", destination, "-G", "Ninja", f"-DCMAKE_MAKE_PROGRAM={ninja}",
         f"-DCMAKE_CXX_COMPILER={compiler}", *c_options,
         f"-DNODE_ENGINE_GENERATED={source}", f"-DNODE_ENGINE_GAME_CONFIG={config_source}", "-DCMAKE_BUILD_TYPE=Release",
         "-DNODE_ENGINE_SDL=ON"],
        [cmake, "--build", destination, "--parallel", "2"],
    ]
    for command in commands:
        print(" ".join(map(str, command)), flush=True)
        subprocess.run(list(map(str, command)), env=env, check=True)
    if hashlib.sha256(hook_source.read_bytes()).hexdigest() != hook_hash:
        raise RuntimeError('Embedded node code changed during build; build again before preview')
    record(destination, native_fingerprint, node_code=hook_hash)
    # Preserve the relative project layout for asset lookup in standalone games.
    stage_assets(project.parent,destination,[p['scene'] for p in ir['scenes'].values()] if 'scenes' in ir else ir['scene'])
    print(f"Build complete: {destination}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", required=True)
    parser.add_argument("--project", required=True)
    args = parser.parse_args()
    build(args.project, args.request)
