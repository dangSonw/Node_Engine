"""Cross-compile the SDL/Jolt runtime and package a native Android debug APK."""
import argparse
from copy import deepcopy
from html import unescape
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import unquote
from xml.sax.saxutils import escape
from zipfile import BadZipFile, ZipFile, ZipInfo, ZIP_DEFLATED, ZIP_STORED

from .build_worker import find_tool, stage_assets
from .core.android_cache import cached_file, digest, inputs, phase, workspace
from .core.codegen import export_runtime, generate_adapters
from .core.document import write_text_if_changed
from .core.project_format import load_manifest
from .core.projects import compile_project, project_snapshot
from .core.registry import ROOT


def run(args, **options):
    print(' '.join(map(str,args)),flush=True)
    subprocess.run(list(map(str,args)),check=True,**options)


def native_libraries(abi, stage, hooks, ndk, kit):
    with workspace(ROOT/'.work'/('android-'+abi)) as cache:
        build_abi(abi, stage, hooks, ndk, kit, cache)


def build_abi(abi, stage, hooks, ndk, kit, cache):
    cmake,ninja=find_tool('cmake'),find_tool('ninja')
    options=[]
    for module,version in [('image','3.4.8'),('mixer','3.2.4')]:
        source=Path(os.environ.get('NODE_ENGINE_SDL_'+module.upper(),kit/f'SDL_{module}-release-{version}'))
        if not (source/'CMakeLists.txt').is_file():
            raise ValueError(f'Set NODE_ENGINE_SDL_{module.upper()} to the SDL_{module} release-{version} sources.')
        options.append(f'-DNODE_ANDROID_SDL_{module}={source.as_posix()}')
    configure=[cmake,'-S',ROOT,'-B',cache,'-G','Ninja',f'-DCMAKE_MAKE_PROGRAM={ninja}',
         f'-DCMAKE_TOOLCHAIN_FILE={(ndk/"build/cmake/android.toolchain.cmake").as_posix()}',
         f'-DANDROID_ABI={abi}','-DANDROID_PLATFORM=android-26','-DANDROID_STL=c++_shared',
         '-DCMAKE_BUILD_TYPE=Release',f'-DNODE_ANDROID_NODE_CODE={hooks}',*options]
    # Ninja tracks changes to sources, embedded C++, headers and CMake scripts.
    # Toolchain selection, unlike those files, must be explicitly reconfigured.
    marker=cache/'node-android-config.json'
    toolchain=ndk/'build/cmake/android.toolchain.cmake'
    ndk_key=json.dumps([str(ndk.resolve()),digest(ndk/'source.properties'),digest(toolchain)])
    ndk_marker=cache/'node-android-ndk.json'
    key=json.dumps([list(map(str,configure)),ndk_key,digest(cmake),digest(ninja)])
    with phase(f'{abi} configure'):
        if (marker.is_file() and marker.read_text('utf8')==key and
                all((cache/p).is_file() for p in ('CMakeCache.txt','build.ninja','android-libraries.txt'))):
            print(f'{abi}: reused CMake configuration',flush=True)
        else:
            marker.unlink(missing_ok=True)
            # An NDK replacement at the same path can leave Ninja command lines identical.
            # Keep the old stamp until clean succeeds, including after cancellation.
            changed=ndk_marker.is_file() and ndk_marker.read_text('utf8')!=ndk_key
            run(configure+(['--fresh'] if changed else []))
            if changed:
                run([cmake,'--build',cache,'--target','clean'])
            write_text_if_changed(ndk_marker,ndk_key)
            write_text_if_changed(marker,key)
    with phase(f'{abi} compile'):
        workers = os.environ.get('CMAKE_BUILD_PARALLEL_LEVEL') or '2'
        run([cmake,'--build',cache,'--target','node_android_game','--parallel',workers])
    outputs=[Path(p) for p in (cache/'android-libraries.txt').read_text('utf-8').splitlines() if p]
    triple={'x86_64':'x86_64-linux-android','arm64-v8a':'aarch64-linux-android'}[abi]
    libs=list(ndk.glob(f'toolchains/llvm/prebuilt/*/sysroot/usr/lib/{triple}/libc++_shared.so'))
    if len(libs)!=1:
        raise ValueError(f'Cannot locate libc++_shared.so in NDK for {abi}')
    target=stage/'app/src/main/jniLibs'/abi
    target.mkdir(parents=True,exist_ok=True)
    strip_tools=list(ndk.glob('toolchains/llvm/prebuilt/*/bin/llvm-strip'+('.exe' if os.name=='nt' else '')))
    if len(strip_tools)!=1:
        raise ValueError('Cannot locate llvm-strip in the Android NDK')
    with phase(f'{abi} strip'):
        strip_digest=digest(strip_tools[0])
        for lib in outputs+libs:
            cached_file(target/lib.name, [digest(lib),strip_digest,'--strip-unneeded'],
                        lambda dest: run([strip_tools[0],'--strip-unneeded','-o',dest,lib]),
                        metadata=stage.parent/'strip'/abi)
        names={lib.name for lib in outputs+libs}
        for stale in target.glob('*.so'):
            if stale.name not in names:
                stale.unlink()


def needs_fresh_package(apk, main, *, compress_jni=None):
    """Gradle can leave unused extents after resizing a library or the game ZIP."""
    if not apk.is_file():
        return False
    try:
        with ZipFile(apk) as archive:
            entries = archive.infolist()
            libraries = [entry for entry in entries if entry.filename.startswith('lib/') and entry.filename.endswith('.so')]
            if compress_jni is not None:
                method = ZIP_DEFLATED if compress_jni else ZIP_STORED
                if any(entry.compress_type != method for entry in libraries):
                    return True
            staged = list((main/'jniLibs').glob('*/*.so'))
            if len(staged) != len(libraries):
                return True
            # Allow ordinary ZIP headers, signatures and 16 KiB native library alignment.
            overhead = apk.stat().st_size - sum(entry.compress_size for entry in entries)
            alignment = sum(16384 for entry in libraries if entry.compress_type == ZIP_STORED)
            slack = 64 * 1024
            if overhead > slack + alignment:
                return True
            for library in staged:
                name = 'lib/' + library.relative_to(main/'jniLibs').as_posix()
                if archive.getinfo(name).file_size != library.stat().st_size:
                    return True
            old_size = archive.getinfo('assets/game.zip').file_size
            new_size = (main/'assets/game.zip').stat().st_size
            return abs(old_size - new_size) > slack
    except (BadZipFile, KeyError):
        return True


def runtime_assets(root):
    """Snapshot the small engine resources once for both hashing and ZIP writes."""
    font = root / 'deps/RmlUi-6.3/Samples/assets/RobotoMono-Regular.ttf'
    resources = {f'fonts/{font.name}': font.read_bytes()}
    for shader in (root / 'runtime/shaders').glob('*.spv'):
        resources[f'shaders/{shader.name}'] = shader.read_bytes()
    licenses = root / 'build/licenses'
    for path in licenses.rglob('*'):
        if path.is_file():
            resources['licenses/' + path.relative_to(licenses).as_posix()] = path.read_bytes()
    return resources


def _library_history(payload, files, snapshot, manifest):
    """Exclude only untouched, superseded NodeSCP imports from the private APK index."""
    library = payload / 'assets/library'
    if not library.is_dir():
        return set()
    known = set()
    for document in snapshot.get('scenes', {'main': snapshot}).values():
        records = document['scene'].get('library_assets', {})
        if not isinstance(records, dict):
            return set()
        for key, asset in records.items():
            if isinstance(asset, dict) and asset.get('id') == key:
                known.add(key)
        graph = document['graph']
        for body in [graph, *(fn['graph'] for fn in graph.get('functions', []))]:
            # Embedded code and computed spawn paths can refer to a version by name.
            if any(node.get('code') or node['type'] in (8010, 27006) for node in body.get('nodes', [])):
                return set()
    if not known:
        return set()
    from .core.animation_keys import source_fingerprint
    from .core.assets import model_dependencies
    references = json.dumps([manifest, snapshot], ensure_ascii=False)
    # A model or image path may also appear in an RML attribute or encoded URI.
    references = unquote(unescape(references)).casefold()
    referenced = set(re.findall(r'[a-z0-9_-]{1,48}-[0-9a-f]{20}', references))
    candidates = {}
    for folder in library.iterdir():
        match = re.fullmatch(r'([a-zA-Z0-9_-]{1,48})-([0-9a-f]{20})', folder.name)
        if (not match or match[1] not in known or not folder.is_dir()
                or folder.name.casefold() in referenced):
            continue
        members = {p for p in folder.rglob('*') if p.is_file()}
        if len(members) == 1 and (media := next(iter(members))).stem == 'media':
            if files[media.relative_to(payload).as_posix()].startswith(match[2]):
                candidates[folder] = members
                continue
        for model in folder.iterdir():
            if model.suffix.lower() not in ('.glb', '.gltf'):
                continue
            try:
                if set(model_dependencies(model)) == members and source_fingerprint(model).startswith(match[2]):
                    candidates[folder] = members
                    break
            except (ValueError, OSError, TypeError, KeyError):
                continue
    if not candidates:
        return set()
    # Even a model outside library/ can refer to a retained texture by escaped URI.
    for name in files:
        if name.lower().endswith(('.gltf', '.glb')):
            try:
                for dependency in model_dependencies(payload / name)[1:]:
                    for parent in dependency.parents:
                        if parent in candidates and not (payload / name).is_relative_to(parent):
                            del candidates[parent]
            except (ValueError, OSError, TypeError, KeyError):
                return set()
    return {p.relative_to(payload).as_posix() for group in candidates.values() for p in group}


def package_game_assets(payload, assets, work, *, engine_root=None, snapshot=None, manifest=None):
    """Keep the revision stable across clean builds and source timestamp changes."""
    files = inputs(payload)
    files.pop('.model-assets.json', None)
    if snapshot is not None:
        history = _library_history(payload.resolve(), files, snapshot, manifest)
        for name in history:
            del files[name]
        if history:
            print(f'Android: excluded {len(history)} superseded library files from APK', flush=True)
    sizes = {name: (payload / name).stat().st_size for name in files}
    resources = runtime_assets(engine_root) if engine_root is not None else {}
    # ZIP permits a file and its descendants to coexist, Android extraction cannot.
    directories = {parent for name in resources for parent in Path(name).parents if parent.parts}
    for directory in directories:
        if (payload / directory).is_file():
            raise ValueError(f'Model resource conflicts with an Android runtime directory: {directory}')
    for name, data in resources.items():
        if (payload / name).exists():
            raise ValueError(f'Model resource conflicts with an Android runtime file: {name}')
        files[name] = hashlib.sha256(data).hexdigest()
        sizes[name] = len(data)
    # Match the original staged directory traversal, including Windows path ordering.
    names = sorted(files, key=Path)

    def compress(target):
        with ZipFile(target, 'w') as archive:
            for name in names:
                entry = ZipInfo(name)  # Fixed ZIP timestamp, independent of the staging run.
                entry.compress_type = ZIP_DEFLATED
                entry.file_size = sizes[name]
                # Private ZIP extra field "NE", length 32, read by MainActivity.
                entry.extra = b'NE\x20\x00' + bytes.fromhex(files[name])
                if name in resources:
                    archive.writestr(entry, resources[name])
                else:
                    with (payload / name).open('rb') as source, archive.open(entry, 'w') as dest:
                        shutil.copyfileobj(source, dest)

    archive = assets / 'game.zip'
    cached_file(archive, ['sha256-extra-v1', files], compress, metadata=work)
    index = {name: sizes[name] for name in names}
    write_text_if_changed(assets / 'asset-sizes.json', json.dumps(index, separators=(',', ':')))
    write_text_if_changed(assets / 'revision.txt', digest(archive))


def build(project,output,abis,request=None,*,webp_quality=None,compress_jni=True):
    project=project.resolve()
    if not abis or set(abis)-{'arm64-v8a','x86_64'}:
        raise ValueError('Select at least one supported Android ABI')
    project_key=hashlib.sha256(str(project).encode()).hexdigest()[:20]
    with workspace(ROOT/'.work/android-packages'/project_key) as directory:
        build_locked(project,output,sorted(set(abis)),request,directory,
                     webp_quality=webp_quality,compress_jni=compress_jni)


def publish_gradle_template(prepared, stage):
    # On Windows, a recently closed Java source can briefly block its parent rename.
    for attempt in range(6):
        try:
            prepared.replace(stage)
            return
        except PermissionError as error:
            if getattr(error, 'winerror', None) not in (5, 32) or stage.exists() or attempt == 5:
                raise
            time.sleep(.04 * 2 ** attempt)


def build_locked(project,output,abis,request,directory,*,webp_quality=None,compress_jni=True):
    manifest=load_manifest(project)
    snapshot=json.loads(request.read_text('utf-8')) if request else project_snapshot(project)
    ir=compile_project(snapshot)
    kit=ROOT/'.work/mobile-tools'
    sdk=Path(os.environ.get('ANDROID_HOME') or os.environ.get('ANDROID_SDK_ROOT') or kit/'sdk')
    ndk=Path(os.environ.get('ANDROID_NDK_HOME') or sdk/'ndk/27.2.12479018')
    if not ndk.is_dir() and (kit/'android-ndk-r27c').is_dir(): ndk=kit/'android-ndk-r27c'
    if not (sdk/'platforms/android-35/android.jar').is_file() or not (ndk/'source.properties').is_file():
        raise ValueError('Set ANDROID_HOME to the Android 35 SDK and ANDROID_NDK_HOME to the Android NDK.')
    generated=project.parent/'generated/android'
    write_text_if_changed(ROOT/'runtime/generated/adapters.generated.cpp',generate_adapters())
    label=manifest.get('name') or project.stem
    package='app.nodeengine.game'+hashlib.sha256(manifest.get('project_id',project.stem).encode()).hexdigest()[:16]
    output=output.resolve()
    output.parent.mkdir(parents=True,exist_ok=True)
    template=ROOT/'editor/assets/android-layout'
    game_activity=ROOT/'editor/assets/android-game/MainActivity.java'
    sdl=ROOT/'deps/SDL3-source-3.4.18/SDL3-3.4.18/android-project/app/src/main/java/org'
    recipe=json.dumps([abis,package,inputs(template),inputs(sdl),digest(game_activity),
                       str(sdk),digest(sdk/'platforms/android-35/android.jar')],sort_keys=True)
    work=directory/hashlib.sha256(recipe.encode()).hexdigest()[:16]
    work.mkdir(exist_ok=True)
    stage=work/'gradle'
    if not stage.exists():
        with tempfile.TemporaryDirectory(dir=work) as temp:
            prepared=Path(temp)/'gradle'
            shutil.copytree(template,prepared)
            java=prepared/'app/src/main/java'
            (java/'MainActivity.java').write_text(game_activity.read_text('utf-8').replace('APP_PACKAGE',package),'utf-8')
            shutil.copytree(sdl,java/'org')
            gradle=prepared/'app/build.gradle'
            gradle.write_text(gradle.read_text('utf-8').replace('APP_PACKAGE',package),'utf-8')
            publish_gradle_template(prepared, stage)
    with tempfile.TemporaryDirectory(prefix='payload-',dir=work) as temp, phase('Asset packaging'):
        main=stage/'app/src/main'
        text='<resources><string name="app_name">'+escape(label.replace("'","\\'"))+'</string></resources>'
        write_text_if_changed(main/'res/values/strings.xml',text)
        payload=Path(temp)
        stage_assets(project.parent,payload,[p['scene'] for p in ir['scenes'].values()] if 'scenes' in ir else ir['scene'],fresh=True)
        if webp_quality is not None:
            from .core.android_sprites import optimize_sprites
            # The compiler may share the input sprite records with the IR. Keep
            # PNG paths intact for subsequent builds and history checks.
            for program in ir.get('scenes', {'main': ir}).values():
                program['scene'] = deepcopy(program['scene'])
            optimize_sprites(payload,ir,directory/'sprite-cache',webp_quality)
        export_runtime(ir,generated)
        code=generated/'node-code.generated.cpp'
        hooks=code.as_posix() if 'rt::RegisterNodeCode(' in code.read_text('utf-8') else ''
        shutil.copy2(generated/'game.ir.json',payload)
        package_game_assets(payload, main/'assets', work, engine_root=ROOT,
                            snapshot=snapshot, manifest=manifest)
    for abi in abis:
        native_libraries(abi,stage,hooks,ndk,kit)
    with phase('Gradle assembleDebug'):
        apk = stage/'app/build/outputs/apk/debug/app-debug.apk'
        if needs_fresh_package(apk, main, compress_jni=compress_jni):
            print('Rebuilding APK layout to reclaim obsolete entries', flush=True)
            # Only invalidate Gradle's private output. The exported APK is replaced after success.
            apk.unlink()
        env=os.environ.copy();env['ANDROID_HOME']=str(sdk);env['ANDROID_SDK_ROOT']=str(sdk)
        if (kit/'jdk/bin').is_dir() and not env.get('JAVA_HOME'): env['JAVA_HOME']=str(kit/'jdk')
        if (kit/'gradle-cache').is_dir(): env.setdefault('GRADLE_USER_HOME',str(kit/'gradle-cache'))
        # Launch the wrapper directly through Java, including on paths containing shell metacharacters.
        java=Path(env['JAVA_HOME'])/'bin'/('java.exe' if os.name=='nt' else 'java') if env.get('JAVA_HOME') else 'java'
        run([java,'-classpath',stage/'gradle/wrapper/gradle-wrapper.jar','org.gradle.wrapper.GradleWrapperMain',
             '--no-daemon','--build-cache','--configuration-cache','--max-workers=2',
             '-PnodeEngineCompressJni=' + str(compress_jni).lower(),
             ':app:assembleDebug'],cwd=stage,env=env)
        with ZipFile(apk) as package_file:
            libraries = [entry for entry in package_file.infolist()
                         if entry.filename.startswith('lib/') and entry.filename.endswith('.so')]
            method = ZIP_DEFLATED if compress_jni else ZIP_STORED
            if not libraries or any(entry.compress_type != method for entry in libraries):
                raise ValueError('Android package does not match the selected native library compression mode')
            native_size = sum(entry.compress_size for entry in libraries)
            payload_size = package_file.getinfo('assets/game.zip').compress_size
            print(f'APK contents: native {native_size / 1048576:.2f} MiB, game {payload_size / 1048576:.2f} MiB, '
                  f'total {apk.stat().st_size / 1048576:.2f} MiB', flush=True)
        with tempfile.NamedTemporaryFile(dir=output.parent,delete=False) as f:
            temporary=Path(f.name)
        try:
            shutil.copy2(apk,temporary)
            os.replace(temporary,output)
        finally: temporary.unlink(missing_ok=True)
    print(f'{output} ({package}, {", ".join(abis)})',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('project',type=Path)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--request',type=Path)
    parser.add_argument('--abi',choices=['arm64-v8a','x86_64'],action='append')
    parser.add_argument('--direct-native-libs', dest='compress_jni', action='store_false',
                        help='Store native libraries uncompressed for direct loading from the APK.')
    parser.add_argument('--webp-quality',type=int,metavar='1..100',
                        help='Optimize sprite-only PNGs in the APK. Quality 100 uses lossless WebP.')
    args=parser.parse_args()
    try:
        build(args.project,args.output or args.project.parent/'dist'/(args.project.stem+'-android.apk'),
              list(dict.fromkeys(args.abi or ['arm64-v8a','x86_64'])),args.request,
              webp_quality=args.webp_quality,compress_jni=args.compress_jni)
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as error:
        print(error,file=sys.stderr);sys.exit(1)
