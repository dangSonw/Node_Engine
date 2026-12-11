"""Recreate the distributed native example in a new directory, preserving editor edits."""
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import json
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from editor.core.camera import default_camera
from editor.core.document import save_json
from editor.core.physics import default_body
from editor.core.projects import project_snapshot, compile_project
from environment import bake_sky
from native_graph import make_graph

def build(destination):
    source=Path(__file__).resolve().parents[1]
    if destination.exists() and any(destination.iterdir()):
        raise ValueError('Generate into an empty directory to preserve edited transforms and graphs.')
    destination.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory() as tmp:
        geom=Path(tmp)/'layout.json'
        subprocess.run(['node',str(source/'authoring/models.cjs'),str(geom),str(destination)],check=True)
        data=json.loads(geom.read_text('utf8'))
    scan='assets/models/boulder-scan.glb'
    shutil.copy2(source/scan,destination/scan)
    shutil.copy2(source/'assets/CREDITS.md',destination/'assets/CREDITS.md')
    data['models'].append(scan)
    entities=data['entities']
    for e in entities:
        if e['id'].startswith('rock_') and e.get('mesh')=='assets/models/granite-1.glb':
            e['mesh']=scan
    camera=dict(id='camera',name='Walk camera',position=[0,2.95,10.8],rotation=[-5.15,0,0],scale=[1,1,1],
                camera=dict(default_camera(),fov=47.,near=.08,far=380.))
    entities.insert(0,camera)
    bed=next(e for e in entities if e['id']=='bed')
    part=dict(shape='mesh',position=[0,0,0],rotation=[0,0,0,1],radius=.5,half_height=.5,
              half_extents=[1,1,1],**data['floor'])
    bed['rigid_body']=dict(default_body(),shape='mesh',motion='static',parts=[part],mask=1)
    from editor.core.exploration import BOUNDS
    from editor.core.landscape import mesh_signature
    signatures={}
    for e in entities:
        tree=e.get('parent')=='trees'
        rock=e['id'].startswith('rock_')
        if tree or rock:
            e['layer']=1
            # Trunks leave room to walk under the foliage. Boulders block at foot height.
            e['rigid_body']=dict(default_body(),shape='box',motion='static',mask=2,
                                 half_extents=[.23,2.,.23] if tree else [.82,.54,.65])
        if e.get('rigid_body') and e.get('mesh'):
            path=e['mesh']
            if path not in signatures: signatures[path]=mesh_signature(destination,path)
            e['collider_source']=signatures[path]
    native=dict(atmosphere=dict(preset='Dawn',fog=.55,cycle_seconds=0,step_variable='sky_step'),
        lod=dict(radius=27.,models={f'assets/models/spruce-close-{i}.glb':f'assets/models/spruce-{i}.glb' for i in range(1,4)}),
        post_process=dict(enabled=True,fxaa=True,bloom=.04,exposure=-.26,saturation=1.05,contrast=1.04),
        presentation=dict(fps=30,vsync=True,play_settings=True),wind=dict(gust_variable='gust_time',tag='wind',strength=.105,speed=2.4),environment=bake_sky(destination),lights=[
        dict(kind='directional',direction=[.345,.225,-1],color=[1,.86,.65],intensity=2.9,casts_shadow=True),
        dict(kind='directional',direction=[-.34,.71,.44],color=[.76,.86,1.],intensity=1.55)],
        pbr=dict(metallic=0.,roughness=.94),shadows=dict(distance=39,bias=.001,debug=0),
        water=dict(ripple_detail=1.,entity='lake',mode='Gerstner',extent=37.,period=4.3,amplitude=.045,speed=.87,foam=.08,draft=.30,seed=42,bodies=[]),
        reflections=dict(entity='lake',planar=True,ssr=False,strength=.32,temporal=.20,thickness=.09))
    native['lod']['screen_pixels']={}
    for near,far,pixels in [
        *((f'spruce-{i}',f'spruce-far-{i}',100) for i in range(1,4)),
        *((s+'-patch',s+'-patch-far',68) for s in ('grass','daisy','buttercup','cattail','lupine')),
    ]:
        near='assets/models/'+near+'.glb'
        native['lod']['models'][near]='assets/models/'+far+'.glb'
        native['lod']['screen_pixels'][near]=pixels
    ridges='assets/models/alpine-ridges.glb'
    native['lod']['models'][ridges]='assets/models/alpine-ridges-far.glb'
    native['lod']['screen_pixels'][ridges]=3000
    native['lod']['front_to_back']=True
    native['lod']['models'][scan]='assets/models/granite-1.glb'
    native['lod']['screen_pixels'][scan]=150
    native['shadows']['refresh_hz']=15
    native['reflections']['refresh_hz']=15
    native['water']['bed_depth_range']=4.
    native['reflections'].update(water_fresnel=True,strength=.85)
    keys=lambda neg,pos:dict(negative=neg,positive=pos)
    axes=dict(strafe=keys(['A'],['D']),walk=keys(['W'],['S']),yaw=keys(['Right'],['Left']),pitch=keys(['Down'],['Up']))
    scene=dict(entities=entities,variables={'look_lock':0.,'sky_step':0.,'gust_time':-10.,'eye_height':1.58,**{'walk_'+k:v for k,v in BOUNDS.items()}},active_camera='camera',
               input=dict(version=1,axes=axes,actions={}),features={'3d':native})
    project=json.loads((source/'Willowmere.nen').read_text('utf8'))
    project.pop('portable_app',None)
    project.update(editor={'node_workflow':'3d'},assets=data['models']+[native['environment']['atlas']],
                   game_window=dict(title='Willowmere',width=1280,height=720,mode='Windowed',menu=True,icon=''))
    save_json(destination/'graphs/gameplay.json',make_graph())
    save_json(destination/'scenes/main.json',scene)
    path=destination/'Willowmere.nen'
    save_json(path,project)
    compile_project(project_snapshot(path))
    print(f'{len(entities)} editable entities, {len(data["models"])} glTF models; native graph validated.')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('destination',type=Path)
    build(parser.parse_args().destination.resolve())
