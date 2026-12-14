"""Optional Android sprite encoding. Only the private export stage is mutable."""
from collections import defaultdict
import hashlib
import json
import shutil

from PySide6.QtCore import qVersion
from PySide6.QtGui import QImage, QImageReader, QImageWriter

from .android_cache import cached_file, digest
from .assets import model_dependencies
from .sprites import _read_image


def _write_webp(source, destination, quality):
    image = _read_image(source)
    writer = QImageWriter(str(destination), b'webp')
    writer.setQuality(quality)
    if not writer.write(image):
        raise ValueError(f'Cannot encode {source.name} as WebP: {writer.errorString()}')
    reader = QImageReader(str(destination))
    decoded = reader.read()
    if decoded.size() != image.size() or decoded.isNull():
        raise ValueError(f'Cannot verify WebP for {source.name}')
    # Some encoders discard RGB under alpha zero. The GPU can sample those
    # channels when filtering. Cache a negative result to avoid encoding again.
    rgba = QImage.Format_RGBA8888
    if quality == 100 and image.convertToFormat(rgba) != decoded.convertToFormat(rgba):
        del reader
        destination.write_bytes(b'')


def optimize_sprites(payload, ir, cache, quality):
    """Rewrite referenced sprite-only PNGs in a staged game, preserving shared files."""
    if type(quality) is not int or not 1 <= quality <= 100:
        raise ValueError('WebP quality must be between 1 and 100')
    assets = defaultdict(list)
    for program in ir.get('scenes', {'main': ir}).values():
        scene = program['scene']
        for library in (scene, *scene.get('prefab_templates', ()), *scene.get('prefab_assets', ())):
            for sprite in library.get('sprite_assets', ()):
                name = sprite['texture']
                if name.lower().endswith('.png'):
                    assets[name].append(sprite)
    if not assets:
        return

    # RmlUi, environment maps and glTF use their own decoders. Leave a file
    # alone if another subsystem, atlas or pixel-art renderer might rely on it.
    root = payload.resolve()
    model_files = set()
    for file in payload.rglob('*'):
        if file.is_file() and file.suffix.lower() in ('.glb', '.gltf'):
            try:
                model_files.update(path.resolve() for path in model_dependencies(file))
            except (ValueError, OSError):
                print(f'WebP skipped because model dependencies could not be verified for {file.name}')
                return
    serialized = json.dumps(ir, ensure_ascii=False).casefold()
    savings = 0
    count = 0
    for name, references in sorted(assets.items()):
        source = root / name
        destination = source.with_suffix('.webp')
        if (not source.resolve().is_relative_to(root / 'assets') or source.resolve() != source or
                not source.is_file() or destination.exists() or source in model_files):
            continue
        if serialized.count(source.name.casefold()) != len(references):
            continue
        if any(s['filter'] == 'nearest' or s['columns'] * s['rows'] > 1 for s in references):
            continue
        # Small images seldom make up the cost of an extra codec invocation.
        original_size = source.stat().st_size
        if original_size < 16384:
            continue
        key = hashlib.sha256(name.encode('utf-8')).hexdigest()[:24]
        encoded = cache / (key + '.webp')
        cached_file(encoded, ['sprite-webp-v2', qVersion(), digest(source), quality],
                    lambda target: _write_webp(source, target, quality))
        result_size = encoded.stat().st_size
        if not result_size or result_size >= original_size:
            continue
        shutil.copyfile(encoded, destination)
        source.unlink()
        for sprite in references:
            sprite['texture'] = destination.relative_to(root).as_posix()
        count += 1
        savings += original_size - result_size
    print(f'Android WebP: {count} textures, {savings / 1048576:.2f} MiB saved before ZIP compression', flush=True)
