"""Export, sign, verify and install a NodeEngine portable app using the Android SDK."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from editor.core.android_app import NS, settings
from editor.core.app_sources import app_sources
from editor.core.document import load_project, write_text_if_changed
from editor.core.portable_layout import export_android, layout_html
from editor.core.projects import compile_project, project_snapshot
from editor.core.registry import ROOT

KIT=ROOT/'.work/mobile-tools'


def sdk_home():
    return Path(os.environ.get('ANDROID_HOME') or os.environ.get('ANDROID_SDK_ROOT') or KIT/'sdk')


def binary(directory,name):
    path=directory/(name+('.exe' if os.name=='nt' else ''))
    if not path.is_file():
        raise ValueError(f'Missing executable: {path}')
    return str(path)


def run(*args,env=None):
    subprocess.run([str(x) for x in args],check=True,env=env)


def app_html(project):
    manifest,_,scene=load_project(project)
    compile_project(project_snapshot(project))
    assets=scene.get('ui_assets',[])
    if not assets:
        raise ValueError('The entry scene needs a UI layout')
    uid=manifest.get('portable_app',{}).get('layout',assets[0]['id'])
    asset=next((item for item in assets if item['id']==uid),None)
    if not asset:
        raise ValueError(f'Entry layout does not exist: {uid}')
    html=layout_html(asset['rml'],manifest['name'],project.parent,sources=app_sources(project.parent,manifest,uid))
    return html,manifest,uid


def prepare(project, directory):
    html,manifest,uid=app_html(project)
    write_text_if_changed(directory/(project.stem+'.html'),html)
    archive=directory/'nodeengine-android.zip'
    export_android(archive,html,manifest['name'],uid,project=manifest,root=project.parent)
    return archive,settings(manifest,uid)


def build(project,output,*,release=False,keystore=None,alias=None):
    sdk=sdk_home()
    available=sorted((p for p in (sdk/'build-tools').glob('*') if re.fullmatch(r'\d+\.\d+\.\d+',p.name)),
                     key=lambda p:tuple(map(int,p.name.split('.'))))
    if not available:
        raise ValueError('Install Android SDK build-tools or set ANDROID_HOME')
    bt=available[-1]
    jdk=Path(os.environ.get('JAVA_HOME') or KIT/'jdk')/'bin'
    java=binary(jdk,'java')
    android=sdk/'platforms/android-35/android.jar'
    if not android.exists():
        raise ValueError('Android SDK platform 35 is required')
    env=os.environ.copy()
    if keystore:
        if not Path(keystore).is_file() or not alias or not env.get('NODEENGINE_SIGN_PASS'):
            raise ValueError('Set NODEENGINE_SIGN_PASS and provide an existing keystore and alias')
    elif release:
        raise ValueError('Select an existing release keystore and alias')
    else:
        from PySide6.QtCore import QLockFile
        keydir=Path.home()/'.android'
        keydir.mkdir(parents=True,exist_ok=True)
        keystore=keydir/'nodeengine-debug.p12'
        alias='androiddebugkey'
        env['NODEENGINE_SIGN_PASS']='android'
        lock=QLockFile(str(keystore)+'.lock')
        if not lock.tryLock(10000):
            raise ValueError('Debug signing key is busy')
        try:
            if not keystore.exists():
                run(binary(jdk,'keytool'),'-genkeypair','-storetype','PKCS12','-keystore',keystore,
                    '-storepass:env','NODEENGINE_SIGN_PASS','-alias',alias,'-keyalg','RSA','-keysize','2048',
                    '-validity','10000','-dname','CN=NodeEngine Debug',env=env)
        finally:
            lock.unlock()
    output.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=output.parent,prefix='.node-build-') as tmp:
        work=Path(tmp)
        archive,cfg=prepare(project,work)
        with ZipFile(archive) as z:
            z.extractall(work)
        src=work/'app/src/main'
        manifest=ET.parse(src/'AndroidManifest.xml')
        manifest.getroot().set('package',cfg['package'])
        if not release:
            manifest.getroot().find('application').set(NS+'debuggable','true')
        xml=work/'manifest.xml'
        manifest.write(xml,encoding='utf-8',xml_declaration=True)
        aapt=binary(bt,'aapt2')
        run(aapt,'compile','--dir',src/'res','-o',work/'res.zip')
        raw=work/'unsigned.apk'
        run(aapt,'link','-I',android,'--manifest',xml,'--min-sdk-version','26','--target-sdk-version','35',
            '--version-code',cfg['versionCode'],'--version-name',cfg['versionName'],'-A',src/'assets','-o',raw,work/'res.zip')
        classes=work/'classes'
        classes.mkdir()
        run(binary(jdk,'javac'),'--release','8','-encoding','UTF-8','-classpath',android,'-d',classes,
            *sorted((src/'java').glob('*.java')))
        run(java,'-cp',bt/'lib/d8.jar','com.android.tools.r8.D8','--lib',android,'--min-api','26',
            '--output',work,*sorted(classes.rglob('*.class')))
        with ZipFile(raw,'a') as z:
            z.write(work/'classes.dex','classes.dex')
        aligned=work/'aligned.apk'
        run(binary(bt,'zipalign'),'-f','4',raw,aligned)
        signed=work/'signed.apk'
        signer=[java,'-jar',bt/'lib/apksigner.jar']
        run(*signer,'sign','--ks',keystore,'--ks-key-alias',alias,'--ks-pass','env:NODEENGINE_SIGN_PASS',
            '--v4-signing-enabled','false','--out',signed,aligned,env=env)
        run(*signer,'verify','--verbose',signed)
        os.replace(signed,output)
    return cfg


def devices():
    adb=binary(sdk_home()/'platform-tools','adb')
    lines=subprocess.check_output([adb,'devices','-l'],encoding='utf8',timeout=12).splitlines()
    return [line.split()[0] for line in lines if re.match(r'^\S+\s+device(?:\s|$)',line)]


def deploy(output,cfg,serial):
    if serial not in devices():
        raise ValueError('Selected Android device is unavailable')
    adb=binary(sdk_home()/'platform-tools','adb')
    run(adb,'-s',serial,'install','-r',output)
    run(adb,'-s',serial,'shell','am','start','-W','-n',cfg['package']+'/.'+cfg['activity'])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project',type=Path)
    parser.add_argument('--out',type=Path)
    parser.add_argument('--device')
    parser.add_argument('--release',action='store_true')
    parser.add_argument('--keystore',type=Path)
    parser.add_argument('--alias')
    args=parser.parse_args()
    project=args.project.resolve()
    output=args.out or project.parent/'generated'/('release' if args.release else 'debug')/(project.stem+'.apk')
    cfg=build(project,output,release=args.release,keystore=args.keystore,alias=args.alias)
    if args.device:
        deploy(output,cfg,args.device)
    print(f"{output}  SHA-256 {hashlib.sha256(output.read_bytes()).hexdigest()}")


if __name__=='__main__':
    try:
        main()
    except (ValueError,OSError,subprocess.SubprocessError) as error:
        sys.exit(str(error))
