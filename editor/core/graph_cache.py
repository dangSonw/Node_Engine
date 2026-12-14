"""Incremental graph lowering. Cache only signed data in the user's local cache."""
from functools import cache
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
import sqlite3
import zlib


MAX_BODY = 4 * 1024 * 1024
MAX_CACHE = 32 * 1024 * 1024


@cache
def compiler_version():
    # A process uses the Python modules it started with. A new editor/build
    # worker must invalidate old data after changes to lowering or validation.
    digest = sha256()
    for name in ('graph_cache', 'compiler', 'registry', 'functions', 'events', 'components',
                 'switches', 'typed_schema', 'data_types', 'node_code'):
        digest.update(Path(__file__).with_name(name + '.py').read_bytes())
    return digest.digest()


def cache_directory():
    root = os.getenv('LOCALAPPDATA' if os.name == 'nt' else 'XDG_CACHE_HOME')
    return (Path(root) if root else Path.home() / '.cache') / 'NodeEngine' / 'graph-v1'


def signing_key(folder):
    # The database is disposable and may be copied or damaged. Only consume
    # fragments produced locally, never a key or an artifact from a project.
    path = folder / 'local.key'
    try:
        with path.open('xb') as stream:
            stream.write(os.urandom(32))
    except FileExistsError:
        pass
    with path.open('rb') as stream:
        key = stream.read(33)
    if len(key) != 32:
        raise OSError('Incomplete graph cache key')
    return key


class GraphCache:
    """A short-lived, best-effort batch for a single project compilation."""

    def __init__(self):
        self.db = None
        self.writes = {}
        self.hits = 0
        self.misses = 0
        self.written = 0

    def __enter__(self):
        try:
            folder = cache_directory()
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.secret = signing_key(folder)
            self.version = compiler_version()
            self.db = sqlite3.connect(folder / 'fragments.db', timeout=0.01)
            self.db.execute('PRAGMA trusted_schema=OFF')
            self.db.execute('CREATE TABLE IF NOT EXISTS fragments (key BLOB UNIQUE, data BLOB)')
            self.db.execute('BEGIN')
        except (OSError, sqlite3.Error):
            if self.db is not None:
                self.db.close()
                self.db = None
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.db is None:
            return
        try:
            self.db.rollback()  # Release the read snapshot before publishing a batch.
            if exc_type is None and self.writes:
                with self.db:
                    self.db.executemany('INSERT OR REPLACE INTO fragments VALUES (?, ?)', self.writes.items())
                    size, = self.db.execute('SELECT sum(length(data)) FROM fragments').fetchone()
                    if size > MAX_CACHE:
                        self.db.execute('DELETE FROM fragments WHERE rowid IN '
                                        '(SELECT rowid FROM fragments ORDER BY rowid LIMIT '
                                        '(SELECT count(*) / 2 FROM fragments))')
        except sqlite3.Error:
            pass  # Locked or full caches must never block a valid build.
        finally:
            self.db.close()
            self.db = None

    def key(self, graph, registry, function):
        if (self.db is None or not isinstance(graph, dict) or graph.get('version') != 1 or
                not isinstance(graph.get('nodes'), list) or not isinstance(graph.get('links'), list)):
            return None
        if function and ('event_definitions' in graph or any(
                graph.get(k) for k in ('functions', 'struct_definitions', 'enum_definitions'))):
            return None
        used = set()
        nodes = []
        for node in graph['nodes']:
            # Embedded C++ follows its own native build fingerprint.
            if (not isinstance(node, dict) or node.get('code', '') != '' or
                    type(node.get('type')) is not int or node['type'] not in registry.nodes or 'id' not in node):
                return None
            kind = node['type']
            used.add(kind)
            values = node.get('values', {})
            if not isinstance(values, dict):
                return None
            if registry[kind].kind == 'collection_callback':
                callback = values.get('Callback')
                if type(callback) is int and callback in registry.nodes:
                    used.add(callback)
            nodes.append((node['id'], kind, values, 'cases' in node, node.get('cases')))
        if function:
            used.add(function['id'])
        # Calls are late-bound by ID in IR. A change to a callee body only
        # affects that callee. Its signature/defaults affect every direct caller.
        # Hash resolved specs to include registry edits and project extensions.
        schema = registry.type_schema
        context = (schema.structs, schema.enums, [registry[k] for k in sorted(used)])
        digest = sha256(self.version)
        try:
            # repr preserves Python input types (e.g. tuples and lists) and key
            # types, which JSON normalization would conflate before validation.
            digest.update(repr((context, function and function['id'], nodes, graph['links'])).encode('utf-8'))
        except (ValueError, TypeError, RecursionError):
            return None
        return digest.digest()

    def get(self, key):
        if key is None:
            return None
        try:
            self.misses += 1
            row = self.db.execute('SELECT data FROM fragments WHERE key=? AND length(data)<=?',
                                  (key, MAX_BODY)).fetchone()
            if row is None or not isinstance(row[0], bytes):
                return None
            tag, data = row[0][:32], row[0][32:]
            if not hmac.compare_digest(tag, hmac.digest(self.secret, key + data, 'sha256')):
                return None
            decoder = zlib.decompressobj()
            value = decoder.decompress(data, MAX_BODY)
            if not decoder.eof:
                return None
            body = json.loads(value)
        except (sqlite3.Error, zlib.error, ValueError, RecursionError):
            return None
        self.misses -= 1
        self.hits += 1
        return body

    def put(self, key, body):
        if key is None or self.written >= MAX_CACHE:
            return
        try:
            value = json.dumps(body, separators=(',', ':'), allow_nan=False).encode('utf-8')
        except (TypeError, ValueError, RecursionError):
            return
        if len(value) > MAX_BODY:
            return
        data = zlib.compress(value, level=1)
        tag = hmac.digest(self.secret, key + data, 'sha256')
        self.writes[key] = tag + data
        self.written += len(data)
