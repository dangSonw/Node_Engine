"""Cross-compile the SDL/Jolt runtime and package a native Android debug APK."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from xml.sax.saxutils import escape
from zipfile import BadZipFile, ZipFile, ZipInfo, ZIP_DEFLATED

from .build_worker import find_tool, stage_assets
from .core.android_cache import cached_file, digest, inputs, phase, workspace
from .core.codegen import export, generate_adapters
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
        run([cmake,'--build',cache,'--target','node_android_game','--parallel','4'])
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


def needs_fresh_package(apk, main):
    """A resized native library can leave its entire old extent in an incremental APK."""
    if not apk.is_file():
        return False
    try:
        with ZipFile(apk) as archive:
            entries = archive.infolist()
            libraries = [entry for entry in entries if entry.filename.startswith('lib/')]
            # Allow ordinary ZIP headers, signatures and 16 KiB native library alignment.
            overhead = apk.stat().st_size - sum(entry.compress_size for entry in entries)
            if overhead > 1024 * 1024 + len(libraries) * 16384:
                return True
            for library in (main/'jniLibs').glob('*/*.so'):
                name = 'lib/' + library.relative_to(main/'jniLibs').as_posix()
                if archive.getinfo(name).file_size != library.stat().st_size:
                    return True
            old_size = archive.getinfo('assets/game.zip').file_size
            return abs(old_size - (main/'assets/game.zip').stat().st_size) > 1024 * 1024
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


def package_game_assets(payload, assets, work, *, engine_root=None):
    """Keep the revision stable across clean builds and source timestamp changes."""
    files = inputs(payload)
    files.pop('.model-assets.json', None)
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


def build(project,output,abis,request=None):
    project=project.resolve()
    if not abis or set(abis)-{'arm64-v8a','x86_64'}:
        raise ValueError('Select at least one supported Android ABI')
    project_key=hashlib.sha256(str(project).encode()).hexdigest()[:20]
    with workspace(ROOT/'.work/android-packages'/project_key) as directory:
        build_locked(project,output,sorted(set(abis)),request,directory)


def build_locked(project,output,abis,request,directory):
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
    export(ir,generated)
    write_text_if_changed(ROOT/'runtime/generated/adapters.generated.cpp',generate_adapters())
    code=generated/'node-code.generated.cpp'
    hooks=code.as_posix() if 'rt::RegisterNodeCode(' in code.read_text('utf-8') else ''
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
            prepared.replace(stage)
    with tempfile.TemporaryDirectory(prefix='payload-',dir=work) as temp, phase('Asset packaging'):
        main=stage/'app/src/main'
        text='<resources><string name="app_name">'+escape(label.replace("'","\\'"))+'</string></resources>'
        write_text_if_changed(main/'res/values/strings.xml',text)
        payload=Path(temp)
        stage_assets(project.parent,payload,[p['scene'] for p in ir['scenes'].values()] if 'scenes' in ir else ir['scene'],fresh=True)
        shutil.copy2(generated/'game.ir.json',payload)
        package_game_assets(payload, main/'assets', work, engine_root=ROOT)
    for abi in abis:
        native_libraries(abi,stage,hooks,ndk,kit)
    with phase('Gradle assembleDebug'):
        apk = stage/'app/build/outputs/apk/debug/app-debug.apk'
        if needs_fresh_package(apk, main):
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
             ':app:assembleDebug'],cwd=stage,env=env)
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
    args=parser.parse_args()
    try:
        build(args.project,args.output or args.project.parent/'dist'/(args.project.stem+'-android.apk'),
              list(dict.fromkeys(args.abi or ['arm64-v8a','x86_64'])),args.request)
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as error:
        print(error,file=sys.stderr);sys.exit(1)
