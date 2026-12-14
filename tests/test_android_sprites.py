"""Check mobile sprite packaging independently of the SDK and native build."""
from random import Random

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication
import pytest

from editor.core import android_sprites, sprites
from editor.core.document import default_scene
from editor.services import BuildService
from editor.ui.android_game import AndroidGameDialog


def test_lossless_webp_preserves_hidden_rgb_or_keeps_png(tmp_path, monkeypatch):
    image = QImage(128, 128, QImage.Format_RGBA8888)
    image.fill(0xff112233)
    image.setPixel(0, 0, 0x00556677)
    source, target = tmp_path/'source.png', tmp_path/'target.webp'
    assert image.save(str(source))
    class ChangedPixels:
        def __init__(self, filename):
            self.filename = filename

        def read(self):
            result = QImage(self.filename)
            result.setPixel(0, 0, 0)
            return result

    monkeypatch.setattr(android_sprites, 'QImageReader', ChangedPixels)
    android_sprites._write_webp(source, target, 100)
    assert target.read_bytes() == b''
    assert QImage(str(source)).pixel(0, 0) == 0x00556677


def test_android_export_arguments(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    dialog = AndroidGameDialog()
    assert dialog.arguments() == ['--abi', 'arm64-v8a', '--abi', 'x86_64']
    dialog.compress_jni.setChecked(False)
    assert dialog.arguments()[-1] == '--direct-native-libs'
    dialog.compress_jni.setChecked(True)
    dialog.abi.setCurrentIndex(1)
    dialog.webp.setChecked(True)
    assert dialog.quality.isEnabled()
    assert dialog.arguments() == ['--abi', 'arm64-v8a', '--webp-quality', '92']
    service = BuildService()
    jobs = []
    monkeypatch.setattr(service, 'start_worker', jobs.append)
    service.start(tmp_path / 'test.nen', {}, {}, android=True, android_args=dialog.arguments())
    assert jobs[0][0] == 'editor.android_build'
    assert jobs[0][4:] == dialog.arguments()
    dialog.close()


def test_transparent_webp_import_and_optimized_stage(tmp_path, monkeypatch):
    pixels = Random(4).randbytes(128 * 128 * 4)
    image = QImage(pixels, 128, 128, QImage.Format_RGBA8888)
    payload = tmp_path / 'stage'
    cache = tmp_path / 'cache'
    (payload / 'assets').mkdir(parents=True)
    scene = default_scene()
    scene['sprite_assets'] = []
    for name in ('layer', 'pixel', 'atlas', 'shared'):
        sprite = sprites.new_asset(f'assets/{name}.png', name)
        sprite['filter'] = 'nearest' if name == 'pixel' else 'linear'
        if name == 'atlas':
            sprite['columns'] = 2
        scene['sprite_assets'].append(sprite)
        assert image.save(str(payload / sprite['texture']))
    ir = {'scene': scene, 'other_reference': 'assets/shared.png'}
    layer = scene['sprite_assets'][0]
    original = payload / layer['texture']
    webp = original.with_suffix('.webp')
    with pytest.raises(ValueError, match='quality'):
        android_sprites.optimize_sprites(payload, ir, cache, 101)
    android_sprites.optimize_sprites(payload, ir, cache, 92)
    assert layer['texture'] == 'assets/layer.webp' and webp.exists() and not original.exists()
    assert all((payload / f'assets/{name}.png').exists() for name in ('pixel', 'atlas', 'shared'))
    decoded = QImage(str(webp))
    assert decoded.size() == image.size() and decoded.hasAlphaChannel()
    project = tmp_path / 'project'
    imported, _ = sprites.import_texture(default_scene(), project, webp)
    target = project / imported['sprite_assets'][0]['texture']
    assert target.suffix == '.png'
    assert QImage(str(target)).convertToFormat(QImage.Format_Alpha8) == decoded.convertToFormat(QImage.Format_Alpha8)
    webp.unlink()
    layer['texture'] = 'assets/layer.png'
    assert image.save(str(original))
    monkeypatch.setattr(android_sprites, '_write_webp', lambda *_: pytest.fail('Unchanged texture re-encoded'))
    android_sprites.optimize_sprites(payload, ir, cache, 92)
    assert webp.exists()
