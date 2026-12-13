"""Verified Android intermediates. Callers hold the workspace lock while publishing."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
from time import perf_counter

from PySide6.QtCore import QLockFile
from .document import write_text_if_changed


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def inputs(root):
    return {p.relative_to(root).as_posix(): digest(p)
            for p in sorted(root.rglob('*')) if p.is_file()}


@contextmanager
def workspace(path):
    path.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(path/'node-package.lock'))
    lock.setStaleLockTime(0)
    if not lock.tryLock(2000):
        raise RuntimeError(f'Another Android build is using {path}')
    try:
        yield path
    finally:
        lock.unlock()


@contextmanager
def phase(name):
    start = perf_counter()
    try:
        yield
    finally:
        print(f'{name}: {perf_counter()-start:.3f} s', flush=True)


def cached_file(target, key, produce, *, metadata=None):
    """Commit a completed file first and its checksum last. Recover after interrupted builds."""
    folder = metadata or target.parent
    folder.mkdir(parents=True, exist_ok=True)
    stamp = folder/(target.name+'.stamp')
    fingerprint = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()
    with phase(target.name):
        if target.is_file() and stamp.is_file():
            record = stamp.read_bytes().splitlines()
            if len(record) == 2 and record[0] == fingerprint.encode():
                if record[1] == digest(target).encode():
                    print(f'{target.name}: reused', flush=True)
                    return
                reason = 'output checksum changed'
            else:
                reason = 'inputs changed'
        else:
            reason = 'missing output or stamp'
        print(f'{target.name}: {reason}', flush=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = folder/('new-'+target.name)
        temporary.unlink(missing_ok=True)
        try:
            produce(temporary)
            checksum = digest(temporary)
            os.replace(temporary, target)
            write_text_if_changed(stamp, fingerprint+'\n'+checksum+'\n')
        finally:
            temporary.unlink(missing_ok=True)
