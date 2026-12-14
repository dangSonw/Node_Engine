"""Prepare an installer from a validated Windows checkout and a fresh staging directory."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from time import perf_counter
import urllib.request
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PYTHON_URL = "https://www.python.org/ftp/python/3.13.17/python-3.13.17-embed-amd64.zip"
PYTHON_SHA256 = "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38"

# Source and headers used by the Windows build. Keep upstream copyright notices.
SDK = {
    "ozz-animation-0.17.0": ["build-utils", "include", "src"],
    "JoltPhysics-5.6.0": ["Build", "Jolt"],
    "glm-1.0.1": ["glm", "cmake"],
    "fastgltf-0.9.1": ["cmake", "deps/simdjson", "include", "src"],
    "freetype-2.15.0": ["builds", "src", "include", "docs/FTL.TXT", "modules.cfg"],
    "RmlUi-6.3": ["CMake", "Source", "Include", "Backends", "Samples/CMakeLists.txt",
                  "Samples/assets/LICENSE.txt", "Samples/assets/RobotoMono-Regular.ttf"],
    "SDL3-source-3.4.18": ["SDL3-3.4.18/" + part for part in (
        "src", "cmake", "build-scripts", "include", "android-project/app/src/main/java",
        "CMakeLists.txt", "LICENSE.txt", "CREDITS.md", "REVISION.txt", ".git-hash")],
    "SDL3_image-3.4.8": ["cmake", "x86_64-w64-mingw32"],
    "SDL3_mixer-3.2.4": ["cmake", "x86_64-w64-mingw32"],
    "SDL3-3.4.18": ["cmake", "x86_64-w64-mingw32"],
    "flecs-4.1.6": [], "include": ["nlohmann"],
    "imgui-1.93.1": ["backends"], "ImGuizmo-5b473bc": ["src"],
    "recastnavigation-1.6.0": ["Recast", "Detour", "DetourCrowd"],
}
IGNORE = shutil.ignore_patterns(".git", ".github", "__pycache__", "*.pyc", "*.lock", "libexec")

def copy(source, target):
    if source.is_dir():
        shutil.copytree(source, target, dirs_exist_ok=True, ignore=IGNORE)
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)

def stage_manifold_libraries(stage, output):
    # Setup extracts wheels as ZIP files. Wheel installers also move platlib
    # payloads beside the extension. Include those DLLs in Setup's file list.
    wheels = json.loads((HERE / "wheels.json").read_text("utf-8"))
    package = next(p for p in wheels if p["name"] == "manifold3d")
    archive = output / "downloads" / Path(package["filename"]).with_suffix(".zip")
    if not archive.is_file():
        archive.parent.mkdir(exist_ok=True)
        urllib.request.urlretrieve(package["url"], archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != package["sha256"]:
        raise ValueError("Unexpected hash for the manifold3d wheel")
    with ZipFile(archive) as wheel:
        for name in wheel.namelist():
            path = Path(name)
            if len(path.parts) == 3 and path.parts[1] == "platlib" and path.suffix.lower() == ".dll":
                target = stage / "python/Lib/site-packages" / path.name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(wheel.read(name))

def file_hash(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def sdk_sources():
    """Mirror the copy recipe, including explicitly selected hidden files."""
    selected = set()
    for library, parts in SDK.items():
        source = ROOT / "deps" / library
        files = [f for f in source.iterdir() if f.is_file() and not f.name.startswith(".")]
        for path in files + [source / part for part in parts]:
            if not path.is_dir():
                selected.add(path)
                continue
            for directory, dirs, names in os.walk(path, onerror=raise_walk_error):
                ignored = IGNORE(directory, dirs + names)
                dirs[:] = [name for name in dirs if name not in ignored]
                selected.update(Path(directory, name) for name in names if name not in ignored)
    return sorted(selected)


def raise_walk_error(error):
    raise error


def sdk(stage, output):
    start = perf_counter()
    archive = output / "NodeEngine-2.0.0-native-deps.zip"
    stamp = output / ".native-deps.json"
    files = sdk_sources()
    inputs = {path.relative_to(ROOT).as_posix(): file_hash(path) for path in files}
    recipe = [file_hash(Path(__file__)), file_hash(HERE / 'setup.iss'), sys.version]
    key = hashlib.sha256(json.dumps([recipe, inputs], sort_keys=True).encode()).hexdigest()
    try:
        cached = json.loads(stamp.read_bytes())
    except (OSError, ValueError):
        cached = {}
    verified = (isinstance(cached, dict) and cached.get('key') == key and archive.is_file()
                and file_hash(archive) == cached.get('archive'))
    validated = perf_counter()
    if verified:
        with ZipFile(archive) as package:
            package.extractall(stage)
        print(f'SDK verification {validated-start:.3f}s, staging {perf_counter()-validated:.3f}s, '
              'ZIP reused (recipe, SDK contents and archive hash match)', flush=True)
        return
    # Publish only a complete archive. A cancelled build leaves the previous
    # cache intact or a hash mismatch that forces regeneration on the next run.
    with tempfile.TemporaryDirectory(dir=output) as work:
        pending = Path(work) / archive.name
        with ZipFile(pending, "w", ZIP_DEFLATED, compresslevel=4) as package:
            for name, digest in inputs.items():
                payload = (ROOT / name).read_bytes()
                if hashlib.sha256(payload).hexdigest() != digest:
                    raise RuntimeError(f'SDK changed while packaging: {name}')
                package.writestr(name, payload)
        zipped = perf_counter()
        with ZipFile(pending) as package:
            package.extractall(stage)
        metadata = Path(work) / stamp.name
        metadata.write_text(json.dumps(dict(key=key, archive=file_hash(pending))), 'utf8')
        pending.replace(archive)
        metadata.replace(stamp)
    print(f'SDK verification {validated-start:.3f}s, staging {perf_counter()-zipped:.3f}s, '
          f'ZIP created {zipped-validated:.3f}s (missing archive or changed recipe, SDK or hash)', flush=True)

def stage_files(stage, output):
    stage.mkdir(parents=True, exist_ok=False)
    output.mkdir(parents=True, exist_ok=True)
    sdk(stage, output)
    # Git's source inventory excludes user projects, project builds, caches and diagnostics.
    files = subprocess.check_output(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=ROOT)
    for name in set(files.decode("utf-8").split("\0")) - {""}:
        p = Path(name)
        if p.parts[0] in ("editor", "runtime", "docs", "cmake", "packaging", "nodes", "examples", "templates", "tools", "tests") or name in (
            "LICENSE", "README.md", "DEVELOPMENT.md", "THIRD_PARTY.md", "CMakeLists.txt", "requirements-lock.txt", "pyproject.toml"
        ):
            if (ROOT / p).is_file():
                copy(ROOT / p, stage / p)
    sys.path.insert(0, str(ROOT))
    from editor.core.runtime_build import current, fingerprint
    if not current(ROOT / "build/node_view.exe"):
        raise ValueError("Rebuild the Windows native preview before packaging")
    for name in ("node_view.exe", "node_preview.exe", "node_nav_bake.exe", "runtime-build.json",
                 "SDL3.dll", "SDL3_mixer.dll", "SDL3_image.dll", "fonts", "shaders", "licenses"):
        copy(ROOT / "build" / name, stage / "build" / name)
    if not current(stage / "build/node_view.exe", expected=fingerprint(stage)):
        raise ValueError("Packaged sources do not match the native preview fingerprint")
    archive = output / "python-embed.zip"
    if not archive.is_file():
        urllib.request.urlretrieve(PYTHON_URL, archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != PYTHON_SHA256:
        raise ValueError("Unexpected hash for the CPython embeddable package")
    py = stage / "python"
    with ZipFile(archive) as package:
        package.extractall(py)
    (py / "python313._pth").write_text("python313.zip\n.\n..\nLib/site-packages\nimport site\n", "ascii")
    # The pure-Python JS parser ships as source on PyPI. Include the locked
    # package with its original license headers in the editor only.
    import esprima
    if esprima.version != '4.0.1':
        raise ValueError("Install the locked esprima version before packaging")
    copy(Path(esprima.__file__).parent, py / 'Lib/site-packages/esprima')
    stage_manifold_libraries(stage, output)
    start = perf_counter()
    compiler = shutil.which("clang++") or str(sorted((Path.home() / "AppData/Local/Programs").glob("llvm-mingw-*/bin/clang++.exe"))[-1])
    bindir = Path(compiler).parent
    resource = output / "icon.rc"
    resource.write_text('1 ICON "' + (stage / "editor/assets/NodeEngine.ico").as_posix() + '"\n', "utf-8")
    subprocess.run([bindir / "llvm-windres.exe", resource, "-o", output / "icon.o"], check=True)
    subprocess.run([compiler, "-O2", "-std=c++17", "-static", "-municode", "-mwindows", HERE / "NodeEngine.cpp",
                    output / "icon.o", "-o", stage / "NodeEngine.exe"], check=True)
    print(f'Launcher build {perf_counter()-start:.3f}s', flush=True)

def download_entries(output):
    groups = [("wheels.json", r"{app}\python\Lib\site-packages", ""),
              ("designer-wheels.json", r"{app}\python\Lib\site-packages", "; Tasks: designer"),
              ("toolchains.json", r"{app}\toolchains", "; Tasks: nativebuild")]
    entries = []
    for manifest, dest, task in groups:
        for package in json.loads((HERE / manifest).read_text("utf-8")):
            name = Path(package["filename"]).stem + ".zip"
            cache_path = "{src}\\downloads\\" + name
            cache_present = f"FileExists(ExpandConstant('{cache_path}'))"
            integrity = f'DestDir: "{dest}"; ExternalSize: {package["size"]}; Hash: "{package["sha256"]}"; '
            extract = "extractarchive recursesubdirs ignoreversion"
            entries.append(f'Source: "{cache_path}"; {integrity}Flags: external {extract}; '
                           f'Check: {cache_present}{task}')
            entries.append(f'Source: "{package["url"]}"; DestName: "{name}"; {integrity}'
                           f'Flags: external download {extract}; Check: not {cache_present}{task}')
    (output / "wheels.iss").write_text("\n".join(entries) + "\n", "utf-8")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument('--iscc', type=Path, help='Also compile the Windows installer with this Inno Setup compiler')
    args = parser.parse_args()
    stage_files(args.stage.resolve(), args.output.resolve())
    download_entries(args.output.resolve())
    if args.iscc:
        start = perf_counter()
        subprocess.run([args.iscc, f'/DStage={args.stage.resolve()}', f'/DOutput={args.output.resolve()}',
                        HERE / 'setup.iss'], check=True)
        print(f'Installer compression {perf_counter()-start:.3f}s')
        artifacts = ['NodeEngine-2.0.0-native-deps.zip', 'NodeEngine-2.0.0-Windows-x64-Setup.exe']
        checksums = ''.join(f'{file_hash(args.output / name)}  {name}\n' for name in artifacts)
        (args.output / 'SHA256SUMS.txt').write_text(checksums, 'utf8')
