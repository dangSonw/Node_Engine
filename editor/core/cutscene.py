"""Scene-relative cues lowered to ordinary graph actions for both game hosts."""
from itertools import groupby

from .events import node_id
from .scene import entity_text, finite_number


# Leave room for the Delay when all cues share the same 256-node execution path.
MAX_CUES = 255
FIELDS = {
    'camera': {'camera'},
    'animation': {'entity', 'clip', 'loop'},
    'sound': {'sound', 'voice', 'loop'},
    'stop_sound': {'voice'},
    'marker': {'name'},
    'event': {'event'},
    'checkpoint': {'slot'},
}


def validate_cues(cues):
    """Check structure on load, allowing stale scene references to be repaired."""
    if not isinstance(cues, list) or len(cues) > MAX_CUES:
        raise ValueError(f'Cutscene requires a list of at most {MAX_CUES} cues')
    checkpoints = set()
    for row, cue in enumerate(cues, 1):
        label = f'Cutscene row {row}'
        kind = cue.get('kind') if isinstance(cue, dict) else None
        if not isinstance(kind, str) or kind not in FIELDS or set(cue) != FIELDS[kind] | {'time', 'kind'}:
            raise ValueError(f'{label}: invalid action or fields')
        if not finite_number(cue['time']) or cue['time'] < 0:
            raise ValueError(f'{label}: time must be finite and nonnegative')
        if 'loop' in cue and type(cue['loop']) is not bool:
            raise ValueError(f'{label}: loop must be boolean')
        if kind == 'event' and type(cue['event']) is not int:
            raise ValueError(f'{label}: select a project event')
        if kind == 'checkpoint':
            if cue['time'] in checkpoints:
                raise ValueError(f'{label}: only one checkpoint can run at a given time')
            checkpoints.add(cue['time'])
        for field in FIELDS[kind] - {'loop', 'event'}:
            limit = {'slot': 64, 'voice': 128}.get(field, 512)
            if not entity_text(cue[field], limit):
                raise ValueError(f'{label}: {field} requires text of up to {limit} UTF-8 bytes')


def check_targets(cues, scene, events, clips=None):
    entities = {e['id']: e for e in scene['entities']}
    sounds = {a['id'] for a in scene.get('audio_assets', [])}
    event_ids = {e['id'] for e in events}
    voices = set()
    for row, cue in sorted(enumerate(cues, 1), key=lambda item: item[1]['time']):
        label = f'Cutscene row {row}'
        kind = cue['kind']
        if kind == 'camera' and entities.get(cue['camera'], {}).get('camera') is None:
            raise ValueError(f'{label}: select a camera entity')
        if kind == 'animation':
            mesh = entities.get(cue['entity'], {}).get('mesh') or ''
            if not mesh.lower().endswith(('.gltf', '.glb')):
                raise ValueError(f'{label}: select an entity with a glTF or GLB mesh')
            if clips is not None and cue['clip'] not in clips.get(mesh, ()):
                raise ValueError(f'{label}: unknown clip {cue["clip"]} on {mesh}')
        if kind == 'sound':
            if cue['sound'] not in sounds:
                raise ValueError(f'{label}: select a scene sound')
            voices.add(cue['voice'])
        if kind == 'stop_sound' and cue['voice'] not in voices:
            raise ValueError(f'{label}: play voice {cue["voice"]} before stopping it')
        if kind == 'event' and cue['event'] not in event_ids:
            raise ValueError(f'{label}: select a project event')


def without_cutscene(scene):
    """Omit editor metadata from the static viewport and the compiled scene."""
    features = scene.get('features', {})
    if 'cutscene' not in features.get('3d', {}):
        return scene
    three_d = dict(features['3d'])
    del three_d['cutscene']
    return {**scene, 'features': {**features, '3d': three_d}}


def preview_ir(scene, document, cues, seconds, clips):
    """Reconstruct visual tracks at the playhead and schedule subsequent cuts."""
    from .builder import GraphBuilder
    from .dialogue import without_dialogue

    if not finite_number(seconds) or seconds < 0:
        raise ValueError('Preview time must be finite and nonnegative')
    validate_cues(cues)
    visual = [cue for cue in cues if cue['kind'] in ('camera', 'animation')]
    check_targets(visual, scene, (), clips)
    meshes = {e['id']: e.get('mesh') for e in scene['entities']}
    current = {}
    pending = []
    for cue in sorted(visual, key=lambda cue: cue['time']):
        if cue['time'] > seconds:
            pending.append(dict(cue, time=cue['time'] - seconds))
        else:
            # One camera track and one independent track per actor. Last tie wins.
            current[cue.get('entity')] = cue

    builder = GraphBuilder()
    for key in ('struct_definitions', 'enum_definitions', 'component_definitions'):
        if key in document:
            builder.graph[key] = document[key]
    for index, (entity, cue) in enumerate(current.items()):
        pending.append(dict(cue, time=0))
        if entity is None or seconds == cue['time']:
            continue
        length = clips[meshes[entity]][cue['clip']]
        elapsed = seconds - cue['time']
        offset = elapsed % length if cue['loop'] and length else min(elapsed, length)
        # On Game Start runs after the ordinary On Scene Loaded cutscene actions.
        start = builder.add(f'start_{index}', 'On Game Start')
        seek = builder.add(f'seek_{index}', 'Set Animation Time', Entity=entity, Time=offset)
        builder.connect(start, 'Out', seek, 'In')

    preview = without_dialogue(scene)
    features = preview.get('features', {})
    tracks = dict(features.get('3d', {}), cutscene=pending)
    return builder.compile(dict(preview, features={**features, '3d': tracks}))


def _action(cue, registry):
    kind = cue['kind']
    if kind == 'camera':
        return registry.by_name('Set Active Camera').id, dict(Camera=cue['camera'])
    if kind == 'animation':
        return registry.by_name('Play Animation').id, dict(Entity=cue['entity'], Clip=cue['clip'], Loop=cue['loop'])
    if kind == 'sound':
        return registry.by_name('Play Sound').id, dict(Sound=cue['sound'], Voice=cue['voice'], Loop=cue['loop'])
    if kind == 'stop_sound':
        return registry.by_name('Stop Sound').id, dict(Voice=cue['voice'])
    if kind == 'event':
        return node_id(cue['event'], 'broadcast'), {}
    if kind == 'checkpoint':
        return registry.by_name('Save Game').id, dict(Slot=cue['slot'])
    return registry.by_name('Print Log').id, dict(Message=cue['name'])


def with_cutscene(graph, scene, registry):
    cues = scene['features']['3d']['cutscene']
    check_targets(cues, scene, registry.event_definitions)
    nodes, links = list(graph['nodes']), list(graph['links'])
    used = {str(n['id']) for n in nodes}

    def add(name, type_id, values, previous=None):
        nid = name
        suffix = 0
        while nid in used:
            suffix += 1
            nid = f'{name}_{suffix}'
        used.add(nid)
        nodes.append(dict(id=nid, type=type_id, values=values))
        if previous is not None:
            links.append({'from': [previous, 'Out'], 'to': [nid, 'In']})
        return nid

    # Start delays together on scene entry to avoid accumulating frame rounding.
    # Fixed-width IDs keep handlers ordered even when a frame spans several cues.
    ordered = sorted(cues, key=lambda cue: cue['time'])
    # Scene Loaded precedes the startup Load Game boundary. Yield once on
    # checkpoint tracks so a successful restore replaces the fresh cue queue
    # before even a time-zero reward or Save Game can fire.
    resumable = any(cue['kind'] == 'checkpoint' for cue in cues)
    for index, (seconds, group) in enumerate(groupby(ordered, key=lambda cue: cue['time'])):
        prefix = f'cutscene_{index:03d}'
        previous = add(prefix, registry.by_name('On Scene Loaded').id, {})
        if seconds or resumable:
            previous = add(prefix + '_wait', registry.by_name('Delay').id, dict(Seconds=seconds), previous)
        for step, cue in enumerate(group):
            type_id, values = _action(cue, registry)
            previous = add(f'{prefix}_step_{step}', type_id, values, previous)
    return dict(graph, nodes=nodes, links=links)
