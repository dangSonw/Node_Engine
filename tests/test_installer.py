"""Exercise the real Windows SDK cache with a small source tree."""
import importlib.util
from zipfile import ZipFile

from editor.core.registry import ROOT


def test_sdk_reuse_and_invalidation(tmp_path, monkeypatch):
    script = ROOT / 'packaging/windows/stage.py'
    spec = importlib.util.spec_from_file_location('stage', script)
    stage = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(stage)
    stage.ROOT = tmp_path
    stage.SDK = {'example': ['src']}
    source = tmp_path / 'deps/example/src'
    source.mkdir(parents=True)
    license_file = source.parent / 'LICENSE'
    license_file.write_bytes(b'license')
    header = source / 'include.h'
    header.write_bytes(b'abcdef')
    output = tmp_path / 'out'
    output.mkdir()
    stage.sdk(tmp_path / 'first', output)
    archive = next(output.glob('*.zip'))
    with monkeypatch.context() as patch:
        def unexpected(*args, **kwargs):
            raise AssertionError('Unchanged SDK should reuse the verified ZIP')
        patch.setattr(ZipFile, 'writestr', unexpected)
        stage.sdk(tmp_path / 'second', output)
        assert (tmp_path / 'second/deps/example/src/include.h').read_bytes() == b'abcdef'
    archive.write_bytes(b'interrupted download')
    stage.sdk(tmp_path / 'repaired', output)
    with ZipFile(archive) as package:
        assert package.testzip() is None
    header.write_bytes(b'fedcba')
    stage.sdk(tmp_path / 'edited', output)
    assert (tmp_path / 'edited/deps/example/src/include.h').read_bytes() == b'fedcba'
    license_file.write_bytes(b'LICENSE')
    stage.sdk(tmp_path / 'relicensed', output)
    assert (tmp_path / 'relicensed/deps/example/LICENSE').read_bytes() == b'LICENSE'
    header.unlink()
    stage.sdk(tmp_path / 'removed', output)
    with ZipFile(archive) as package:
        assert package.namelist() == ['deps/example/LICENSE']
