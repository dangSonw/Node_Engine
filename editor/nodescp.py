"""Command-line client for an enabled NodeSCP editor session."""
import argparse
import json
from pathlib import Path
import sys
from time import monotonic

from PySide6.QtCore import QCoreApplication, QLockFile, QStandardPaths
from PySide6.QtNetwork import QLocalSocket


def session_directory():
    return Path(QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation)) / 'NodeEngine' / 'nodescp'


def sessions():
    app = QCoreApplication.instance() or QCoreApplication([])
    result = []
    for file in sorted(session_directory().glob('nodeengine-*.lock')):
        lock = QLockFile(str(file))
        lock.setStaleLockTime(0)
        if lock.tryLock(0):
            lock.unlock()  # An editor which exited unexpectedly left this record.
            continue
        try:
            state = call(file.stem, 'status', timeout=2)['result']
            result.append(dict(session=file.stem, project=state['project']))
        except (OSError, ValueError, KeyError):
            result.append(dict(session=file.stem, status='busy'))
    return result


def call(session, method, params=None, timeout=60):
    app = QCoreApplication.instance() or QCoreApplication([])
    socket = QLocalSocket()
    socket.connectToServer(session)
    if not socket.waitForConnected(3000):
        raise OSError('Session unavailable. Copy the current session command from Settings → Plugins.')
    request = dict(version=1, id=1, method=method, params={} if params is None else params)
    socket.write(json.dumps(request, allow_nan=False).encode() + b'\n')
    socket.flush()
    deadline = monotonic() + timeout
    while not socket.canReadLine():
        remaining = int((deadline - monotonic()) * 1000)
        if remaining <= 0 or not socket.waitForReadyRead(remaining):
            if not socket.canReadLine():
                raise OSError('The editor closed the connection or did not respond in time.')
    reply = json.loads(bytes(socket.readLine()))
    if reply.get('version') != 1 or reply.get('id') != 1:
        raise ValueError('Unexpected NodeSCP response')
    return reply


def stream_request(message, revision, pending):
    if message in ('read', 'validate', 'save'):
        if message == 'save':
            if revision is None:
                raise ValueError('Read the project before saving')
            return 'project.save', dict(revision=revision)
        return 'project.' + message, {}
    if not isinstance(message, dict):
        raise ValueError('Expected a JSON object')
    if message.keys() == {'find'}:
        return 'nodes.search', dict(query=message['find'], limit=4)
    if message.keys() == {'asset'}:
        return 'assets.search', dict(query=message['asset'], limit=4)
    if message.keys() == {'inspect'}:
        return 'scene.inspect', dict(id=message['inspect'])
    if message.keys() == {'views'}:
        return 'preview.views', dict(views=message['views'])
    if 'replay' in message:
        if revision is None or message.keys() - {'replay', 'input', 'ui', 'restart', 'graph', 'draft', 'only', 'viewport'}:
            raise ValueError('Read project.read first, then supply replay and optional draft, graph, input, ui or restart')
        params = dict(message, revision=revision)
        params['frames'] = params.pop('replay')
        return 'preview.replay', params
    for action in ('preview', 'apply'):
        if message.keys() == {action}:
            if revision is None:
                raise ValueError('Read the project with project.read before a shorthand edit')
            if action == 'apply' and message[action] is True:
                if pending is None:
                    raise ValueError('Preview or replay a draft before applying it')
                return 'edit.apply', dict(revision=revision, operations=pending)
            return 'edit.' + action, dict(revision=revision, operations=message[action])
    if (message.keys() - {'method', 'params'} or not isinstance(message.get('method'), str)
            or not isinstance(message.get('params', {}), dict)):
        raise ValueError('Expected method and optional params, or one preview or apply field')
    return message['method'], message.get('params', {})


def stream(session):
    """Reuse the client process while retaining one independent socket per request."""
    app = QCoreApplication.instance() or QCoreApplication([])
    revision = None
    pending = None
    failed = False
    for line in sys.stdin.buffer:
        try:
            message = json.loads(line.decode('utf-8-sig'))
            method, params = stream_request(message, revision, pending)
            reply = call(session, method, params)
            pending = None
            if isinstance(message, dict):
                pending = message.get('preview', message.get('draft', message.get('graph')))
            if method in ('project.read', 'edit.apply', 'project.save'):
                revision = reply.get('result', {}).get('revision')
        except (OSError, ValueError, RecursionError) as error:
            reply = dict(error=str(error))
        if 'error' in reply:
            # A failed preview or lost response must not authorize a queued edit.
            revision = None
            pending = None
            failed = True
        print(json.dumps(reply, ensure_ascii=True, separators=(',', ':')), flush=True)
    return int(failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--list', action='store_true', help='List enabled local editor sessions')
    parser.add_argument('session', nargs='?', help='Session name shown in Editor Settings > Plugins')
    parser.add_argument('method', nargs='?')
    edits = parser.add_mutually_exclusive_group()
    edits.add_argument('--stream', action='store_true', help='Read UTF-8 JSON requests, one per line')
    edits.add_argument('--params', metavar='FILE', help='JSON object file, or - to read standard input')
    edits.add_argument('--graph', nargs=2, metavar=('REVISION', 'TEXT'),
                       help='Compact graph expression for edit.preview or edit.apply')
    args = parser.parse_args()
    try:
        if args.stream:
            if not args.session or args.list or args.method:
                parser.error('Use SESSION --stream and provide methods on stdin')
            return stream(args.session)
        if args.list:
            print(json.dumps(sessions(), ensure_ascii=True))
            return 0
        if not args.session:
            parser.error('Select a session from --list')
        params = {}
        if args.params:
            source = sys.stdin.buffer.read().decode('utf-8-sig') if args.params == '-' else Path(args.params).read_text('utf-8-sig')
            params = json.loads(source)
        elif args.graph:
            if args.method not in ('edit.preview', 'edit.apply'):
                parser.error('--graph requires edit.preview or edit.apply')
            revision, code = args.graph
            params = dict(revision=revision, operations=code)
        response = call(args.session, args.method or 'describe', params)
        print(json.dumps(response, ensure_ascii=True))
        return int('error' in response)
    except (OSError, ValueError) as error:
        print(json.dumps(dict(error=str(error)), ensure_ascii=True), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
