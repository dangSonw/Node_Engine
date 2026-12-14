import json
from pathlib import Path
from tempfile import TemporaryDirectory
from . import ui
from .app_widgets import APP_STYLE
from .builder import GraphBuilder
from .document import create_project, default_scene, save_json
from .project_format import load_manifest
from .registry import ROOT


def create_app_project(directory, name, viewer):
    return create_starter_project(directory,name,'viewer' if viewer else 'app2d')


def create_starter_project(directory,name,kind):
    if kind not in ('2d', '3d', 'viewer', 'app2d', 'portable', 'sandbox'):
        raise ValueError('Unknown project template')
    target=Path(directory).expanduser().resolve()
    if target.exists():
        raise FileExistsError(f'Project folder already exists: {target}')
    target.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=target.parent,prefix='.new-project-') as tmp:
        path=create_project(Path(tmp)/target.name,name)
        manifest=load_manifest(path)
        manifest['editor']={'node_workflow':{'viewer':'all','app2d':'2d','portable':'2d','sandbox':'3d'}.get(kind, kind)}
        if kind=='sandbox':
            from .primitives import setup_sandbox
            setup_sandbox(path,manifest)
        elif kind in ('viewer', 'app2d', 'portable'):
            layout_id=setup_app(path,manifest,kind=='viewer')
            if kind=='portable':
                manifest['portable_app']={'layout':layout_id}
        elif kind == '2d':
            from .camera import default_camera
            manifest['editor']['scene_camera'] = 'layers'
            scene = default_scene()
            camera = default_camera()
            camera['projection'] = 'orthographic'
            scene['entities'].append(dict(id='camera', name='Camera', position=[0,0,10],
                                          rotation=[0,0,0], scale=[1,1,1], camera=camera))
            scene['active_camera'] = 'camera'
            save_json(path.parent/'scenes/main.json', scene)
        save_json(path,manifest)
        path.parent.rename(target)
    return target/path.name


def setup_app(path, manifest, viewer):
    scene = default_scene()
    mesh = 'assets/models/cube.gltf'
    if viewer:
        cube=json.loads((ROOT/'templates/games/isometric_snake_3d/assets/cube.gltf').read_text('utf-8'))
        cube['materials'][0]['pbrMetallicRoughness']['baseColorFactor']=[0.12,0.58,0.68,1]
        save_json(path.parent/mesh,cube)
        manifest['assets'] = [mesh]
        scene['entities'][0].update(name='Preview cube', mesh=mesh)
        content = f'''<div class="model-frame" ne-model="{mesh}"></div>
<div class="controls"><h2>Model viewer</h2><div>
<label for="name">Model label</label>'''
        style = '.model-frame { position:absolute; top:0; left:0; width:100%; height:78%; pointer-events:none; } .controls { display:flex; align-items:center; justify-content:space-between; position:absolute; bottom:0; left:0; right:0; max-height:30%; overflow:auto; background-color:#182531; padding:10px; }'
    else:
        scene['entities'] = []
        content = '''<div class="app-page"><h2>Workspace settings</h2><div class="card"><label for="name">Display name</label>'''
        style = ''
    fields = '''<input id="name" class="text" type="text" value="Workspace" maxlength="64" />
<input id="apply" class="button" type="button" value="Apply" ne-copy-from="name" ne-copy-to="status" />'''
    if viewer:
        fields+='</div>'
    fields+='<p class="notice" id="status">Ready</p>'
    if not viewer:
        fields += '''</div><div class="card"><label for="quality">Preview quality</label>
<select id="quality"><option value="balanced">Balanced</option><option value="high">High</option></select>
<label><input id="notifications" type="checkbox" class="checkbox" checked="checked" /> Notifications</label></div>'''
    asset = ui.new_asset('Model viewer' if viewer else 'Settings',
        '<rml><head><title>Application</title><style>' + APP_STYLE + style + '</style></head><body>' +
        content + fields + '\n<!-- widgets -->\n</div></body></rml>')
    scene['ui_assets'] = [asset]
    b = GraphBuilder()
    b.add('start','On Game Start')
    b.add('create','Create Widget',Template=asset['id'],Widget='app')
    b.add('apply','On Button Click',**{'Widget Filter':'app','Element Filter':'apply'})
    b.add('read','Get Widget Text',Widget='app',Element='name')
    b.add('status','Set Widget Text',Widget='app',Element='status')
    b.connect('start','Out','create','In')
    b.connect('apply','Out','status','In')
    b.connect('read','Value','status','Text')
    for node, pos in zip(b.graph['nodes'], [(0,0),(320,0),(0,200),(0,400),(320,200)]):
        node['position'] = pos
    b.compile(scene)
    save_json(path.parent/'scenes/main.json',scene)
    save_json(path.parent/'graphs/gameplay.json',b.graph)
    return asset['id']
