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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--list', action='store_true', help='List enabled local editor sessions')
    parser.add_argument('session', nargs='?', help='Session name shown in Editor Settings > Plugins')
    parser.add_argument('method', nargs='?', default='describe')
    parser.add_argument('--params', metavar='FILE', help='JSON object file, or - to read standard input')
    args = parser.parse_args()
    try:
        if args.list:
            print(json.dumps(sessions(), ensure_ascii=True))
            return 0
        if not args.session:
            parser.error('Select a session from --list')
        params = {}
        if args.params:
            source = sys.stdin.buffer.read().decode('utf-8-sig') if args.params == '-' else Path(args.params).read_text('utf-8-sig')
            params = json.loads(source)
        response = call(args.session, args.method, params)
        print(json.dumps(response, ensure_ascii=True))
        return int('error' in response)
    except (OSError, ValueError) as error:
        print(json.dumps(dict(error=str(error)), ensure_ascii=True), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
