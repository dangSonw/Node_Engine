import pytest

from editor.core.android_cache import cached_file, inputs
from editor.core.app_sources import PreviewSources, app_sources
from tools.bench_lifeplan import android_modes, next_mode, transitions


def test_repack_avoids_stale_native_extents_and_preserves_clean_apk(tmp_path):
    from zipfile import ZipFile
    from editor.android_build import needs_fresh_package

    apk = tmp_path/'app-debug.apk'
    library = tmp_path/'jniLibs/arm64-v8a/libgame.so'
    assets = tmp_path/'assets/game.zip'
    for path in (library, assets):
        path.parent.mkdir(parents=True)
        path.write_bytes(b'original')
    assert not needs_fresh_package(apk, tmp_path)
    with ZipFile(apk, 'w') as archive:
        archive.write(library, 'lib/arm64-v8a/libgame.so')
        archive.write(assets, 'assets/game.zip')
    clean = apk.read_bytes()
    assert not needs_fresh_package(apk, tmp_path)
    library.write_bytes(b'growth in native code')
    assert needs_fresh_package(apk, tmp_path)
    library.write_bytes(b'original')
    apk.write_bytes(bytes(2 * 1024 * 1024) + clean)
    assert needs_fresh_package(apk, tmp_path)
    apk.write_bytes(b'interrupted')
    assert needs_fresh_package(apk, tmp_path)


def test_verified_step_recovers_from_damage_and_interruption(tmp_path):
    src = tmp_path/'res'
    src.mkdir()
    icon = src/'icon.png'
    icon.write_bytes(b'old')
    target = tmp_path/'compiled.zip'
    calls = []

    def compile_resource(path):
        calls.append(path)
        path.write_bytes(icon.read_bytes())

    cached_file(target, inputs(src), compile_resource)
    cached_file(target, inputs(src), compile_resource)
    assert len(calls) == 1
    icon.write_bytes(b'new')

    def interrupt(path):
        path.write_bytes(b'partial')
        raise OSError('cancelled')

    with pytest.raises(OSError, match='cancelled'):
        cached_file(target, inputs(src), interrupt)
    assert target.read_bytes() == b'old'
    cached_file(target, inputs(src), compile_resource)
    target.write_bytes(b'corrupt')
    cached_file(target, inputs(src), compile_resource)
    assert target.read_bytes() == b'new'
    assert len(calls) == 3


def test_preview_reads_only_changed_sources(tmp_path):
    script = tmp_path/'app.js'
    script.write_text('start()')
    css = tmp_path/'site.css'
    css.write_text('a{}')
    spec = dict(layout='test', scripts=[script.name], styles=[css.name], icons=['calendar'])
    project = {'portable_app': spec}
    cache = PreviewSources()
    first = app_sources(tmp_path, project, 'test', cache=cache)
    assert first == app_sources(tmp_path, project, 'test', cache=cache)
    assert not cache.reads
    changed = tmp_path/'temp'
    changed.write_text('b{}')
    changed.replace(css)
    assert app_sources(tmp_path, project, 'test', cache=cache).styles == 'b{}'
    assert cache.reads == [css]
    cache.invalidate(script)
    assert app_sources(tmp_path, project, 'test', cache=cache) == app_sources(tmp_path, project, 'test')
    assert cache.reads == [script]
    spec['scripts'] = ['../app.js']
    with pytest.raises(ValueError, match='Invalid project source'):
        app_sources(tmp_path, project, 'test', cache=cache)


@pytest.mark.parametrize('labels, content, current, expected', [
    (['Tuần','Tháng'], 'Giờ', 'week', 'month'),
    (['Tuần','Tháng'], 'Tháng 12, 2026', 'month', 'week'),
    (['Ngày','Tuần','Tháng'], '0/0 hoạt động hoàn thành', 'day', 'week'),
    (['Ngày','Tuần','Tháng'], 'Tháng 1, 2026', 'month', 'day'),
])
def test_visible_calendar_modes(labels, content, current, expected):
    buttons = ''.join(f'<node package="vn.lifeplan.calendar" text="{label}" enabled="true" '
                      f'clickable="true" bounds="[{i*200},80][{i*200+200},140]"/>'
                      for i,label in enumerate(labels))
    xml = f'<hierarchy>{buttons}<node package="vn.lifeplan.calendar" text="{content}"/></hierarchy>'
    modes, active = android_modes(xml)
    assert active == current and next_mode(modes, active) == expected
    assert modes['week'] == (str(labels.index('Tuần')*200+100),'110')
    assert not transitions(12, 11)['complete']
    assert not transitions(3, 3, 12)['complete']
