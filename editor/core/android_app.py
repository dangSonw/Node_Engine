"""Stable package identity, entry activity and optional Android application resources."""
import hashlib
from pathlib import Path
import re
from xml.etree import ElementTree as ET

from .projects import project_child

NS='{http://schemas.android.com/apk/res/android}'
ET.register_namespace('android',NS[1:-1])


def settings(project, layout_id):
    spec=project.get('portable_app',{})
    options=spec.get('android',{}) if spec.get('layout')==layout_id else {}
    identity=(project.get('project_id') or layout_id) if spec.get('layout')==layout_id else layout_id
    default='app.nodeengine.layout'+hashlib.sha256(identity.encode()).hexdigest()[:16]
    result=dict(package=default,versionName='1.0',versionCode=1,activity='MainActivity',java=[],icon=None)
    if not isinstance(options,dict) or options.keys()-result.keys():
        raise ValueError('Invalid portable_app.android settings')
    result.update(options)
    if not re.fullmatch(r'[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+',result['package']):
        raise ValueError('Expected an Android application ID')
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*',result['activity']):
        raise ValueError('Invalid entry activity')
    if type(result['versionCode']) is not int or not 1<=result['versionCode']<=2100000000:
        raise ValueError('Invalid Android versionCode')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+-]{0,47}',result['versionName']):
        raise ValueError('Invalid Android versionName')
    return result


def template_overrides(root, template, config):
    if not isinstance(config['java'],list) or len(config['java'])>64:
        raise ValueError('Expected a list of Android Java sources')
    files={}
    for relative in config['java']:
        path=project_child(root,relative)
        target='app/src/main/java/'+path.name
        if path.suffix!='.java' or path.name=='MainActivity.java' or target in files:
            raise ValueError('Expected a unique Activity extension Java source')
        files[target]=path.read_bytes()
    if config['activity']!='MainActivity' and 'app/src/main/java/'+config['activity']+'.java' not in files:
        raise ValueError('The entry activity needs its Java source')
    if config['icon']:
        path=project_child(root,config['icon'])
        data=path.read_bytes()
        if not data.startswith(b'\x89PNG\r\n\x1a\n'):
            raise ValueError('Launcher icon must be a PNG')
        files['app/src/main/res/drawable-nodpi/ic_launcher.png']=data
    path='app/src/main/AndroidManifest.xml'
    manifest=ET.parse(template/path)
    app=manifest.getroot().find('application')
    app.set(NS+'theme','@style/NodeAppTheme')
    app.set(NS+'enableOnBackInvokedCallback','false')
    app.find('activity').set(NS+'name','.'+config['activity'])
    files[path]=ET.tostring(manifest.getroot(),encoding='utf-8',xml_declaration=True)
    for resource,theme in [('values','Material.Light'),('values-night','Material')]:
        files[f'app/src/main/res/{resource}/node_app_theme.xml']=(
            f'<resources><style name="NodeAppTheme" parent="@android:style/Theme.{theme}.NoActionBar"/></resources>').encode()
    path='app/build.gradle'
    gradle=(template/path).read_text('utf8').replace('APP_PACKAGE',config['package'])
    gradle=gradle.replace('versionCode 1','versionCode '+str(config['versionCode'])).replace(
        "versionName '1.0'","versionName '"+config['versionName']+"'")
    files[path]=gradle.encode()
    return files
