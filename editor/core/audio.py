"""Scene sound assets; decoding is validated by the native SDL_mixer at preview/build runtime."""
from copy import deepcopy
from pathlib import Path, PurePosixPath
import re
import shutil
import uuid
from .scene import asset_path, entity_text, finite_number

EXTENSIONS = ('.wav', '.ogg', '.mp3', '.flac')
MAX_CONTACT_SOUNDS = 32


def new_asset(file, name='Sound'):
    return dict(version=1, type='sound', id=uuid.uuid4().hex, name=name, file=file)


def validate_assets(values):
    if not isinstance(values, list) or len(values)>1024:
        raise ValueError('At most 1024 sound assets are allowed')
    result = {}
    for a in values:
        if not isinstance(a, dict) or set(a) != {'version','type','id','name','file'}:
            raise ValueError('Invalid sound asset fields')
        if type(a['version']) is not int or a['version']!=1 or a['type']!='sound':
            raise ValueError('Unsupported sound version/type')
        sid = a['id']
        if not isinstance(sid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,48}',sid) or sid in result:
            raise ValueError('Invalid or duplicate sound ID')
        if not entity_text(a['name'],512): raise ValueError('Invalid sound name')
        path = PurePosixPath(asset_path(a['file']))
        if (not entity_text(a['file'],4096) or ':' in a['file'] or path.as_posix()!=a['file'] or
                path.parts[0]!='assets' or path.suffix.lower() not in EXTENSIONS):
            raise ValueError('Sound requires a WAV, Ogg, MP3 or FLAC file inside project assets')
        result[sid] = a
    return result


def scene_assets(scene):
    return list(validate_assets(scene.get('audio_assets',[])).values())


def contact_sounds(scene):
    return scene.get('features', {}).get('gameplay', {}).get('contact_sounds', [])


def validate_spatial_audio(config, entities):
    if not isinstance(config, dict) or set(config) != {'limit', 'voices'}:
        raise ValueError('Spatial audio needs limit and voices')
    if type(config['limit']) is not int or not 1 <= config['limit'] <= 256:
        raise ValueError('Spatial voice limit must be an integer between 1 and 256')
    voices = config['voices']
    if not isinstance(voices, dict) or len(voices) > 256:
        raise ValueError('At most 256 spatial voices are allowed')
    fields = {'source', 'listener', 'near', 'far', 'blocked_gain', 'mask', 'pan', 'fade'}
    for key, route in voices.items():
        if not entity_text(key, 128) or not isinstance(route, dict) or set(route) != fields:
            raise ValueError('Invalid spatial voice or settings')
        for binding in ('source', 'listener'):
            if not entity_text(route[binding], 128) or route[binding] not in entities:
                raise ValueError(f'{key} needs an existing {binding} entity')
        if type(route['mask']) is not int or not 0 <= route['mask'] <= 0xffffffff:
            raise ValueError('Spatial occlusion needs a 32-bit layer mask')
        if not all(finite_number(route[k]) for k in ('near','far','blocked_gain','pan','fade')):
            raise ValueError('Expected finite spatial voice settings')
        if not 0 <= route['near'] < route['far'] <= 1e7:
            raise ValueError('Use 0 <= near < far <= 10000000')
        if not 0 <= route['blocked_gain'] <= 1 or not 0 <= route['pan'] <= 1 or not 0 <= route['fade'] <= 60:
            raise ValueError('Use blocked_gain and pan in 0–1 and fade in 0–60 seconds')


def validate_contact_sounds(rules, assets):
    if not isinstance(rules, list) or len(rules) > MAX_CONTACT_SOUNDS:
        raise ValueError(f'At most {MAX_CONTACT_SOUNDS} contact sounds are allowed')
    pairs = set()
    for rule in rules:
        if not isinstance(rule, dict) or set(rule) != {'first', 'second', 'dry', 'wet', 'min_speed', 'volume'}:
            raise ValueError('Invalid contact sound fields')
        for surface in (rule['first'], rule['second']):
            if surface is None:
                continue
            if (not isinstance(surface, list) or len(surface) != 2 or
                    not all(finite_number(n) for n in surface) or
                    not 0 <= surface[0] <= 10 or not 0 <= surface[1] <= 1):
                raise ValueError('Contact surface requires friction 0–10 and restitution 0–1')
        pair = frozenset(tuple(rule[key] or ()) for key in ('first', 'second'))
        if pair in pairs:
            raise ValueError('Duplicate contact surface pair')
        pairs.add(pair)
        for key in ('dry', 'wet'):
            sid = rule[key]
            if not isinstance(sid, str) or (sid not in assets and (key == 'dry' or sid)):
                raise ValueError(f'Choose a valid {key} contact sound')
        if not finite_number(rule['min_speed']) or not .01 <= rule['min_speed'] <= 10000:
            raise ValueError('Minimum contact speed must be between 0.01 and 10000')
        if not finite_number(rule['volume']) or not 0 <= rule['volume'] <= 1:
            raise ValueError('Contact volume must be between 0 and 1')


def put_asset(scene, asset):
    from .scene import validate_scene
    validate_assets([asset]); result=deepcopy(scene)
    values={a['id']:a for a in scene_assets(result)}; values[asset['id']]=deepcopy(asset)
    result['audio_assets']=list(values.values())
    return validate_scene(result)


def import_sound(scene, project_root, source):
    root, source = Path(project_root).resolve(), Path(source).resolve()
    if source.suffix.lower() not in EXTENSIONS or not source.is_file() or not 0<source.stat().st_size<=64*1024*1024:
        raise ValueError('Sound requires WAV, Ogg, MP3 or FLAC of at most 64 MiB')
    asset = new_asset('',source.stem)
    relative=Path('assets/audio')/(asset['id']+source.suffix.lower())
    target=root/relative
    if not target.resolve().is_relative_to(root/'assets'):
        raise ValueError('Sound destination escapes project assets')
    asset['file']=relative.as_posix(); result=put_asset(scene,asset)
    target.parent.mkdir(parents=True,exist_ok=True)
    with source.open('rb') as src, target.open('xb') as dst: shutil.copyfileobj(src,dst)
    return result,asset['id']
