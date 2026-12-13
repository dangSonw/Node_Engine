"""Portable APK compilation cache behavior without a local Android SDK."""
import os
from zipfile import ZipFile

from editor import app_build


def test_dex_follows_class_bytes_across_recompiles(tmp_path, monkeypatch):
    tools = tmp_path/'tools'
    (tools/'lib').mkdir(parents=True)
    for name in ('aapt2', 'java', 'javac', 'lib/d8.jar', 'android.jar'):
        (tools/name).write_bytes(name.encode())
    monkeypatch.setattr(app_build, 'binary', lambda directory, name: str(directory/name))
    src = tmp_path/'src'
    (src/'java').mkdir(parents=True)
    source = src/'java/Example.java'
    cache = tmp_path/'cache'
    calls = []

    def run(tool, *args):
        if tool == str(tools/'aapt2'):
            args[-1].write_bytes(b'resources')
        elif tool == str(tools/'javac'):
            calls.append('javac')
            path = args[args.index('-d')+1]/'app/Example.class'
            path.parent.mkdir()
            path.write_bytes(source.read_bytes().split(b'//')[0])
            timestamp = 1700000000 + 10 * len(calls)
            os.utime(path, (timestamp, timestamp))
        else:
            assert 'com.android.tools.r8.D8' in args
            calls.append('D8')
            with ZipFile(args[-1]) as jar:
                (args[-2]/'classes.dex').write_bytes(jar.read('app/Example.class'))

    monkeypatch.setattr(app_build, 'run', run)

    def compile_app(name, content):
        source.write_bytes(content)
        work = tmp_path/name
        work.mkdir()
        app_build.compile_android(src, work, cache, tools, tools, tools/'android.jar')
        return (work/'classes.dex').read_bytes()

    assert compile_app('initial', b'original') == b'original'
    assert compile_app('warm', b'original') == b'original'
    assert compile_app('comment', b'original//note') == b'original'
    assert calls == ['javac', 'D8', 'javac']
    assert compile_app('edit', b'changed') == b'changed'
    assert calls[-2:] == ['javac', 'D8']
