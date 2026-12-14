"""Named scene documents and one immutable project snapshot for Preview/export."""
from copy import deepcopy
from functools import cache
import hashlib
import json
import os
from pathlib import Path
import re
from .document import load_graph, empty_graph, default_scene
from .scene import validate_scene
from .project_format import load_manifest, validate_manifest, nen_manifest


def save_project_documents(path,project,documents,*,expected=None,verify_assets=None):
    """Stage every changed document, publish the manifest last, roll back write failures."""
    path=Path(path).resolve(); root=path.parent
    entries={entry['id']:entry for entry in scene_entries(project)}
    targets={path}
    for entry in entries.values():
        for field in ('graph','scene'):
            target=project_child(root,entry[field])
            if target in targets: raise ValueError('Project document paths must be distinct')
            targets.add(target)
    if set(documents)-entries.keys(): raise ValueError('Unknown scene document to save')
    changes={}
    for scene_id,document in documents.items():
        for field in ('graph','scene'):
            target=project_child(root,entries[scene_id][field])
            if target==path or target in changes: raise ValueError('Project document paths must be distinct')
            changes[target]=document[field]
    changes[path]=project
    _save_json_documents(changes, expected, verify_assets=verify_assets)


@cache
def _windows_replace_file():
    import ctypes
    from ctypes import wintypes
    replace = ctypes.WinDLL('kernel32', use_last_error=True).ReplaceFileW
    replace.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR,
                        wintypes.DWORD, wintypes.LPVOID, wintypes.LPVOID]
    replace.restype = wintypes.BOOL
    return replace


def _replace_document(staged, target, backup):
    if backup is None:
        os.replace(staged, target)
        return

    # Capture the file actually displaced at publication. A copy made before
    # replacement misses late writes and a hard link misses editor renames.
    import ctypes
    if not _windows_replace_file()(str(target), str(staged), str(backup), 0, None, None):
        raise ctypes.WinError(ctypes.get_last_error())


def _save_json_documents(changes, expected, *, verify_assets=None):
    """Commit an ordered set of project documents, including standalone prefab assets."""
    import tempfile
    from .assets import _publish_new, _undo_replacement

    payloads={target:(json.dumps(value,indent=2,ensure_ascii=False,sort_keys=True,allow_nan=False)+'\n').encode('utf-8')
              for target,value in changes.items()}
    staged={}; backups={}; committed=[]; recovery=set()
    originals = {}
    copied_backups = set()
    capture_original = os.name == 'nt' and expected is not None

    def check_current(target, wanted):
        current = target.read_bytes() if target.exists() else None
        if current != wanted:
            raise ValueError(f'Project file changed on disk. Reopen before saving: {target}')

    def stage(target,payload):
        target.parent.mkdir(parents=True,exist_ok=True)
        fd,name=tempfile.mkstemp(prefix=target.name+'.',suffix='.tmp',dir=target.parent)
        temporary=Path(name)
        try:
            with os.fdopen(fd,'wb') as file:
                file.write(payload); file.flush(); os.fsync(file.fileno())
        except BaseException:
            temporary.unlink(missing_ok=True); raise
        return temporary
    try:
        for target,payload in payloads.items():
            if expected is not None and target in expected:
                original = expected[target]
                check_current(target, original)
            else:
                original = target.read_bytes() if target.exists() else None
            if original == payload:
                continue
            originals[target] = original
            staged[target] = stage(target, payload)
            if original is None:
                backups[target] = None
                continue
            backup = staged[target].with_suffix('.backup.tmp')
            if not capture_original:
                try:
                    os.link(target, backup)
                except OSError:
                    backup = stage(target, original)
                    copied_backups.add(target)
            backups[target] = backup
        for target,temporary in staged.items():
            check_current(target, originals[target])
            backup = backups[target]
            if backup is None:
                if os.name == 'nt' or (expected is not None and target in expected):
                    _publish_new(temporary, target)
                else:
                    os.replace(temporary, target)
            else:
                try:
                    _replace_document(temporary, target, backup if capture_original else None)
                except OSError as error:
                    # ReplaceFileW can move the original to its backup and
                    # then fail to install the replacement (WinError 1177).
                    if capture_original and backup.exists():
                        try:
                            _publish_new(backup, target)
                        except OSError:
                            recovery.add(backup)
                            raise OSError(f'Project save needs recovery for {target}: {backup}') from error
                    raise
            committed.append(target)
            if backup is not None and backup.read_bytes() != originals[target]:
                raise ValueError(f'Project file changed on disk. Reopen before saving: {target}')
        # A later write can race an earlier scene or add a reference to an
        # untouched document. Validate the full snapshot before retiring assets.
        for target, wanted in ((expected or {}) | payloads).items():
            check_current(target, wanted)
        if verify_assets is not None:
            verify_assets()
    except BaseException as error:
        failures=[]
        for target in reversed(committed):
            backup=backups[target]
            detached = staged[target].with_suffix('.rollback.tmp')
            try:
                if os.name != 'nt' and target in copied_backups:
                    # POSIX exclusive restore uses a hard link. Preserve the
                    # original fallback for volumes that cannot create one.
                    check_current(target, payloads[target])
                    os.replace(backup, target)
                else:
                    _undo_replacement(target, backup, hashlib.sha256(payloads[target]).digest(), detached)
            except (ValueError, OSError):
                failures.append(target)
                recovery.update(p for p in (backup, detached) if p is not None and os.path.lexists(p))
        if failures:
            raise OSError('Project save rollback needs recovery for '+', '.join(map(str,failures))+
                          '; original backups retained: '+', '.join(map(str,recovery))) from error
        raise
    finally:
        for temporary in list(staged.values())+[p for p in backups.values() if p is not None]:
            if temporary not in recovery:
                try: temporary.unlink(missing_ok=True)
                except OSError: pass


def scene_entries(project):
    validate_manifest(project)
    if not isinstance(project,dict) or type(project.get('version')) is not int:
        raise ValueError('Project manifest must contain an integer version')
    if project['version']==1:
        entries=[dict(id='main',name=project.get('name','Main'),scene=project.get('scene'),graph=project.get('graph'))]
    elif project['version']==2:
        if not isinstance(project.get('entry_scene'),str):
            raise ValueError('Project entry_scene must identify one of its scenes')
        entries=project.get('scenes')
        if not isinstance(entries,list) or not 1<=len(entries)<=64:
            raise ValueError('Project must contain 1 to 64 scenes')
    else:
        raise ValueError('Unsupported project version')
    ids=set(); paths=set()
    for entry in entries:
        if not isinstance(entry,dict) or not isinstance(entry.get('id'),str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,63}',entry['id']):
            raise ValueError('Scene ID must start with a letter and contain at most 64 letters, digits, underscores or hyphens')
        if entry['id'] in ids: raise ValueError('Duplicate scene ID: '+entry['id'])
        ids.add(entry['id'])
        if not isinstance(entry.get('name',entry['id']),str) or not entry.get('name',entry['id']).strip():
            raise ValueError('Scene name cannot be empty')
        for field in ('graph','scene'):
            path=entry.get(field)
            if not isinstance(path,str) or not path or Path(path).is_absolute() or Path(path).drive or '..' in Path(path).parts:
                raise ValueError('Project paths must be relative and stay inside the project')
            key=Path(path).as_posix().casefold()
            if key in paths: raise ValueError('Scene and graph documents must have distinct paths')
            paths.add(key)
    if project.get('entry_scene','main') not in ids:
        raise ValueError('Project entry_scene must identify one of its scenes')
    return entries


def selected_entry(project,scene_id=None):
    entries=scene_entries(project); selected=scene_id if scene_id is not None else project.get('entry_scene','main')
    for entry in entries:
        if entry['id']==selected: return entry
    raise ValueError('Unknown project scene: '+str(selected))


def project_child(root,relative):
    root=Path(root).resolve(); result=(root/relative).resolve()
    if not result.is_relative_to(root): raise ValueError('Project path escapes its directory')
    return result


def load_scene_documents(path,project,scene_id=None):
    entry=selected_entry(project,scene_id); root=Path(path).resolve().parent
    scene=json.loads(project_child(root,entry['scene']).read_text('utf-8'))
    graph=load_graph(project_child(root,entry['graph']))
    from .project_types import with_project_types
    graph,scene=with_project_types(project,graph,scene)
    return graph,validate_scene(scene)


def project_snapshot(path,project=None,scene_id=None,graph=None,scene=None,preview=False,*,documents=None):
    """Capture every scene now; later asynchronous compilation never rereads documents."""
    path=Path(path).resolve()
    if project is None: project=load_manifest(path)
    validate_manifest(project,require_nen=path.suffix.lower()=='.nen')
    entries=scene_entries(project); selected=selected_entry(project,scene_id)['id']
    overrides=documents or {}; documents={}
    if set(overrides)-{entry['id'] for entry in entries}: raise ValueError('Unknown scene document override')
    paths=set()
    for entry in entries:
        for field in ('graph','scene'):
            resolved=project_child(path.parent,entry[field])
            if resolved in paths: raise ValueError('Scene and graph documents must have distinct paths')
            paths.add(resolved)
        if entry['id']==selected and graph is not None and scene is not None:
            g,s=deepcopy(graph),deepcopy(scene)
        elif entry['id'] in overrides:
            override=overrides[entry['id']]; g,s=deepcopy(override['graph']),deepcopy(override['scene'])
        else: g,s=load_scene_documents(path,project,entry['id'])
        from .project_types import with_project_types
        g,s=with_project_types(project,g,s)
        documents[entry['id']]=dict(graph=g,scene=s)
    if project['version']==1: return documents['main']
    return dict(version=2,entry_scene=selected if preview else project['entry_scene'],scenes=documents)


def _global_variable_types(scenes):
    """Read declarations before lowering so a scene may use a later scene's globals."""
    from .typed_schema import build_schema, validate_variable
    from .type_edits import definitions
    declarations = {}
    for scene_id, document in scenes.items():
        scene = document['scene']
        scopes = scene.get('variable_scopes', {}) if isinstance(scene, dict) else {}
        if (not isinstance(scopes, dict) or 'global' not in scopes.values()
                or not isinstance(scene.get('variables'), dict) or not isinstance(document['graph'], dict)):
            continue  # compile_graph reports malformed scopes with the scene ID.
        try:
            schema = build_schema(*definitions(document['graph'], scene))
            for name, scope in scopes.items():
                if scope != 'global':
                    continue
                if name not in scene.get('variables', {}):
                    raise ValueError('variable_scopes cannot reference unknown variables')
                declaration = validate_variable(scene['variables'][name], schema)
                if name in declarations and declarations[name] != declaration:
                    raise ValueError(f'conflicting global declaration: {name}')
                declarations[name] = declaration
        except (KeyError, ValueError) as error:
            raise ValueError(f'Scene {scene_id}: {error}') from error
    return {name: declaration[0] for name, declaration in declarations.items()}


def compile_project(snapshot):
    from .graph_cache import GraphCache
    with GraphCache() as cache:
        return _compile_project(snapshot, cache)


def _compile_project(snapshot, cache):
    from .compiler import compile_graph,GraphError,Problem
    from .registry import compiler_registry
    registry = compiler_registry()
    if 'scenes' not in snapshot:
        return compile_graph(snapshot['graph'], snapshot['scene'], registry, cache=cache)
    programs={}
    global_types = _global_variable_types(snapshot['scenes'])
    for scene_id, documents in snapshot['scenes'].items():
        try:
            programs[scene_id] = compile_graph(documents['graph'], documents['scene'], registry=registry,
                                               global_types=global_types, cache=cache)
        except GraphError as error:
            raise GraphError([Problem(scene_id+'/'+p.node,p.message) for p in error.problems]) from error
        except (ValueError, KeyError) as error:
            raise ValueError(f'Scene {scene_id}: {error}') from error
    return dict(version=1,entry_scene=snapshot['entry_scene'],scenes=programs)


def add_scene(path, scene_id, name=None):
    """Add new documents, then publish their manifest entry; never overwrite a document."""
    path = Path(path).resolve()
    original = path.read_bytes()
    project = validate_manifest(json.loads(original.decode('utf-8-sig')), require_nen=path.suffix.lower()=='.nen')
    entries=deepcopy(scene_entries(project))
    entry=dict(id=scene_id,name=name or scene_id,scene=f'scenes/{scene_id}.json',graph=f'graphs/{scene_id}.json')
    updated=deepcopy(project)
    updated.update(version=2,entry_scene=project.get('entry_scene','main'),scenes=entries+[entry])
    updated.pop('scene',None); updated.pop('graph',None)
    if path.suffix.lower()=='.nen': updated=nen_manifest(updated)
    scene_entries(updated)
    targets=[project_child(path.parent,entry[field]) for field in ('graph','scene')]
    if any(target.exists() for target in targets): raise ValueError('A scene document already exists at this path')
    graph=empty_graph(); graph['name']=entry['name']
    graph['nodes']=[dict(id='loaded',type=1019,values={},position=[0,0]),dict(id='update',type=1002,values={},position=[0,180])]
    expected = {path: original, **dict.fromkeys(targets)}
    save_project_documents(path, updated, {scene_id: dict(graph=graph, scene=default_scene())},
                           expected=expected)
    return updated


def convert_to_nen(path, project=None):
    """Publish a new manifest beside legacy documents; retain the original as a backup."""
    path=Path(path).resolve()
    if path.suffix.lower()=='.nen':
        raise ValueError('This project already uses .nen')
    project=load_manifest(path) if project is None else deepcopy(project)
    entries=deepcopy(scene_entries(project))
    project.update(version=2,entry_scene=project.get('entry_scene','main'),scenes=entries)
    project.pop('graph',None); project.pop('scene',None)
    result=nen_manifest(project)
    project_snapshot(path,result)
    target=path.with_name(path.parent.name+'.nen')
    if os.path.lexists(target):
        raise FileExistsError(target)
    _save_json_documents({target: result}, {target: None})
    return target,result
