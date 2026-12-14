"""Scene animation and contact metadata, with recipes lowered to existing graph nodes."""
from hashlib import sha256
import re

from editor.core import audio
from editor.core.animation_clips import model_clips
from editor.core.physics import SURFACE_PRESETS
from editor.core.projects import project_child
from editor.core.scene import entity, entity_text, finite_number
from .animation import model_source

OPERATIONS = {
    'motion.states': 'id states',
    'motion.drive': 'id speed idle? walk? run? walk_at? run_at? blend? after? port?',
    'motion.notify': 'id clip name time',
    'audio.contact': 'first second dry wet? min_speed? volume?',
    'audio.put': 'id file name?',
    'audio.distance': 'voice source listener near? far? volume? after? port?',
    'audio.spatial': 'voice source listener near? far? blocked_gain? mask? pan? fade?',
    'audio.unbind': 'voice',
    'audio.limit': 'limit',
    'audio.cue': 'sound after voice? volume? cooldown? port?',
}
POSITIONAL = {
    'motion.drive': 'id speed idle walk run',
    'audio.cue': 'sound after voice',
    'audio.contact': 'first second dry wet',
    'audio.distance': 'voice source listener near far',
    'audio.spatial': 'voice source listener near far',
}


def _number(value, low, high):
    if not finite_number(value) or not low <= value <= high:
        raise ValueError(f'Expected a number from {low} to {high}')
    return value


def _surface(scene, value):
    if value is None or value == 'Any':
        return None
    if isinstance(value, list):
        return value
    surface = SURFACE_PRESETS.get(value)
    if surface is None:
        surface = entity(scene, value).get('rigid_body')
    if not surface:
        raise ValueError('Use a rigid body, surface preset, [friction,restitution] or Any')
    return [surface['friction'], surface['restitution']]


def _contact(scene, args):
    first, second = [_surface(scene, args[k]) for k in ('first','second')]
    rules = scene.setdefault('features', {}).setdefault('gameplay', {}).setdefault('contact_sounds', [])
    rule = next((r for r in rules if (r['first'],r['second']) in ((first,second),(second,first))), None)
    if rule is None:
        rule = dict(first=first, second=second, wet='', min_speed=.5, volume=1.)
        # Runtime tests rules in order. Insert a specific pair before a broader fallback.
        wildcards = (first is None) + (second is None)
        index = next((i for i,r in enumerate(rules)
                      if (r['first'] is None) + (r['second'] is None) > wildcards), len(rules))
        rules.insert(index, rule)
    rule.update({k: args[k] for k in ('dry','wet','min_speed','volume') if k in args})
    audio.validate_contact_sounds(rules, audio.validate_assets(scene.get('audio_assets', [])))
    return dict(rule)


def _source(args):
    name, port = args.get('after','update'), args.get('port')
    if not entity_text(name, 256):
        raise ValueError('Expected the ID of an execution source')
    if port is None:
        return f'ref({name!r})'
    if not isinstance(port, str) or not re.fullmatch('[a-zA-Z_][a-zA-Z0-9_]*', port):
        raise ValueError('Expected an output port name')
    return f'ref({name!r}).{port}'


def _slot(scene, kind, key, initial):
    digest = sha256(key.encode('utf8')).hexdigest()[:16]
    name = f'ne_{kind}_{digest}'
    if name in scene['variables']:
        raise ValueError(f'Variable {name} already exists. Edit the existing graph or choose a new ID.')
    scene['variables'][name] = initial
    return name


def _sound_graph(scene, args):
    voice = args.get('voice', args.get('sound'))
    if not entity_text(voice, 128):
        raise ValueError('Expected a voice name')
    source = _source(args)
    gain = _number(args.get('volume', 1.), 0, 1)
    if args['op'] == 'audio.distance':
        emitter, listener = [entity(scene, args[k])['id'] for k in ('source','listener')]
        near = _number(args.get('near',1.), 0, 1e9)
        far = _number(args.get('far',25.), 0, 1e9)
        if far <= near:
            raise ValueError('Use far > near')
        distance = f'distance(getworldposition({emitter!r}),getworldposition({listener!r}))'
        level = 'ne_volume_' + sha256(voice.encode('utf8')).hexdigest()[:16]
        # Only change gain when needed. Repeating writes inflate the audio checkpoint journal.
        return (f'{level}=ease({distance},{near},{far},{gain},0)\n'
                f'(({source}>>branch(issoundplaying({voice!r}))).true'
                f'>>branch(not nearlyequal(getsoundvolume({voice!r}),{level},.0001))).true'
                f'>>volume({voice!r},{level})')
    sound = args['sound']
    if sound not in audio.validate_assets(scene.get('audio_assets', [])):
        raise ValueError('Select an existing audio asset')
    cooldown = _number(args.get('cooldown',0), 0, 86400)
    if cooldown:
        until = _slot(scene, 'cue', voice, 0.)
        source = f'({source}>>branch(time()>=get({until!r}))).true>>set({until!r},time()+{cooldown})'
    return f'{source}>>sound({sound!r},{voice!r},False,{gain})'


def _drive(scene, args, states):
    actor = args['id']
    speed = args['speed']
    if not entity_text(speed, 512) or not finite_number(scene['variables'].get(speed)):
        raise ValueError('Choose an existing float speed variable')
    walk = _number(args.get('walk_at', .1), 0, 1e9)
    run = _number(args.get('run_at', 4.), 0, 1e9)
    if walk >= run:
        raise ValueError('Use walk_at < run_at')
    blend = _number(args.get('blend', .2), 0, 60)
    slot = _slot(scene,'motion',actor,-1.)
    idle_state, walk_state, run_state = states
    speed_node, mode = slot + '_speed', slot + '_mode'
    # Graph expressions are evaluated on demand. Use the new slot after the write.
    return (f'{speed_node}=abs(get({speed!r}))\n'
            f'{mode}=select({speed_node}<{walk},0,select({speed_node}<{run},1,2))\n'
            f'({_source(args)}>>branch({mode}!=get({slot!r}))).true>>set({slot!r},{mode})'
            f'>>setanimationstate({actor!r},selectstring(get({slot!r})<1,{idle_state!r},'
            f'selectstring(get({slot!r})<2,{walk_state!r},{run_state!r})),{blend})')


def _spatial(scene, args):
    section = scene.setdefault('features', {}).setdefault('3d', {})
    config = section.setdefault('spatial_audio', {'voices': {}, 'limit': 256})
    routes = config['voices']
    voice = args.get('voice')
    if args['op'] == 'audio.limit':
        config['limit'] = args['limit']
    elif args['op'] == 'audio.unbind':
        if voice not in routes:
            raise ValueError('Choose an existing spatial voice')
        del routes[voice]
    else:
        route = routes.setdefault(voice, dict(near=1., far=25., blocked_gain=.25,
                                              mask=0xffffffff, pan=1., fade=.02))
        route.update({k:v for k,v in args.items() if k not in ('op','voice')})
    audio.validate_spatial_audio(config, {item['id'] for item in scene['entities']})
    if not routes and config['limit'] == 256:
        del section['spatial_audio']
    return dict(limit=config['limit'], voice=voice, settings=dict(routes.get(voice, {})))


def apply_operation(scene, args):
    op = args['op']
    if op in ('audio.spatial','audio.unbind','audio.limit'):
        return _spatial(scene, args)
    if op == 'audio.contact':
        return _contact(scene, args)
    if op == 'audio.put':
        key = args['id']
        if key in scene.get('library_assets', {}):
            raise ValueError('Use assets.reimport for a library sound')
        items = scene.setdefault('audio_assets', [])
        asset = next((s for s in items if s['id']==key), None)
        if asset is None:
            asset = dict(audio.new_asset(args['file'],key), id=key)
            items.append(asset)
        asset.update(file=args['file'], name=args.get('name',asset['name']))
        audio.validate_assets(items)
        return dict(asset)
    if op in ('audio.cue','audio.distance'):
        return dict(code=_sound_graph(scene,args))
    actor = entity(scene,args['id'])
    if not actor.get('mesh'):
        raise ValueError('Select an entity with a model')
    animation = scene.setdefault('features',{}).setdefault('3d',{}).setdefault('animation',{})
    if op == 'motion.notify':
        entries = animation.setdefault('notifies',[])
        notify = {k:args[k] for k in ('name','clip','time')}
        if notify not in entries:
            entries.append(notify)
        return dict(notify)
    states = animation.setdefault('states', {})
    if op == 'motion.drive':
        names = [f"{actor['id']}.{name}" for name in ('Idle','Walk','Run')]
        if any(key in states for key in names):
            raise ValueError('Existing driver states. Change clips using motion.states')
        values = {key:args.get(s,s.title()) for s,key in zip(('idle','walk','run'),names)}
        result = dict(code=_drive(scene,args,names))
    else:
        values = args['states']
        if not isinstance(values,dict) or not values:
            raise ValueError('Provide at least one state')
        result = {}
    for key, definition in values.items():
        if isinstance(definition,dict):
            _number(definition.get('speed',1.), -100, 100)
        states[key] = definition
    return dict(result, states=list(values))


def check_assets(scene, operations, assets):
    """Validate the final model binding, including uncommitted import and clip edits."""
    clips = {}
    for args in operations:
        if args['op'] == 'audio.put':
            path = project_child(assets.root,args['file'])
            if (not path.is_relative_to(assets.root.resolve()/'assets') or not path.is_file()
                    or not 0 < path.stat().st_size <= 64*1024*1024):
                raise ValueError('Choose a sound file up to 64 MiB under project assets')
        if not args['op'].startswith('motion.'):
            continue
        item = entity(scene,args['id'])
        mesh = item.get('mesh')
        if not mesh:
            raise ValueError('Motion requires an entity with an animated model')
        if mesh not in clips:
            if mesh in assets.animations.staged_clips:
                clips[mesh] = assets.animations.staged_clips[mesh]
            else:
                clips[mesh] = {c.name:c.duration for c in model_clips(model_source(assets.root,item),mesh)}
        if args['op'] == 'motion.notify':
            names = [args['clip']]
        else:
            states = scene['features']['3d']['animation']['states']
            keys = args.get('states') or [f"{item['id']}.{name}" for name in ('Idle','Walk','Run')]
            names = [states[k] if isinstance(states[k],str) else states[k]['clip'] for k in keys]
        for name in names:
            if name not in clips[mesh]:
                raise ValueError(f'Unknown clip {name} for {item["id"]}. Use animation.read.')
            duration = clips[mesh][name]
            if args['op'] == 'motion.notify' and args['time'] > duration:
                raise ValueError('Notify time exceeds the clip duration')
