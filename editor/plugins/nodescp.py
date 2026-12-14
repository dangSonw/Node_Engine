"""NodeSCP v1. One newline-delimited JSON request per user-local socket."""
from dataclasses import asdict
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from uuid import uuid4

from PySide6.QtCore import QLockFile, QTemporaryDir, QTimer
from PySide6.QtNetwork import QLocalServer
from PySide6.QtWidgets import QApplication

from editor.core.app_starters import create_starter_project
from editor.core.app_widgets import WIDGETS
from editor.core.compiler import GraphError
from editor.core.feature_pipeline import (
    ATMOSPHERES, MAX_WEATHER_ZONES, WEATHER_CONTROLS, WEATHER_WIND, WEATHER_ZONE_KINDS, WEATHER_ZONE_LIMIT,
)
from editor.core.primitives import SHAPES
from editor.core.profile_mesh import profile_settings
from editor.core.projects import compile_project, scene_entries
from editor.core.registry import ROOT
from editor.core.scene import entity
from editor.nodescp import session_directory
from .animation import ANIMATION_SCHEMA, inspect_animation
from .authoring import OPERATIONS, PROFILE_BATCH_BYTES, apply_batch, expand_graph
from .chapter import CHAPTER_SCHEMA, read_chapter
from .replay_worker import ReplayWorker
from .graph_text import ALIAS_IDS, SCHEMA as GRAPH_SCHEMA, check_expansion, key as graph_key
from .scene_assets import MESH_SCHEMA, inspect_mesh
from . import asset_library, creator_recipe
from .scene_text import SHORTCUTS, POSITIONAL, REFERENCE, LIMITS
from .inspect_scene import VIEWS, capture_plan, inspect_entity
from editor.core.node_catalog import catalog


EDIT_FIELDS = 'revision operations label? function?'
METHODS = {
    **creator_recipe.METHODS,
    **asset_library.METHODS,
    'nodes.catalog': 'query? category? workflow? variants?',
    'scene.inspect': 'id select?', 'preview.views': 'views?',
    'describe': '', 'project.read': 'section? function?', 'nodes.search': 'query? offset? limit?',
    'project.create': 'revision folder template name?', 'edit.preview': EDIT_FIELDS, 'edit.apply': EDIT_FIELDS,
    'project.validate': '', 'project.save': 'revision', 'preview.play': 'revision',
    'preview.pause': '', 'preview.stop': '', 'preview.snapshot': '', 'status': '',
    'build.game': 'revision', 'preview.replay': 'revision frames input? ui? restart? graph? draft? only? viewport?',
    'preview.capture': '', 'scene.select': 'revision scene', 'profile.read': 'id',
    'animation.read': 'id clip?', 'chapter.read': '', 'mesh.read': 'id kind number',
    'app.open': 'revision', 'app.inspect': '', 'app.style': 'revision selector property value',
    'app.capture': '',
    'app.widget.insert':'revision selector widget asset?', 'app.widget.remove':'revision selector',
    'device.list': '', 'app.build': 'revision device?',
    'scene.pick':'revision x y', 'scene.hud.edit':'revision layout element property value',
    'scene.notes': '', 'app.tree':'', 'app.input':'revision selector value?',
}
REQUEST_LIMIT = 2 * 1024 * 1024


def node_catalog(adapter, args):
    workflow = args.get('workflow', adapter.node_workflow)
    if workflow not in ('all', '2d', '3d') or type(args.get('variants', False)) is not bool:
        raise ValueError('Use workflow all, 2d or 3d and a boolean variants option')
    query = graph_key(args.get('query', ''))
    alias = ALIAS_IDS.get(query)
    category = args.get('category')
    registry = adapter.registry
    specs = (s for s in adapter.available_specs()
             if (workflow == 'all' or s.workflow in ('shared', workflow))
             and category in (None, s.category, registry.categories[s.category]))
    families = []
    for group, name, variants in catalog(registry, specs):
        if query and query not in graph_key(name):
            variants = [s for s in variants if query in graph_key(s.name)
                        or query in graph_key(registry.families.get(s.id, ''))
                        or query in (str(s.id), f'n{s.id}') or s.id == alias]
        if not variants:
            continue
        item = dict(category=group, name=name, count=len(variants))
        if len(variants) == 1:
            item['call'] = f'n{variants[0].id}'
        if args.get('variants'):
            item['variants'] = [dict(id=s.id, name=s.name) for s in variants]
        families.append(item)
    return dict(workflow=workflow, total=len(families), signatures=sum(f['count'] for f in families),
                categories={f['category']: registry.categories[f['category']] for f in families},
                families=families)


def search_commands(term, guides):
    """Show the call signature for a name, shortcut or matched external API."""
    if not term:
        return []
    mapped = {g['example'].partition('(')[0] for g in guides if graph_key(g['name']) == term}
    result = []
    for name in (*OPERATIONS, *SHORTCUTS, *METHODS):
        if name not in mapped and term not in graph_key(name):
            continue
        if name in METHODS:
            result.append(dict(method=name, fields=METHODS[name]))
            continue
        op, fixed = SHORTCUTS.get(name, (name, {}))
        fields = OPERATIONS[op].split()
        positional = POSITIONAL.get(op, OPERATIONS[op]).split()
        result.append(dict(call=name, fields=' '.join(k for k in fields if k.rstrip('?') not in fixed),
                           positional=[k.rstrip('?') for k in positional if k.rstrip('?') not in fixed],
                           fixed=fixed))
    result.sort(key=lambda item: graph_key(item.get('call', item.get('method'))) != term)
    return result


def write_replay_input(path, data):
    # Only the child process reads these private files, after all writes close.
    path.write_bytes(json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode())


def stage_draft_assets(project, destination, files, *, read_only_host=False):
    """The child sees both existing dependencies and unpublished additions."""
    import shutil
    from editor.build_worker import _asset_inventory
    from editor.core.projects import project_child

    destination.mkdir()
    link_assets = read_only_host and destination.drive.casefold() == project.drive.casefold()
    for relative, size in _asset_inventory(project / 'assets').items():
        target = destination / relative
        if size is None:
            target.mkdir()
            continue
        source = project / relative
        # The shared headless runtime reads assets and writes saves elsewhere.
        # Keep read-only files private so temp cleanup never changes their flags.
        if link_assets and os.access(source, os.W_OK):
            try:
                os.link(source, target)
                continue
            except FileExistsError:
                raise
            except OSError:
                link_assets = False
        shutil.copyfile(source, target)
    for relative, data in files.items():
        target = project_child(destination, relative)
        if not target.is_relative_to(destination / 'assets'):
            raise ValueError('Draft files must be project assets')
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as output:
            output.write(data)
    return destination


def replay_runs(args):
    if 'only' in args:
        paths = args['only']
        if (not isinstance(paths, list) or not 1 <= len(paths) <= 64
                or any(not isinstance(p, str) or not 1 <= len(p) <= 256 for p in paths)):
            raise ValueError('Choose 1–64 snapshot field paths')
    if 'graph' in args and 'draft' in args:
        raise ValueError('Choose graph or draft for a replay')
    runs = {'first': args}
    if 'restart' in args:
        restart = args['restart']
        if not isinstance(restart, dict) or restart.keys() - {'frames', 'input', 'ui', 'viewport'}:
            raise ValueError('Replay restart expects frames and optional input, ui and viewport')
        runs['restart'] = dict(restart)
        if 'viewport' in args:
            runs['restart'].setdefault('viewport', args['viewport'])
    for run in runs.values():
        if 'viewport' in run:
            size = run['viewport']
            if (not isinstance(size, list) or len(size) != 2
                    or any(type(n) is not int or not 1 <= n <= 16384 for n in size)):
                raise ValueError('Use viewport [width, height] from 1 to 16384 pixels')
        frames = run.get('frames')
        if type(frames) is not int or not 1 <= frames <= 10000:
            raise ValueError('Replay requires 1–10000 frames')
        if any(not isinstance(run.get(key, []), list) for key in ('input', 'ui')):
            raise ValueError('Input and UI events must be arrays')
    if sum(run['frames'] for run in runs.values()) > 10000:
        raise ValueError('Replay and restart together support at most 10000 frames')
    return runs


def select_snapshot(snapshot, paths):
    if not paths:
        return snapshot
    result = {}
    for path in paths:
        value = snapshot
        for field in path.split('.'):
            if not isinstance(value, dict) or field not in value:
                raise ValueError(f'Unknown snapshot field {path}')
            value = value[field]
        result[path] = value
    return result


class NodeSCP:
    def start(self, window):
        self.window = window
        self.endpoint = 'nodeengine-' + uuid4().hex
        self.server = QLocalServer(window)
        self.clients = set()
        self.snapshots = {}
        self.replay = None
        self.replay_worker = ReplayWorker(self.server)
        self.capture = None
        self.frames = None
        self.view_sessions = []
        self.last_build = None
        self.play_revision = self.revision() if window.project_path and window.runtime.ready else None
        self.record = None
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        if not self.server.listen(self.endpoint):
            raise RuntimeError(self.server.errorString())
        self.server.newConnection.connect(self.accept)
        window.runtime.message.connect(self.runtime_event)
        window.runtime.stopped.connect(self.runtime_stopped)
        window.builder.finished.connect(self.build_finished)
        directory = session_directory()
        directory.mkdir(parents=True, exist_ok=True)
        self.record = QLockFile(str(directory / (self.endpoint + '.lock')))
        self.record.setStaleLockTime(0)
        if not self.record.tryLock(0):
            raise OSError('Could not register the local NodeSCP session')

    def stop(self):
        self.server.close()
        self.cancel_replay()
        if self.record and self.record.isLocked():
            self.record.unlock()
        for signal, slot in ((self.window.runtime.message, self.runtime_event),
                             (self.window.runtime.stopped, self.runtime_stopped),
                             (self.window.builder.finished, self.build_finished)):
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        for socket in list(self.clients):
            socket.abort()
        self.snapshots.clear()
        self.view_sessions.clear()
        self.frames = None
        self.server.deleteLater()

    def accept(self):
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            if len(self.clients) >= 16:
                socket.abort()
                socket.deleteLater()
                continue
            self.clients.add(socket)
            socket.setReadBufferSize(REQUEST_LIMIT + 1)
            timer = QTimer(socket)
            timer.setSingleShot(True)
            timer.timeout.connect(socket.abort)
            timer.start(30000)
            socket.disconnected.connect(lambda s=socket: self.drop(s))
            socket.readyRead.connect(lambda s=socket: self.receive(s))
            self.receive(socket)

    def drop(self, socket):
        self.clients.discard(socket)
        self.snapshots.pop(socket, None)
        if self.capture and self.capture[0] is socket:
            self.capture = None
        if self.replay and self.replay[0] is socket:
            self.cancel_replay()
        socket.deleteLater()

    def reply(self, socket, request_id, **payload):
        if socket in self.clients:
            response = dict(version=1, id=request_id, **payload)
            data = json.dumps(response, ensure_ascii=True, allow_nan=False).encode()
            if len(data) > 32 * 1024 * 1024:
                data = json.dumps(dict(version=1, id=request_id, error='Response too large. Request a smaller section.')).encode()
            socket.write(data + b'\n')
            socket.disconnectFromServer()

    def receive(self, socket):
        if socket.property('requestReceived'):
            return
        request_id = None
        try:
            if socket.bytesAvailable() > REQUEST_LIMIT:
                raise ValueError('Request exceeds 2 MiB')
            if not socket.canReadLine():
                return
            socket.setProperty('requestReceived', True)
            request = json.loads(bytes(socket.readLine()))
            if not isinstance(request, dict) or type(request.get('version')) is not int or request['version'] != 1:
                raise ValueError('Expected NodeSCP version 1')
            request_id = request.get('id')
            if not isinstance(request_id, (int, str)) or len(str(request_id)) > 128:
                request_id = None
                raise ValueError('Expected a short request ID')
            method, args = request['method'], request.get('params', {})
            if not isinstance(method, str) or method not in METHODS or not isinstance(args, dict):
                raise ValueError('Unknown method or invalid params. Call describe.')
            fields = METHODS[method].split()
            if {k for k in fields if not k.endswith('?')} - args.keys() or args.keys() - {k.rstrip('?') for k in fields}:
                raise ValueError(f'{method} expects {METHODS[method]}')
            if method in ('app.tree','app.input'):
                live=self.window.live_app
                if not live or not live.loaded:
                    raise ValueError('Open Live App Designer first')
                if method=='app.tree':
                    script='globalThis.neControls()'
                else:
                    from editor.core.live_design import SELECTOR
                    selector=args['selector']
                    if args['revision']!=self.revision() or not isinstance(selector,str) or not re.fullmatch(SELECTOR,selector):
                        raise ValueError('Choose a current control and revision')
                    value=args.get('value')
                    if value is not None and (not isinstance(value,str) or len(value)>2048):
                        raise ValueError('Value must be a short string')
                    script=f'globalThis.neInput({json.dumps(selector)},{json.dumps(value)})'
                def complete(result):
                    if socket not in self.clients:
                        return
                    if method=='app.tree':
                        if not isinstance(result,str):
                            self.reply(socket,request_id,error='Designer page changed')
                            return
                        result=json.loads(result)
                    self.reply(socket,request_id,result=result)
                live.page.runJavaScript(script,1,complete)
                return
            if method == 'preview.snapshot':
                if not self.window.runtime.ready or self.window.editing_scene:
                    raise ValueError('Start a game preview first')
                self.snapshots[socket] = request_id
                self.window.runtime.send('snapshot')
                return
            if method in ('preview.capture', 'preview.views'):
                if not self.window.runtime.ready or self.capture or self.window.thumbnail_request:
                    raise ValueError('Preview is unavailable or a capture is pending')
                if method == 'preview.views':
                    if self.window.graph_debugger.halted:
                        raise ValueError('Continue to a regular paused frame before capturing multiple views')
                    if self.window.runtime.state == 'running':
                        raise ValueError('Pause preview before taking inspection views')
                    folder = QTemporaryDir()
                    if not folder.isValid():
                        raise OSError('Cannot create capture directory')
                    views = capture_plan(Path(folder.path()), args.get('views', ['game','layers','iso']))
                    self.view_sessions.append(folder)
                    self.view_sessions = self.view_sessions[-2:]
                    ticket = self.window.runtime.send('capture_views', views=views)
                    self.capture = (socket, request_id, ticket)
                    return
                if self.frames is None:
                    self.frames = QTemporaryDir()
                if not self.frames.isValid():
                    raise OSError('Cannot create capture directory')
                path = Path(self.frames.path()) / 'preview.bmp'
                self.capture = (socket, request_id, path)
                self.window.runtime.send('capture', path=str(path))
                return
            if method == 'preview.replay':
                self.run_replay(socket, request_id, args)
                return
            result = self.dispatch(method, args)
            self.reply(socket, request_id, result=result)
        except GraphError as error:
            self.reply(socket, request_id, error='Graph validation failed', problems=[asdict(p) for p in error.problems])
        except Exception as error:
            self.reply(socket, request_id, error=str(error) or type(error).__name__)

    def runtime_event(self, message):
        if message.get('event') == 'views_done' and self.capture:
            socket, request_id, ticket = self.capture
            if message['id'] == ticket:
                self.capture = None
                if 'error' in message:
                    self.reply(socket, request_id, error=message['error'])
                else:
                    result = {k: message[k] for k in ('frame', 'views', 'widgets')}
                    self.reply(socket, request_id, result=result)
            return
        if message.get('event') == 'state' and message.get('state') == 'running' and self.window.project_path:
            self.play_revision = self.revision()
        if message.get('event') == 'capture_done' and self.capture:
            socket, request_id, path = self.capture
            if Path(message['path']) == path:
                self.capture = None
                self.reply(socket, request_id, result=dict(path=str(path), width=message['width'], height=message['height']))
        if message.get('event') == 'snapshot':
            for socket, request_id in list(self.snapshots.items()):
                self.snapshots.pop(socket, None)
                self.reply(socket, request_id, result=message['state'])

    def runtime_stopped(self, *_):
        if self.capture:
            socket, request_id, _ = self.capture
            self.capture = None
            self.reply(socket, request_id, error='Preview closed')
        for socket, request_id in list(self.snapshots.items()):
            self.snapshots.pop(socket, None)
            self.reply(socket, request_id, error='Preview closed')

    def build_finished(self, success):
        self.last_build = bool(success)

    def cancel_replay(self):
        self.replay_worker.stop()
        if self.replay:
            self.replay[1].remove()
            self.replay = None

    def run_replay(self, socket, request_id, args):
        w = self.window
        if self.replay or w.builder.busy:
            raise ValueError('Wait for the current replay or build')
        runs = replay_runs(args)
        if w.project_path is None:
            raise ValueError('Open a project first')
        graph = w.adapter.document()
        if self.revision(graph) != args['revision']:
            raise ValueError('Read the current project revision first')
        files = {}
        if 'draft' in args:
            ir, files = apply_batch(w, args['draft'], before=graph, replay=True)
        else:
            if 'graph' in args:
                registry = w.adapter.registry
                expand_graph(graph, registry, args['graph'], set(), 512, w.scene['variables'])
                check_expansion(graph, registry)
            ir = w._compile_snapshot(w.snapshot_project(preview=True, graph=graph))
        host = w.preview_executable(ir)
        if host is None:
            raise ValueError('Build this project before running a replay')
        executable = host.with_name('node_preview' + host.suffix)
        if not executable.is_file():
            raise ValueError('The headless preview executable is missing')
        # Project-local hosts may contain arbitrary C++ hooks with static state.
        project = w.project_path.parent.resolve()
        reusable = executable.parent == ROOT / 'build' and project != ROOT
        cache = ROOT / '.cache'
        temp = None
        if files and reusable and project.drive.casefold() == cache.drive.casefold() and cache.is_dir():
            temp = QTemporaryDir(str(cache / 'replay-XXXXXX'))
        if temp is None or not temp.isValid():
            temp = QTemporaryDir()
        if not temp.isValid():
            raise OSError('Cannot create replay directory')
        root = Path(temp.path())
        write_replay_input(root/'input.ir.json', ir)
        asset_root = stage_draft_assets(project, root/'draft', files, read_only_host=reusable) if files else project
        flags = ['--ir', str(root/'input.ir.json'), '--project-root', str(asset_root),
                 '--save-root', str(root/'saves')]
        jobs = {}
        for name, run in runs.items():
            command = [*flags, '--frames', str(run['frames']), '--output', str(root / f'{name}.json')]
            if 'viewport' in run:
                command.extend(['--viewport-size', *map(str, run['viewport'])])
            for key, flag in [('input', '--input-replay'), ('ui', '--ui-replay')]:
                if key in run:
                    file = root / f'{name}-{key}.json'
                    write_replay_input(file, dict(version=1, events=run[key]))
                    command.extend([flag, str(file)])
            jobs[name] = command
        self.replay = (socket, temp)
        states = {}

        def launch(name):
            self.replay_worker.run(executable, project, jobs[name], finish, reusable=reusable)

        def finish(failure):
            name = 'restart' if states else 'first'
            try:
                if failure:
                    raise ValueError(failure)
                if self.revision() != args['revision']:
                    raise ValueError('Project changed during replay. Read the current project revision first')
                output = root / f'{name}.json'
                if sum((root / f'{key}.json').stat().st_size for key in (*states, name)) > 32 * 1024 * 1024:
                    raise ValueError('Replay snapshot exceeds 32 MiB')
                states[name] = select_snapshot(json.loads(output.read_text('utf-8')), args.get('only'))
                if name == 'first' and 'restart' in jobs and socket in self.clients:
                    launch('restart')
                    return
                result = states if 'restart' in jobs else states['first']
                payload = dict(result=result)
            except (ValueError, OSError, RuntimeError) as error:
                detail = f'{name}: {error}' if 'restart' in jobs else str(error)
                payload = dict(error=detail)
            self.replay = None
            temp.remove()
            self.reply(socket, request_id, **payload)

        try:
            launch('first')
        except Exception:
            self.cancel_replay()
            raise

    def revision(self, graph=None):
        w = self.window
        state = json.dumps([str(w.project_path), w.scene_id, w.signature(graph=graph)], ensure_ascii=True)
        return sha256(state.encode()).hexdigest()

    def dispatch(self, method, args):
        w = self.window
        if method in asset_library.METHODS:
            return asset_library.dispatch(w, method, args)
        if method == 'nodes.catalog':
            return node_catalog(w.adapter, args)
        if method == 'describe':
            return dict(protocol='NodeSCP', version=1, methods=METHODS, operations=OPERATIONS,
                        graph_text=GRAPH_SCHEMA, assets=asset_library.SCHEMA,
                        views=VIEWS, scene_text=dict(shortcuts=SHORTCUTS, positional=POSITIONAL,
                                        references=REFERENCE, limits=LIMITS,
                                        example="mesh.sphere('ball',[0,2,0],body='dynamic')"),
                        templates=['2d','3d','sandbox','app2d','viewer','portable'],
                        widgets={category:list(widgets) for category, widgets in WIDGETS.items()},
                        primitives=dict(shapes=list(SHAPES), segments=dict(min=3, max=128, default=32)),
                        animation=ANIMATION_SCHEMA,
                        mesh=MESH_SCHEMA,
                        chapter=CHAPTER_SCHEMA,
                        profiles=dict(modes=['Extrude', 'Sweep', 'Revolve'], detail=dict(min=3, max=64, default=16),
                                      max_points=128, max_batch_bytes=PROFILE_BATCH_BYTES),
                        atmosphere=dict(presets=list(ATMOSPHERES), fog=[0, 8], cycle_seconds='0 or 1–86400'),
                        weather=dict(kinds=list(WEATHER_WIND), wind_defaults=WEATHER_WIND,
                                     controls={key:dict(min=lo, max=hi, default=value)
                                               for key, (_, lo, hi, value) in WEATHER_CONTROLS.items()},
                                     optional=['lightning', 'intensity_variable', 'zones'],
                                     zones=dict(max_items=MAX_WEATHER_ZONES, kinds=list(WEATHER_ZONE_KINDS),
                                                required=['min', 'max', 'dry_seconds'], optional=['surface'],
                                                axes=['x', 'z'], coordinate_range=[-WEATHER_ZONE_LIMIT, WEATHER_ZONE_LIMIT],
                                                bounds='min inclusive, max exclusive, first match wins, float32',
                                                dry_seconds='Overrides scene drying time in seconds.',
                                                surface='Multiplies scene surface strength. Defaults to 1.')),
                        sprites=dict(formats=['png', 'jpg', 'jpeg'], filters=['nearest', 'linear', 'trilinear']),
                        sections=['summary','graph','scene','textures'], guide=str(ROOT / 'docs/nodescp.md'),
                        revision='Read project.read before editing or saving.')
        if method == 'status':
            return dict(project=str(w.project_path or ''), preview=w.runtime.state, ready=w.runtime.ready,
                        editing_scene=w.editing_scene, building=w.builder.busy, last_build=self.last_build, dirty=w.dirty,
                        problems=[w.problems.item(i).text() for i in range(min(50,w.problems.count()))],
                        message=w.statusBar().currentMessage(), console=w.console.toPlainText()[-4000:],
                        build_output=w.build_output.toPlainText()[-4000:])
        if method == 'nodes.search':
            query = args.get('query', '').casefold()
            skip, limit = args.get('offset', 0), args.get('limit', 25)
            if type(skip) is not int or skip < 0 or type(limit) is not int or not 1 <= limit <= 100:
                raise ValueError('Expected offset >= 0 and limit 1–100')
            term = re.sub(r'^(three|rapier|blender)\.', '', query)
            short = re.sub(r'^(world|rigidbody|collider|kinematiccharactercontroller)\.', '', term)
            lookup = graph_key(short)
            guides = [dict(name=name, example=example, units=units)
                      for name, (example, units) in REFERENCE.items()
                      if lookup and lookup in graph_key(name)]
            guides.sort(key=lambda entry: graph_key(entry['name']) != lookup)
            limits = {name: note for name, note in LIMITS.items()
                      if graph_key(name) in (graph_key(term), lookup)}
            commands = search_commands(lookup, guides)
            alias = ALIAS_IDS.get(lookup)
            if alias is None and guides and graph_key(guides[0]['name']) == lookup:
                alias = ALIAS_IDS.get(graph_key(guides[0]['example'].split('(')[0]))
            specs = [s for s in w.adapter.available_specs() if query in s.name.casefold()
                     or query in (str(s.id), f'n{s.id}', graph_key(s.name)) or alias == s.id]
            if alias is not None:
                specs.sort(key=lambda spec: spec.id != alias)
            return dict(total=len(specs), references=guides, limits=limits,
                        command_count=len(commands), commands=commands[skip:skip+limit],
                        nodes=[dict(id=s.id, name=s.name, kind=s.kind, call=f'n{s.id}',
                        inputs=[asdict(p) for p in s.inputs], outputs=[asdict(p) for p in s.outputs])
                        for s in specs[skip:skip + limit]])
        if not w.project_path:
            raise ValueError('Open a project first')
        if method == 'scene.inspect':
            if type(args.get('select', False)) is not bool:
                raise ValueError('Expected a boolean select option')
            result = inspect_entity(w.project_path.parent, w.scene, args['id'])
            if args.get('select'):
                w._select_hierarchy(args['id'])
            return dict(revision=self.revision(), **result)
        if method == 'animation.read':
            return dict(revision=self.revision(), **inspect_animation(w.project_path.parent, w.scene, args))
        if method == 'mesh.read':
            return dict(revision=self.revision(), **inspect_mesh(w.project_path.parent, w.scene, args))
        if method == 'chapter.read':
            return dict(revision=self.revision(), scene_id=w.scene_id,
                        **read_chapter(w.scene, w.adapter.event_definitions))
        if method == 'profile.read':
            mesh = entity(w.scene, args['id']).get('mesh', '')
            mode, profile, path, detail = profile_settings(w.project_path.parent, mesh)
            return dict(revision=self.revision(), id=args['id'], mesh=mesh, mode=mode,
                        profile=profile, path=path, detail=detail)
        if method == 'project.read':
            graph = w.adapter.document()
            result = dict(revision=self.revision(graph), name=w.project.get('name', w.project_path.stem), path=str(w.project_path), scene_id=w.scene_id,
                          scenes=[s['id'] for s in scene_entries(w.project)], dirty=w.dirty,
                          selected_nodes=[n.get_property('stable_id') for n in w.adapter.graph.selected_nodes()],
                          selected_entities=list(w.selected_entity_ids()))
            section = args.get('section', 'summary')
            if section == 'scene':
                result['scene'] = w.scene
            elif section == 'textures':
                root = w.project_path.parent
                result['textures'] = sorted(
                    path.relative_to(root).as_posix() for path in (root / 'assets').rglob('*')
                    if path.suffix.lower() in ('.png', '.jpg', '.jpeg') and path.is_file()
                    and path.resolve().is_relative_to(root / 'assets'))
            elif section == 'graph':
                if 'function' in args:
                    graph = next(f['graph'] for f in graph.get('functions', []) if f['id'] == args['function'])
                result['graph'] = graph
            elif section == 'summary':
                result.update(nodes=len(graph['nodes']), entities=len(w.scene['entities']),
                              functions=[dict(id=f['id'], name=f['name']) for f in w.adapter.functions],
                              layouts=[dict(id=a['id'], name=a['name']) for a in w.scene.get('ui_assets', [])],
                              assets=w.project.get('assets', []))
            else:
                raise ValueError('Unknown project section')
            return result
        if method == 'project.validate':
            compile_project(w.snapshot_project())
            return dict(valid=True)
        if method=='scene.notes':
            return dict(notes=w.scene_notes,selection=w.play_selection,revision=self.revision())
        if method in ('app.inspect','app.capture'):
            live=w.live_app
            if not live or not live.loaded:
                raise ValueError('Open Live App Designer first')
            if method=='app.capture':
                path=Path(live.directory.path())/'screen.png'
                if not live.web.grab().save(str(path)):
                    raise ValueError('App screenshot failed')
                return dict(path=str(path),revision=self.revision())
            return dict(revision=self.revision(),layout=live.layout_id,selection=live.selection,
                        notes=live.notes,status=live.notice.text(),width=live.web.width(),height=live.web.height())
        if QApplication.activeModalWidget() or w.closing or w.pending_project or w.pending_scene or w.pending_build:
            raise ValueError('Finish the current editor dialog or transition first')
        if w.builder.busy:
            raise ValueError('A build is in progress')
        # Capture once per synchronous edit. Always read again on the next
        # request so intervening user edits still invalidate the revision.
        before = w.adapter.document() if method in ('edit.preview', 'edit.apply') else None
        if 'revision' in args and args['revision'] != self.revision(before):
            raise ValueError('Project changed. Read the latest revision and retry.')
        if method in creator_recipe.METHODS:
            result = creator_recipe.run(w, args['source'], args.get('ids', {}),
                                        approved=args['fingerprint'] if method == 'recipe.apply' else None,
                                        apply=method == 'recipe.apply')
            return dict(revision=self.revision(), **result)
        if method=='scene.pick':
            x,y=args['x'],args['y']
            if not all(type(v) in (int,float) and 0 <= v <= 1 for v in (x,y)):
                raise ValueError('Expected normalized screen coordinates')
            if not w.runtime.ready or w.editing_scene or w.runtime_scene not in (None,w.scene_id):
                raise ValueError('Run the active game scene before picking a widget')
            w.inspect_running_scene(True)
            w.play_selection={}
            w.runtime.send('inspect_point',x=x,y=y)
            return dict(requested=True)
        if method=='scene.hud.edit':
            if not w.hud_editor or any(w.play_selection.get(k)!=args[k] for k in ('layout','element')):
                raise ValueError('Pick the target widget again')
            w.hud_editor.apply(args['property'],args['value'])
            return dict(revision=self.revision())
        if method=='device.list':
            from editor.app_build import devices
            return dict(android=devices())
        if method=='app.build':
            if w.dirty:
                raise ValueError('Save the project before building the app')
            device=args.get('device')
            if device is not None and (not isinstance(device,str) or not re.fullmatch(r'[a-zA-Z0-9:._-]{1,160}',device)):
                raise ValueError('Invalid Android device serial')
            self.last_build=None
            return dict(started=w.build_app(device=device),revision=self.revision())
        if method=='app.open':
            w.open_live_app()
            if w.live_app is None:
                raise ValueError(w.console.toPlainText()[-400:])
            return dict(opened=True,revision=self.revision())
        if method=='app.style':
            if not w.live_app or not w.live_app.loaded:
                raise ValueError('Open Live App Designer first')
            w.live_app.apply(args['selector'],args['property'],args['value'])
            return dict(revision=self.revision())
        if method in ('app.widget.insert','app.widget.remove'):
            if not w.live_app or not w.live_app.loaded:
                raise ValueError('Open Live App Designer first')
            key=w.live_app.change_structure(args['selector'],args.get('widget'),args.get('asset',''))
            return dict(revision=self.revision(),element=key)
        if method == 'scene.select':
            if w.dirty or args['scene'] not in {s['id'] for s in scene_entries(w.project)}:
                raise ValueError('Select an existing scene after saving changes')
            w.switch_scene(args['scene'])
            return dict(opening=args['scene'])
        if method == 'project.create':
            if w.dirty:
                raise ValueError('Save the current changes before switching projects')
            folder = args['folder']
            if not isinstance(folder, str) or not re.fullmatch(r'[\w-][\w .-]{0,63}', folder) or folder.endswith(('.', ' ')) or Path(folder).is_reserved():
                raise ValueError('Use a plain new folder name')
            path = create_starter_project(w.project_path.parent.parent / folder, args.get('name', folder), args['template'])
            w.switch_project(path)
            return dict(created=str(path), opening=True)
        if method in ('edit.preview', 'edit.apply'):
            preview = method == 'edit.preview'
            result = apply_batch(w, args['operations'], args.get('function'), args.get('label', 'NodeSCP edit'),
                                 preview=preview, before=before)
            if preview:
                return dict(revision=args['revision'], **result)
            w.schedule_live_graph()
            return dict(revision=self.revision(), elements=result)
        if method == 'project.save':
            if not w.save_project():
                raise ValueError(w.console.toPlainText().splitlines()[-1])
            return dict(saved=True, revision=self.revision())
        action = {'preview.play':'Play', 'preview.pause':'Pause', 'preview.stop':'Stop', 'build.game':'Build Game'}[method]
        if not w.actions[action].isEnabled():
            raise ValueError(f'{action} is unavailable in the current state')
        if method in ('preview.play', 'build.game'):
            compile_project(w.snapshot_project())
        if (method == 'preview.play' and w.runtime.ready and not w.editing_scene and
                w.runtime.state == 'paused' and args['revision'] != self.play_revision):
            w.reload_preview(compile_project(w.snapshot_project(preview=True)), True)
            return dict(requested=method)
        if method == 'build.game':
            self.last_build = None
        w.actions[action].trigger()
        return dict(requested=method)
