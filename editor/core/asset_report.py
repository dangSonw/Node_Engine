"""Project asset inventory, static consumers and model budgets."""
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET
from PySide6.QtGui import QImageReader
from .assets import model_document, model_resource_paths
from .projects import project_child
from .prefab_import import _mesh_slots


@dataclass
class AssetRecord:
    path: str
    size: int = 0
    triangles: int = 0
    dimensions: tuple = ()
    users: set = field(default_factory=set)
    dependencies: set = field(default_factory=set)
    problems: list = field(default_factory=list)


def model_triangles(doc):
    total=0
    accessors=doc.get('accessors',[])
    for mesh in doc.get('meshes',[]):
        for primitive in mesh['primitives']:
            index=primitive.get('indices',primitive['attributes']['POSITION'])
            if type(index) is not int or not 0<=index<len(accessors):
                raise ValueError('Invalid glTF accessor index')
            count=accessors[index]['count']
            if type(count) is not int or count<0: raise ValueError('Invalid glTF accessor count')
            mode=primitive.get('mode',4)
            if mode==4: total+=count//3
            elif mode in (5,6): total+=max(0,count-2)
    return total


def scene_references(scene):
    for entity in scene.get('entities',[]):
        yield entity.get('mesh'),entity.get('name',entity['id'])
    for prefab in scene.get('prefab_assets',[]):
        for entity in _mesh_slots([prefab]):
            yield entity.get('mesh'),prefab['name']
    for library in [scene,*scene.get('prefab_assets',[])]:
        for sprite in library.get('sprite_assets',[]):
            yield sprite.get('texture'),sprite['name']
    for sound in scene.get('audio_assets',[]):
        yield sound.get('file'),sound['name']
    for template in scene.get('ui_assets',[]):
        try: root=ET.fromstring(template['rml'])
        except ET.ParseError: continue
        for item in root.iter():
            if item.get('ne-model'): yield item.get('ne-model'),template['name']
            if item.tag=='img': yield item.get('src'),template['name']
    features=scene.get('features',{})
    for source, variant in features.get('3d', {}).get('lod', {}).get('models', {}).items():
        yield variant, f'LOD / {source}'
    yield features.get('3d',{}).get('environment',{}).get('atlas'),'Reflection probe'
    yield features.get('3d',{}).get('pbr',{}).get('normal_map'),'PBR'
    two=features.get('2d',{})
    for source in (two,two.get('tilemap',{})):
        for path in source.get('runtime_textures',[]): yield path,'Runtime texture'


def wired_spawn_meshes(graph):
    """Resolve String and Concat Strings nodes with literal inputs only."""
    nodes = {node['id']: node for node in graph.get('nodes', [])}
    strings = {key for key, node in nodes.items() if node.get('type') in (3003, 3052)}
    if not strings:
        return
    consumers = {}
    shared = set()
    for link in graph.get('links', []):
        source, output = link['from']
        target, port = link['to']
        strings.discard(target)  # A connected input can change at runtime.
        if output == 'Value' and port == 'Mesh' and nodes.get(target, {}).get('type') == 8010:
            consumers.setdefault(source, []).append(target)
        else:
            shared.add(source)
    for key, targets in consumers.items():
        if key not in strings:
            continue
        source = nodes[key]
        values = source.get('values', {})
        if source['type'] == 3003:
            path = values.get('Value')
        else:
            a, b = values.get('A', ''), values.get('B', '')
            path = a + b if isinstance(a, str) and isinstance(b, str) else None
        if isinstance(path, str) and path:
            yield source, path, targets, key in shared


def asset_report(root,manifest,documents):
    root=Path(root).resolve()
    records={}
    def record(path):
        if path not in records: records[path]=AssetRecord(path)
        return records[path]
    for path in (root/'assets').rglob('*'):
        if path.is_file(): record(path.relative_to(root).as_posix())
    for path in manifest.get('assets',[]):
        if isinstance(path,str): record(path).users.add('Project manifest')
    for sid,doc in documents.items():
        for path,owner in scene_references(doc['scene']):
            if path: record(path).users.add(f'{sid} / {owner}')
        lod = doc['scene'].get('features', {}).get('3d', {}).get('lod', {})
        for source, variant in lod.get('models', {}).items():
            record(source).dependencies.add(variant)
        for graph in (doc['graph'],*(f.get('graph',{}) for f in doc['graph'].get('functions',[]))):
            for node in graph.get('nodes',[]):
                path=node.get('values',{}).get('Mesh','')
                if node.get('type')==8010 and isinstance(path,str) and path:
                    record(path).users.add(f"{sid} / Spawn Entity / {node['id']}")
            for _, path, targets, _ in wired_spawn_meshes(graph):
                record(path).users.update(f'{sid} / Spawn Entity / {target}' for target in targets)
    pending=list(records)
    for relative in pending:
        entry=records[relative]
        try:
            path=project_child(root,relative)
            if not path.is_file():
                entry.problems.append('File missing')
                continue
            entry.size=path.stat().st_size
            if path.suffix.lower() in ('.glb','.gltf'):
                doc=model_document(path)
                for child in model_resource_paths(path,doc):
                    name=child.relative_to(root).as_posix()
                    if name not in records: pending.append(name)
                    record(name).users.add(relative)
                    entry.dependencies.add(name)
                    if not child.is_file(): entry.problems.append('Missing '+name)
                entry.triangles=model_triangles(doc)
            elif path.suffix.lower() in ('.png','.jpg','.jpeg'):
                reader=QImageReader(str(path))
                size=reader.size()
                if not size.isValid(): entry.problems.append(reader.errorString())
                else: entry.dimensions=(size.width(),size.height())
        except (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError) as error:
            entry.problems.append(str(error))
    return records
