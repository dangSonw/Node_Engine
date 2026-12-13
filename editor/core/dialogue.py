"""Lower a scene dialogue to ordinary widgets, button events and variable nodes."""
from copy import deepcopy
from html import escape
import re

from .data_types import variable_name_valid
from .scene import entity_text
from .ui import validate_assets


WIDGET = 'ne_dialogue'
MAX_LINES = 64
MAX_CHOICES = 4


def valid_id(key):
    return isinstance(key, str) and bool(re.fullmatch(r'[A-Za-z0-9_-]{1,32}', key))


def starter(scene):
    name = 'dialogue_line'
    while name in scene['variables']:
        name += '_'
    return dict(version=1, output=name, entry='arrival', lines=[
        dict(id='arrival', speaker='Mira', text='The last ferry is leaving. Where should we go?', choices=[
            dict(label='Board the ferry', target='island'),
            dict(label='Stay in the village', target='village'),
        ]),
        dict(id='island', speaker='Mira', text='The island lights guide us home.', choices=[]),
        dict(id='village', speaker='Mira', text='We light the old lantern together.', choices=[]),
    ])


def condition_values(scene):
    return {name: item['value'] for name, item in scene['variables'].items()
            if isinstance(item, dict) and item.get('type') == 'bool'
            and scene.get('variable_scopes', {}).get(name) != 'entity'}


def _reachable(start, edges):
    reached = set()
    pending = list(start)
    while pending:
        line = pending.pop()
        if line not in reached:
            reached.add(line)
            pending.extend(edges[line])
    return reached


def validate_dialogue(dialogue, scene):
    if not isinstance(dialogue, dict) or type(dialogue.get('version')) is not int or dialogue['version'] != 1:
        raise ValueError('Unsupported dialogue version.')
    output = dialogue.get('output')
    if not variable_name_valid(output):
        raise ValueError('Enter a string variable for the current line.')
    existing = scene['variables'].get(output, {})
    if (not isinstance(existing, dict) or existing.get('type', 'string') != 'string'
            or scene.get('variable_scopes', {}).get(output) == 'entity'):
        raise ValueError(f'{output} must be a scene or global string variable.')
    lines = dialogue.get('lines')
    if not isinstance(lines, list) or not 1 <= len(lines) <= MAX_LINES:
        raise ValueError(f'Enter 1 to {MAX_LINES} dialogue lines.')
    edges = {}
    for line in lines:
        key = line.get('id') if isinstance(line, dict) else None
        if not valid_id(key) or key in edges:
            raise ValueError(f'Use a unique line ID with 1–32 letters, digits, hyphens or underscores: {key}')
        if line.get('speaker') != '' and not entity_text(line.get('speaker'), 128):
            raise ValueError(f'{key} needs a speaker name under 129 bytes or a blank speaker.')
        if not entity_text(line.get('text'), 1024):
            raise ValueError(f'{key} needs a line of text of up to 1,024 UTF-8 bytes.')
        if not isinstance(line.get('choices'), list) or len(line['choices']) > MAX_CHOICES:
            raise ValueError(f'{key} supports up to {MAX_CHOICES} choices.')
        edges[key] = set()
    entry = dialogue.get('entry')
    if not isinstance(entry, str) or entry not in edges:
        raise ValueError('Select a valid opening line.')
    conditions = condition_values(scene)
    reverse = {key: set() for key in edges}
    for line in lines:
        key = line['id']
        for choice in line['choices']:
            if not isinstance(choice, dict) or not entity_text(choice.get('label'), 160):
                raise ValueError(f'{key} needs a label for every choice (up to 160 UTF-8 bytes).')
            targets = [choice.get('target')]
            if 'condition' in choice:
                name = choice['condition']
                if not isinstance(name, str) or name not in conditions:
                    raise ValueError(f'{key} needs a scene or global Boolean variable for {name}.')
                targets.append(choice.get('otherwise'))
            elif 'otherwise' in choice:
                raise ValueError(f'{key} needs a condition for the alternate route.')
            for target in targets:
                if not isinstance(target, str) or target not in edges:
                    raise ValueError(f'{key} points to a missing line: {target}')
                edges[key].add(target)
                reverse[target].add(key)
    unreachable = edges.keys() - _reachable([entry], edges)
    if unreachable:
        raise ValueError('Unreachable lines: ' + ', '.join(sorted(unreachable)))
    endings = [key for key in edges if not edges[key]]
    trapped = edges.keys() - _reachable(endings, reverse)
    if trapped:
        raise ValueError('No route to an ending from: ' + ', '.join(sorted(trapped)))


_STYLE = """<rml><head><style>
body { width: 100%; height: 100%; font-family: node-ui; color: #ffffff; font-size: 17px; }
#dialogue { position: absolute; bottom: 4%; left: 6%; width: 84%;
    padding: 14px; background-color: #101d2bef; }
p { display: block; margin: 0 0 8px; }
#speaker { color: #9cdbef; }
input { display: block; width: 100%; height: 34px; margin-top: 5px;
    background-color: #27435a; text-align: center; }
input:hover { background-color: #386780; }
</style></head><body><div id="dialogue">"""


def template(line):
    markup = [_STYLE]
    if line['speaker']:
        markup.append(f'<p id="speaker">{escape(line["speaker"])}</p>')
    markup.append(f'<p id="line">{escape(line["text"])}</p>')
    for i, choice in enumerate(line['choices'] or [{'label': 'Close'}]):
        button = f'pick_{line["id"]}_{i}'
        markup.append(f'<input id="{button}" type="button" value="{escape(choice["label"])}" />')
    markup.append('</div></body></rml>')
    return dict(version=1, type='ui', name='Dialogue ' + line['id'],
                id='dialogue_' + line['id'], rml=''.join(markup))


def with_dialogue(scene, dialogue):
    """Create an independent scene edit and reserve the output variable for node authoring."""
    if dialogue is None:
        return deepcopy(without_dialogue(scene))
    validate_dialogue(dialogue, scene)
    _assets(scene, dialogue)
    result = deepcopy(scene)
    result.setdefault('features', {}).setdefault('gameplay', {})['dialogue'] = deepcopy(dialogue)
    result['variables'].setdefault(dialogue['output'], {'type': 'string', 'value': ''})
    return result


def without_dialogue(scene):
    """The static editor viewport and compiled game do not need authoring data."""
    if 'dialogue' not in scene.get('features', {}).get('gameplay', {}):
        return scene
    gameplay = dict(scene['features']['gameplay'])
    del gameplay['dialogue']
    return dict(scene, features=dict(scene['features'], gameplay=gameplay))


def _assets(scene, story):
    assets = [*scene.get('ui_assets', []), *(template(line) for line in story['lines'])]
    validate_assets(assets)
    return assets


def lower_dialogue(graph, scene, registry):
    story = scene['features']['gameplay']['dialogue']
    validate_dialogue(story, scene)
    assets = _assets(scene, story)
    variables = dict(scene['variables'])
    variables.setdefault(story['output'], {'type': 'string', 'value': ''})
    nodes, links = list(graph['nodes']), list(graph['links'])
    used = {str(n['id']) for n in nodes}

    def add(name, action, **values):
        key = name
        suffix = 0
        while key in used:
            suffix += 1
            key = f'{name}_{suffix}'
        used.add(key)
        nodes.append(dict(id=key, type=registry.by_name(action).id, values=values))
        return key

    def connect(source, port, target, socket='In'):
        links.append({'from': [source, port], 'to': [target, socket]})

    def visit(source, port, target):
        prefix = f'{source}_{port}'
        display = add(prefix + '_show', 'Create Widget', Template='dialogue_' + target, Widget=WIDGET)
        store = add(prefix + '_line', 'Set String Variable', Name=story['output'], Value=target)
        connect(source, port, display)
        connect(display, 'Out', store)

    start = add('ne_story_load', 'On Scene Loaded')
    visit(start, 'Out', story['entry'])
    for line in story['lines']:
        for i, choice in enumerate(line['choices'] or [None]):
            button = f'pick_{line["id"]}_{i}'
            event = add('ne_story_' + button, 'On Button Click',
                        **{'Widget Filter': WIDGET, 'Element Filter': button})
            close = add(event + '_close', 'Destroy Widget', Widget=WIDGET)
            connect(event, 'Out', close)
            if choice is None:
                continue
            if 'condition' in choice:
                get = add(event + '_flag', 'Get Boolean Variable', Name=choice['condition'])
                branch = add(event + '_test', 'Branch')
                connect(close, 'Out', branch)
                connect(get, 'Value', branch, 'Condition')
                visit(branch, 'True', choice['target'])
                visit(branch, 'False', choice['otherwise'])
            else:
                visit(close, 'Out', choice['target'])

    return dict(graph, nodes=nodes, links=links), dict(
        without_dialogue(scene), ui_assets=assets, variables=variables)
