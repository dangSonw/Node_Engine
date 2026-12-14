"""Runs outside the GUI process; build output streams through QProcess."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
from time import perf_counter
from .core.registry import ROOT
from .core.toolchain import find_tool
from .core.projects import compile_project
from .core.codegen import generate_adapters, quoted
from .core.native_units import export_desktop
from .core.document import write_text_if_changed
from .core.runtime_build import fingerprint, record
from .core.assets import model_dependencies
from .core.scene import asset_path


def _asset_inventory(root):
    """Collect relative paths and sizes in one walk, without traversing links."""
    if root.is_symlink() or root.resolve() != root or (root.exists() and not root.is_dir()):
        raise RuntimeError('Asset trees must be local directories')
    if not root.exists():
        return {}
    entries = {Path('assets'): None}
    pending = [Path('assets')]
    while pending:
        directory = pending.pop()
        with os.scandir(root.parent / directory) as children:
            for child in children:
                key = directory / child.name
                # Windows supplies attributes and size in the directory listing.
                # Resolve reparse points separately, including directory junctions.
                info = child.stat(follow_symlinks=False)
                reparse = os.name == 'nt' and info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                if child.is_symlink() or (reparse and Path(child.path).resolve() != Path(child.path)):
                    raise RuntimeError('Asset directories cannot contain links')
                if stat.S_ISDIR(info.st_mode):
                    entries[key] = None
                    pending.append(key)
                elif stat.S_ISREG(info.st_mode):
                    entries[key] = info.st_size
                else:
                    raise RuntimeError(f'Asset must be a regular file or directory: {key}')
    return entries


def stage_assets(project_root,destination,scene=None,*,fresh=False):
    """Prepare changed files first and publish the model inventory last."""
    start = perf_counter()
    compared = copied = 0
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
    target = destination / 'assets'
    sources = _asset_inventory(project_root / 'assets')
    copies = _asset_inventory(target)

    def regular(root,relative):
        asset_path(relative)
        path=root/relative
        # The source inventory has already validated each component in assets/.
        if root == project_root and sources.get(Path(relative)) is not None:
            return path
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
    seen_meshes=set()
    for descriptor in [part for doc in documents for part in (doc,*doc.get('prefab_templates',[]))]:
        lod=descriptor.get('features',{}).get('3d',{}).get('lod',{}).get('models',{})
        paths=[entity.get('mesh','') for entity in descriptor.get('entities',[])]
        for mesh in [*paths,*lod.values()]:
            if not mesh or mesh in seen_meshes: continue
            seen_meshes.add(mesh)
            source=regular(project_root,mesh)
            for dependency in model_dependencies(source):
                name=dependency.relative_to(project_root).as_posix()
                regular(project_root,name)
                if not name.startswith('assets/'): extra[name]=dependency
    # Only files recorded by an earlier staging run may be replaced or removed.
    manifest=regular(destination,'.model-assets.json')
    previous=json.loads(manifest.read_text('utf-8')) if manifest.exists() else {}
    if not isinstance(previous,dict): raise RuntimeError('Invalid staged model manifest')
    verified = {}
    for name,digest in previous.items():
        path=regular(destination,name)
        if name.startswith('assets/') or not isinstance(digest,str):
            raise RuntimeError('Invalid staged model manifest')
        if path.is_file():
            compared += path.stat().st_size
            with path.open('rb') as stream:
                verified[name] = hashlib.file_digest(stream, 'sha256').hexdigest()
            if verified[name] != digest:
                raise RuntimeError(f'Staged model was modified; preserve or move it before rebuilding: {name}')
    for name in extra:
        path=regular(destination,name)
        if name=='.model-assets.json' or (path.exists() and name not in previous):
            raise RuntimeError(f'Model resource conflicts with an existing build file: {name}')

    def identical(key):
        nonlocal compared
        if sources[key] != copies.get(key):
            return False
        # Timestamps and sizes can both match after a texture edit.
        with (project_root / key).open('rb') as left, (destination / key).open('rb') as right:
            while chunk := left.read(64 * 1024):
                compared += len(chunk)
                if chunk != right.read(len(chunk)):
                    return False
            return not right.read(1)

    updates = {key: project_root / key for key, size in sources.items()
               if size is not None and not identical(key)}
    obsolete = copies.keys() - sources.keys()
    # A removed directory is moved as a unit, including any removed children.
    removals = {key for key in obsolete if key.parent not in obsolete}
    directories = {key for key, size in sources.items()
                   if size is None and (key not in copies or copies[key] is not None)}
    hashes = {}
    for name, source in extra.items():
        with source.open('rb') as stream:
            hashes[name] = hashlib.file_digest(stream, 'sha256').hexdigest()
        compared += source.stat().st_size
        if hashes[name] != verified.get(name):
            updates[Path(name)] = source
    removals.update(Path(name) for name in verified.keys() - extra.keys())
    changed_manifest = not manifest.exists() or hashes != previous
    if updates or removals or directories or changed_manifest:
        with tempfile.TemporaryDirectory(prefix='.assets-', dir=destination) as temporary:
            ready = Path(temporary) / 'ready'
            ready.mkdir()
            prepared = {}
            for key, source in updates.items():
                staged = ready / key
                staged.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, staged)
                copied += staged.stat().st_size
                if key.as_posix() in hashes:
                    with staged.open('rb') as stream:
                        if hashlib.file_digest(stream, 'sha256').hexdigest() != hashes[key.as_posix()]:
                            raise RuntimeError(f'Model changed during staging: {key}')
                prepared[key] = staged
            if changed_manifest:
                staged = Path(temporary) / 'manifest.json'
                staged.write_text(json.dumps(hashes, sort_keys=True), encoding='utf8')
                prepared[Path(manifest.name)] = staged
            _publish_assets(destination, prepared, directories, removals, Path(temporary) / 'backup')
    stats = dict(compared_bytes=compared, copied_bytes=copied, updated=len(updates), removed=len(removals))
    print(f'Assets {perf_counter()-start:.3f}s: {stats}', flush=True)
    return stats


def _publish_assets(destination, prepared, directories, removals, backup):
    """Rollback completed renames in reverse order if a file is locked or staging is interrupted."""
    saved = {}
    published = []
    created = []
    try:
        for key in sorted(removals | directories | prepared.keys(), key=lambda key: len(key.parts)):
            path = destination / key
            if path.exists():
                old = backup / key
                old.parent.mkdir(parents=True, exist_ok=True)
                path.replace(old)
                saved[path] = old
            if key in directories:
                path.mkdir()
                created.append(path)
        for key, staged in prepared.items():
            path = destination / key
            path.parent.mkdir(parents=True, exist_ok=True)
            staged.replace(path)
            published.append(path)
    except BaseException:
        for path in reversed(published):
            path.unlink(missing_ok=True)
        for path in reversed(created):
            path.rmdir()
        for path, old in reversed(saved.items()):
            old.replace(path)
        raise


def build(project, request):
    started = perf_counter()
    project = Path(project).resolve()
    data = json.loads(Path(request).read_text("utf-8"))
    ir = compile_project(data)
    from .core.game_window import game_window, build_icon
    from .core.project_format import load_manifest
    settings = game_window(data if 'game_window' in data else load_manifest(project))
    generated = project.parent / "generated"
    source, units = export_desktop(ir, generated)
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
    has_c_compiler=cache.exists() and any(line.startswith('CMAKE_C_COMPILER:')
                                        for line in cache.read_text('utf-8').splitlines())
    c_options=[] if has_c_compiler else [f"-DCMAKE_C_COMPILER={compiler.with_name('clang' + compiler.suffix)}"]
    if os.name == 'nt':
        c_options.append(f"-DNODE_ENGINE_GAME_ICON={build_icon(project.parent, settings, generated)}")
    commands = [
        [cmake, "-S", ROOT, "-B", destination, "-G", "Ninja", f"-DCMAKE_MAKE_PROGRAM={ninja}",
         f"-DCMAKE_CXX_COMPILER={compiler}", *c_options,
         f"-DNODE_ENGINE_GENERATED={source}", f"-DNODE_ENGINE_GAME_CONFIG={config_source}", "-DCMAKE_BUILD_TYPE=Release",
         f"-DNODE_ENGINE_GRAPH_UNITS={units}",
         "-DNODE_ENGINE_SDL=ON"],
        [ninja, "-C", destination, "-j", os.environ.get('CMAKE_BUILD_PARALLEL_LEVEL') or '2',
         "node_game", "node_game_view", "node_view", "node_preview"],
    ]
    # Ninja regenerates automatically for CMake source edits. Reconfigure when
    # a selected tool, source path or game icon argument changes.
    configure_key=json.dumps([str(arg) for arg in commands[0] if not str(arg).startswith("-DCMAKE_C_COMPILER=")])
    marker=destination/'.nodeengine-configure.json'
    if (cache.is_file() and (destination/'build.ninja').is_file() and marker.is_file()
            and marker.read_text('utf8')==configure_key):
        commands=commands[1:]
        print("Configure reused (tools, generated paths and options match)", flush=True)
    else:
        print("Configure required (missing output or changed tools, options or generated paths)", flush=True)
    print(f"Graph, fingerprint and tool lookup {perf_counter()-started:.3f}s", flush=True)
    for command in commands:
        phase = perf_counter()
        print(" ".join(map(str, command)), flush=True)
        with subprocess.Popen(list(map(str,command)), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)) as child:
            for line in child.stdout:
                print(line.decode("utf8","replace").rstrip(),flush=True)
            if child.wait(): raise subprocess.CalledProcessError(child.returncode,command)
        label = "Configure" if "-S" in command else "Native build"
        print(f"{label} {perf_counter()-phase:.3f}s", flush=True)
        if "-S" in command: write_text_if_changed(marker,configure_key)
    if hashlib.sha256(hook_source.read_bytes()).hexdigest() != hook_hash:
        raise RuntimeError('Embedded node code changed during build; build again before preview')
    record(destination, native_fingerprint, node_code=hook_hash)
    # Preserve the relative project layout for asset lookup in standalone games.
    stage_assets(project.parent,destination,[p['scene'] for p in ir['scenes'].values()] if 'scenes' in ir else ir['scene'])
    print(f"Build complete: {destination} ({perf_counter()-started:.3f}s)", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", required=True)
    parser.add_argument("--project", required=True)
    args = parser.parse_args()
    build(args.project, args.request)
