"""Opt-in additive designs carried as passive .nodescp files by Creator Library."""
from contextlib import ExitStack
from copy import deepcopy
from hashlib import sha256
import json
import re

from editor.core.creator_package import _target
from editor.core import game_hud
from editor.core.prefabs import capture_prefab
from editor.core.projects import compile_project
from .authoring import OPERATIONS, batch_changes, commit_batch, prepare_operations
from .motion_sound import check_assets
from .scene_assets import SceneAssets
from .scene_text import parse_edit


METHODS = {
    'recipe.preview': 'revision source ids?',
    'recipe.apply': 'revision source fingerprint ids?',
}
# Limit packages to additive operations, leaving global settings and native code
# under control of the target project. Final checks protect implicit writes too.
ALLOWED = {
    'variable.set', 'graph', 'function.add', 'material.put', 'entity.put', 'primitive.add', 'profile.add',
    'sprite.add', 'body.put', 'collider.add', 'mesh.instances', 'geometry.set', 'audio.put',
    'ui.put', 'terrain.add', *game_hud.DEFAULTS,
}
SLOTS = re.compile(r'\$\{([A-Za-z_][A-Za-z_0-9]*)\}')


def read_recipe(root, source):
    if not isinstance(source, str) or not source.lower().endswith('.nodescp'):
        raise ValueError('Choose a .nodescp recipe in assets/')
    with _target(root, source).open('rb') as stream:
        data = stream.read(65537)
    if len(data) > 65536:
        raise ValueError('Recipe exceeds 64 KiB')
    return data.decode('utf-8-sig')


def _expand(text, ids):
    slots = set(SLOTS.findall(text))
    if not isinstance(ids, dict) or ids.keys() != slots or any(
            not isinstance(s, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,63}', s)
            for s in ids.values()):
        raise ValueError(f'Provide identifier values for exactly these slots: {sorted(slots)}')
    return SLOTS.sub(lambda m: ids[m[1]], text)


def _check_additions(scene, operations):
    existing = {section: {item['id'] for item in scene.get(section, [])}
                for section in ('entities', 'material_assets', 'audio_assets', 'ui_assets', 'prefab_assets')}
    for step in operations:
        op = step['op']
        if op == 'variable.set':
            if step['name'] in scene['variables']:
                raise ValueError(f"Variable ID conflict: {step['name']}")
            continue
        if op in ('graph', 'function.add'):
            continue
        section = {'material.put': 'material_assets', 'audio.put': 'audio_assets',
                   'ui.put': 'ui_assets', 'prefab.capture': 'prefab_assets'}.get(op, 'entities')
        if op.startswith('hud.'):
            section, key = 'ui_assets', step.get('template', 'hud')
        else:
            key = step['id']
        if key in existing[section]:
            raise ValueError(f'{section} ID conflict: {key}')


def run(window, source, ids, *, approved=None, apply=False):
    if window.builder.busy or window.closing or window.pending_project or window.pending_scene:
        raise ValueError('Finish the current build or project transition first')
    root = window.project_path.parent.resolve()
    code = _expand(read_recipe(root, source), ids)
    before = window.adapter.document()
    signature = [str(window.project_path), window.scene_id, window.signature(graph=before), source, code]
    fingerprint = sha256(json.dumps(signature).encode()).hexdigest()
    if apply and approved != fingerprint:
        raise ValueError('Recipe or destination changed. Preview the recipe again.')
    steps = parse_edit(code, {**OPERATIONS, 'prefab.capture': 'id root name?'})
    if not 1 <= len(steps) <= 512:
        raise ValueError('Supply 1–512 recipe operations')
    operations, captures = [], []
    for step in steps:
        if step['op'] == 'prefab.capture':
            if step.keys() - {'op', 'id', 'root', 'name'} or not all(
                    isinstance(step.get(key), str) and step[key].strip() for key in ('id', 'root')):
                raise ValueError('Use prefab.capture(id, root, name?)')
            captures.append(step)
        elif step['op'] in ALLOWED:
            if step['op'] == 'sprite.add' and 'id' in step:
                step.setdefault('asset', step['id'])
            operations.append(step)
        else:
            raise ValueError(f"Unsupported recipe operation: {step['op']}")
    graph, scene = deepcopy(before), deepcopy(window.scene)
    assets = SceneAssets(root)
    try:
        _check_additions(window.scene, steps)
        prepare_operations(operations, graph, window.adapter.registry, scene, assets, None)
    except (KeyError, TypeError) as exc:
        raise ValueError(f'Invalid recipe field: {exc}') from exc
    for step in captures:
        asset = capture_prefab(scene, step['root'], step.get('name', step['id']), asset_id=step['id'])
        scene.setdefault('prefab_assets', []).append(asset)
        scene.pop('prefab_templates', None)
    compile_project(window.snapshot_project(scene=scene, graph=graph))
    check_assets(scene, operations, assets)
    files = assets.pending_files(scene)
    changes = batch_changes(before, graph, window.scene, scene, files)
    if captures:
        changes['prefab_assets'] = dict(added=[step['id'] for step in captures])
    if not changes:
        raise ValueError('The recipe adds nothing to this scene')
    if any(part.get('updated') or part.get('removed') or 'before' in part for part in changes.values()):
        raise ValueError('A recipe cannot replace existing objects or links')
    existing_ids = {n['id'] for n in before['nodes']}
    if any(wire['to'][0] in existing_ids for wire in changes.get('wires', {}).get('added', [])):
        raise ValueError('A recipe cannot rewire inputs of existing nodes')
    if apply:
        with ExitStack() as rollback:
            assets.install(files, rollback)
            commit_batch(window, None, 'Apply Creator Library recipe', before, graph, scene)
            rollback.pop_all()
        if files:
            try:
                window.refresh_assets()
            except OSError as error:
                window.console.appendPlainText(f'Could not refresh assets: {error}')
    return dict(applied=apply, fingerprint=fingerprint, changes=changes, code=code)
