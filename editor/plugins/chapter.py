"""NodeSCP authoring for the active scene's timeline and branching dialogue."""
from copy import deepcopy
from threading import Event

from editor.core.animation_clips import project_clips
from editor.core.cutscene import FIELDS, MAX_CUES, check_targets, validate_cues
from editor.core.dialogue import MAX_CHOICES, MAX_LINES, condition_values, with_dialogue
from editor.core.events import MAX_EVENT_ID, MIN_EVENT_ID, with_events


CHAPTER_SCHEMA = dict(
    event=dict(min_id=MIN_EVENT_ID, max_id=MAX_EVENT_ID, parameter='name type default?'),
    cutscene=dict(max_cues=MAX_CUES, fields={kind: ['time', 'kind', *sorted(fields)]
                                            for kind, fields in FIELDS.items()}),
    dialogue=dict(version=1, max_lines=MAX_LINES, max_choices=MAX_CHOICES,
                  fields='version entry output lines', line='id speaker text choices',
                  choice='label target condition? otherwise?'),
)


def add_event(graph, registry, args):
    """Expose the new event family to later operations without touching the editor registry."""
    parameters = args.get('parameters', [])
    if not isinstance(parameters, list) or any(
            not isinstance(p, dict) or p.keys() - {'name', 'type', 'default'} for p in parameters):
        raise ValueError('Expected event parameters with name, type and optional default')
    definition = dict(id=args['id'], name=args['name'], parameters=deepcopy(parameters))
    definitions = graph.setdefault('event_definitions', [])
    definitions.append(definition)
    return with_events(registry, definitions)


def read_chapter(scene, events):
    features = scene.get('features', {})
    entities = scene['entities']
    return dict(
        cues=deepcopy(features.get('3d', {}).get('cutscene', [])),
        dialogue=deepcopy(features.get('gameplay', {}).get('dialogue')),
        cameras=[e['id'] for e in entities if e.get('camera') is not None],
        actors=[dict(id=e['id'], mesh=e['mesh']) for e in entities
                if (e.get('mesh') or '').lower().endswith(('.glb', '.gltf'))],
        sounds=[dict(id=s['id'], name=s['name']) for s in scene.get('audio_assets', [])],
        events=[dict(id=e['id'], name=e['name']) for e in events],
        conditions=condition_values(scene),
    )


def set_cutscene(scene, cues):
    validate_cues(cues)
    if cues:
        scene.setdefault('features', {}).setdefault('3d', {})['cutscene'] = deepcopy(cues)
    else:
        scene.get('features', {}).get('3d', {}).pop('cutscene', None)


def check_timeline_clips(scene, previous, operations, events, assets):
    """Check final bindings, including clips created in this same uncommitted batch."""
    cues = scene.get('features', {}).get('3d', {}).get('cutscene', [])
    actors = {cue['entity'] for cue in cues if cue['kind'] == 'animation'}
    if not actors:
        return

    def bindings(document):
        return {e['id']: e.get('mesh') for e in document['entities'] if e['id'] in actors}

    current = bindings(scene)
    if not any(op['op'] == 'cutscene.set' for op in operations) and current == bindings(previous):
        return
    names = dict(assets.animations.staged_clips)
    models = set(current.values()) - names.keys()
    clips, errors = project_clips(assets.root, sorted(models), Event())
    if errors:
        raise ValueError('Cutscene: ' + errors[0])
    for clip in clips:
        names.setdefault(clip.model, set()).add(clip.name)
    check_targets(cues, scene, events, names)


def set_dialogue(scene, story):
    # Use the dialog's validation, variable reservation and widget conflict check.
    updated = with_dialogue(scene, story)
    if story is not None:
        if story.keys() - {'version', 'entry', 'output', 'lines'}:
            raise ValueError('Unknown dialogue fields')
        for line in story['lines']:
            if line.keys() - {'id', 'speaker', 'text', 'choices'}:
                raise ValueError(f'Unknown fields on dialogue line {line["id"]}')
            for choice in line['choices']:
                if choice.keys() - {'label', 'target', 'condition', 'otherwise'}:
                    raise ValueError(f'Unknown choice fields on dialogue line {line["id"]}')
    scene.update(updated)
