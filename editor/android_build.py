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
from zipfile import ZipFile, ZIP_DEFLATED

from PySide6.QtCore import QLockFile
from .build_worker import find_tool, stage_assets
from .core.codegen import export, generate_adapters
from .core.document import write_text_if_changed
from .core.project_format import load_manifest
from .core.projects import compile_project, project_snapshot
from .core.registry import ROOT


def run(args, **options):
    print(' '.join(map(str,args)),flush=True)
    subprocess.run(list(map(str,args)),check=True,**options)


def native_libraries(abi, stage, hooks, sdk, ndk, kit):
    cache=ROOT/'.work'/('android-'+abi)
    cache.mkdir(parents=True,exist_ok=True)
    lock=QLockFile(str(cache/'node-package.lock'))
    if not lock.tryLock(2000):
        raise RuntimeError(f'Another Android build is using {cache}')
    cmake,ninja=find_tool('cmake'),find_tool('ninja')
    options=[]
    for module,version in [('image','3.4.8'),('mixer','3.2.4')]:
        source=Path(os.environ.get('NODE_ENGINE_SDL_'+module.upper(),kit/f'SDL_{module}-release-{version}'))
        if not (source/'CMakeLists.txt').is_file():
            raise ValueError(f'Set NODE_ENGINE_SDL_{module.upper()} to the SDL_{module} release-{version} sources.')
        options.append(f'-DNODE_ANDROID_SDL_{module}={source.as_posix()}')
    run([cmake,'-S',ROOT,'-B',cache,'-G','Ninja',f'-DCMAKE_MAKE_PROGRAM={ninja}',
         f'-DCMAKE_TOOLCHAIN_FILE={(ndk/"build/cmake/android.toolchain.cmake").as_posix()}',
         f'-DANDROID_ABI={abi}','-DANDROID_PLATFORM=android-26','-DANDROID_STL=c++_shared',
         '-DCMAKE_BUILD_TYPE=Release',f'-DNODE_ANDROID_NODE_CODE={hooks}',*options])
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
    for lib in outputs+libs:
        staged=target/lib.name
        shutil.copy2(lib,staged)
        run([strip_tools[0],'--strip-unneeded',staged])


def build(project,output,abis,request=None):
    project=project.resolve()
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
    with tempfile.TemporaryDirectory(prefix='ne-android-',dir=ROOT/'.work',ignore_cleanup_errors=True) as temp:
        work=Path(temp)
        stage=work/'gradle'
        shutil.copytree(ROOT/'editor/assets/android-layout',stage)
        main=stage/'app/src/main'
        java=main/'java/MainActivity.java'
        java.write_text((ROOT/'editor/assets/android-game/MainActivity.java').read_text('utf-8').replace('APP_PACKAGE',package),'utf-8')
        sdl=ROOT/'deps/SDL3-source-3.4.18/SDL3-3.4.18'
        shutil.copytree(sdl/'android-project/app/src/main/java/org',main/'java/org')
        gradle=stage/'app/build.gradle'
        gradle.write_text(gradle.read_text('utf-8').replace('APP_PACKAGE',package),'utf-8')
        values=main/'res/values';values.mkdir(exist_ok=True)
        (values/'strings.xml').write_text('<resources><string name="app_name">'+escape(label.replace("'","\\'"))+'</string></resources>','utf-8')
        payload=work/'payload';payload.mkdir()
        stage_assets(project.parent,payload,[p['scene'] for p in ir['scenes'].values()] if 'scenes' in ir else ir['scene'],fresh=True)
        shutil.copy2(generated/'game.ir.json',payload)
        for shader in (ROOT/'runtime/shaders').glob('*.spv'):
            (payload/'shaders').mkdir(exist_ok=True);shutil.copy2(shader,payload/'shaders')
        (payload/'fonts').mkdir()
        shutil.copy2(ROOT/'deps/RmlUi-6.3/Samples/assets/RobotoMono-Regular.ttf',payload/'fonts')
        if (ROOT/'build/licenses').is_dir(): shutil.copytree(ROOT/'build/licenses',payload/'licenses')
        for abi in abis: native_libraries(abi,stage,hooks,sdk,ndk,kit)
        assets=main/'assets';assets.mkdir(exist_ok=True)
        asset_sizes={}
        with ZipFile(assets/'game.zip','w',ZIP_DEFLATED) as archive:
            for p in payload.rglob('*'):
                if p.is_file() and p.name!='.model-assets.json':
                    name=p.relative_to(payload).as_posix()
                    archive.write(p,name)
                    asset_sizes[name]=archive.getinfo(name).file_size
        (assets/'asset-sizes.json').write_text(json.dumps(asset_sizes),'utf-8')
        with (assets/'game.zip').open('rb') as f: revision=hashlib.file_digest(f,'sha256').hexdigest()
        (assets/'revision.txt').write_text(revision,'ascii')
        env=os.environ.copy();env['ANDROID_HOME']=str(sdk);env['ANDROID_SDK_ROOT']=str(sdk)
        if (kit/'jdk/bin').is_dir() and not env.get('JAVA_HOME'): env['JAVA_HOME']=str(kit/'jdk')
        if (kit/'gradle-cache').is_dir(): env.setdefault('GRADLE_USER_HOME',str(kit/'gradle-cache'))
        # Launch the wrapper directly through Java, including on paths containing shell metacharacters.
        java=Path(env['JAVA_HOME'])/'bin'/('java.exe' if os.name=='nt' else 'java') if env.get('JAVA_HOME') else 'java'
        run([java,'-classpath',stage/'gradle/wrapper/gradle-wrapper.jar','org.gradle.wrapper.GradleWrapperMain',
             '--no-daemon',':app:assembleDebug'],cwd=stage,env=env)
        with tempfile.NamedTemporaryFile(dir=output.parent,delete=False) as f:
            temporary=Path(f.name)
        try:
            shutil.copy2(stage/'app/build/outputs/apk/debug/app-debug.apk',temporary)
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
