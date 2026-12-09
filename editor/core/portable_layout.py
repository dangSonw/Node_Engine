"""Export a scene UI layout to an offline browser document or Android Studio project."""
import base64
from html import escape
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
from tempfile import NamedTemporaryFile
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from .registry import ROOT

ASSETS = ROOT/'editor/assets'
TAGS = set('div span p section h1 h2 h3 strong em b label input textarea select option progress table tr td th thead tbody ul li br img form tabset tab panel details summary dialog'.split())
ATTRS = set('id class style type name value min max step checked selected disabled maxlength rows cols for width height src alt title placeholder ne-copy-from ne-copy-to required role ne-form ne-output ne-open ne-filter ne-telemetry accept aria-label open method slot data-position data-normal'.split())


def data_url(data, mime):
    return 'data:' + mime + ';base64,' + base64.b64encode(data).decode('ascii')


def local_asset(root, reference):
    path = (root/reference).resolve()
    if not path.is_relative_to((root/'assets').resolve()) or not path.is_file():
        raise ValueError(f'Expected a project asset under assets/: {reference}')
    return path


def model_url(root, reference):
    path = local_asset(root, reference)
    if path.suffix.lower() == '.glb':
        return data_url(path.read_bytes(), 'model/gltf-binary')
    if path.suffix.lower() != '.gltf':
        raise ValueError('Choose a glTF or GLB model.')
    model = json.loads(path.read_text('utf-8-sig'))
    for entry in model.get('buffers', []) + model.get('images', []):
        uri = entry.get('uri')
        if uri and not uri.startswith('data:'):
            from urllib.parse import unquote
            resource = local_asset(root, path.parent/unquote(uri))
            entry['uri'] = data_url(resource.read_bytes(), mimetypes.guess_type(resource.name)[0] or 'application/octet-stream')
    return data_url(json.dumps(model).encode(), 'model/gltf+json')


def layout_html(markup, name, root):
    try:
        document = ET.fromstring(markup)
    except ET.ParseError as error:
        raise ValueError(f'The portable layout requires well-formed RML: {error}') from error
    body = document.find('body')
    if body is None:
        raise ValueError('The layout needs a body element.')
    if document.find('.//link') is not None:
        raise ValueError('Inline external stylesheets in <style> before exporting.')
    uses_model = False
    if body.attrib.keys() - {'id','class','style'}:
        raise ValueError('The portable body supports id, class and style attributes.')
    for element in body.iter():
        if element is body:
            continue
        if element.tag not in TAGS:
            raise ValueError(f'Unsupported portable layout element: {element.tag}')
        model = element.attrib.pop('ne-model', '')
        for attr in list(element.attrib):
            if attr not in ATTRS:
                raise ValueError(f'Unsupported portable attribute: {attr}')
        if element.tag == 'img':
            path = local_asset(root, element.get('src',''))
            element.set('src', data_url(path.read_bytes(), mimetypes.guess_type(path.name)[0] or 'application/octet-stream'))
        elif model:
            element.tag = 'model-viewer'
            element.set('src', model_url(root,model))
            element.set('camera-controls','')
            element.set('camera-orbit','35deg 65deg auto')
            element.set('touch-action','pan-y')
            element.set('alt', Path(model).stem)
            uses_model = True
    nonce = secrets.token_urlsafe(18)
    styles = '\n'.join(s.text or '' for s in document.findall('head/style'))
    if re.search(r'</style|@import|url\s*\(',styles,re.I):
        raise ValueError('Portable styles must be inline and self-contained.')
    css = (ASSETS/'app-layout.css').read_text('utf-8')
    script = (ASSETS/'app-layout.js').read_text('utf-8')
    if body.find('.//*[@ne-telemetry]') is not None:
        script += '\n' + (ASSETS/'telemetry.js').read_text('utf-8')
    scripts = f'<script nonce="{nonce}">{script}</script>'
    if uses_model:
        lib = ASSETS/'model-viewer'
        source = data_url((lib/'model-viewer.min.js').read_bytes(),'text/javascript')
        license_text = (lib/'LICENSE').read_text('utf-8').replace('--','—')
        scripts += f'<!-- @google/model-viewer 4.0.0\n{license_text} -->\n<script nonce="{nonce}" type="module" src="{source}"></script>'
    policy = f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; img-src data: blob:; connect-src data: blob:; worker-src blob:; font-src data:; base-uri 'none'; form-action 'none'"
    content = ET.tostring(body,encoding='unicode',method='html')
    return (f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<meta http-equiv="Content-Security-Policy" content="{policy}"><title>{escape(name)}</title>'
            f'<style>{styles}\n{css}</style></head>{content[:-7]}{scripts}</body></html>')


def export_android(destination, html, name, identity):
    """Stage a complete project before replacing the chosen zip file."""
    import hashlib
    package = 'app.nodeengine.layout' + hashlib.sha256(identity.encode()).hexdigest()[:16]
    template = ASSETS/'android-layout'
    with NamedTemporaryFile(dir=Path(destination).parent,delete=False) as temp:
        stage = Path(temp.name)
    try:
        with ZipFile(stage,'w',ZIP_DEFLATED) as archive:
            for source in template.rglob('*'):
                if source.is_file():
                    data = source.read_bytes()
                    if source.suffix in ('.gradle','.java','.xml'):
                        data = data.replace(b'APP_PACKAGE',package.encode())
                    archive.writestr(source.relative_to(template).as_posix(),data)
            label = name.replace('\\','\\\\').replace('"','\\"')
            archive.writestr('app/src/main/res/values/strings.xml',
                             '<resources><string name="app_name">"' + escape(label) + '"</string></resources>')
            archive.writestr('app/src/main/assets/index.html',html)
        os.replace(stage,destination)
    finally:
        stage.unlink(missing_ok=True)
