"""Read the local game catalog and stage selected library files for NodeSCP edits."""
import csv
from contextlib import ExitStack
from functools import lru_cache
from hashlib import sha256
from html import escape
import json
import os
from pathlib import Path, PurePosixPath
import re
from tempfile import TemporaryDirectory

from editor.core import audio, sprites
from editor.core.animation_clips import _buffer, check_buffers, model_clips
from editor.core.animation_keys import source_fingerprint
from editor.core.asset_report import model_triangles
from editor.core.assets import model_dependencies, model_document
from editor.core.creator_package import _target as asset_target
from editor.core.scene import asset_path, entity, entity_text
from editor.core.prefabs import record_instance_write

METHODS = {
    'assets.search': 'query? kind? pack? license? author? offset? limit?',
    'assets.preview': 'source',
}
OPERATIONS = {
    'assets.import': ('id source fingerprint? name? place? position? rotation? scale? parent? '
                      'columns? rows? width? height? pivot? filter?'),
    'assets.kit': 'items pack?',
    'assets.reimport': 'id source? fingerprint?',
}
MAX_BYTES = 128 * 1024 * 1024
FORMATS = {'2D': ('.png', '.jpg', '.jpeg'), '3D': ('.glb', '.gltf'), 'Audio': audio.EXTENSIONS}
TRANSFORM = ('position', 'rotation', 'scale', 'parent')
SPRITE_FIELDS = ('columns', 'rows', 'width', 'height', 'pivot', 'filter')
SCHEMA = dict(kinds=list(FORMATS), source='Catalog file, key or unique pack/title', max_batch_bytes=MAX_BYTES,
              kit='Map IDs to sources or assets.import options. Optional pack prefixes each title.',
              preview='Use the returned fingerprint to pin a preview, including model dependencies.')


@lru_cache(maxsize=1)
def _catalog(index, identity):
    # The library publisher atomically replaces the CSV after generating a pack.
    # Index only the rows. File I/O and decoding are deferred to the selected asset.
    entries = {}
    shortcuts = {}
    terms = []
    with index.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        required = {'kind', 'title', 'file', 'pack', 'author', 'license', 'source', 'info', 'sha256', 'bytes'}
        if not required.issubset(reader.fieldnames or ()):
            raise ValueError('Missing asset catalog columns')
        for row in reader:
            kind, key = row['kind'], row['file']
            if kind not in FORMATS or not key or PurePosixPath(key).suffix.lower() not in FORMATS[kind]:
                continue
            if key in entries:
                raise ValueError(f'Duplicate catalog key: {key}')
            item = dict(source=key, key=row['sha256'][:12], kind=kind, title=row['title'], pack=row['pack'],
                        author=row['author'], license=row['license'], url=row['source'],
                        info=row['info'], sha256=row['sha256'], bytes=int(row['bytes']))
            entries[key] = item
            alias = (item['pack'] + '/' + item['title']).casefold()
            for shortcut in (alias, item['key']):
                shortcuts[shortcut] = None if shortcut in shortcuts else item
            searchable = ' '.join((key, item['title'], item['pack'], item['info'], item['author'],
                                   row.get('tags', '') or '')).casefold()
            terms.append((searchable, item))
    return entries, shortcuts, terms


def _library():
    default = Path('D:/NodeEngine-Library') if os.name == 'nt' else Path.home() / 'NodeEngine-Library'
    root = Path(os.environ.get('NODEENGINE_LIBRARY', default)).expanduser().resolve()
    index = root / 'index/assets.csv'
    try:
        stat = index.stat()
    except FileNotFoundError:
        raise ValueError('Set NODEENGINE_LIBRARY to the folder containing index/assets.csv') from None
    return root, _catalog(index, (stat.st_ino, stat.st_mtime_ns, stat.st_size))


def _search(terms, args):
    offset, limit = args.get('offset', 0), args.get('limit', 12)
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('Expected offset >= 0 and limit 1–100')
    query = args.get('query', '')
    if not isinstance(query, str) or len(query) > 256:
        raise ValueError('Expected a search query up to 256 characters')
    filters = {}
    for key in ('kind', 'pack', 'license', 'author'):
        if key in args:
            if not entity_text(args[key], 256):
                raise ValueError(f'Invalid {key} filter')
            filters[key] = args[key].casefold()
    words = query.casefold().split()
    results = []
    count = 0
    for searchable, item in terms:
        if any(word not in searchable for word in words):
            continue
        if any(item[k].casefold() != value for k, value in filters.items()):
            continue
        if offset <= count < offset + limit:
            results.append(item.copy())
        count += 1
    return dict(total=count, assets=results)


def _lookup(key, catalog=None):
    root, (entries, shortcuts, _) = catalog or _library()
    if not entity_text(key, 4096):
        raise ValueError('Choose a source from assets.search')
    row = entries.get(key) or shortcuts.get(key.casefold())
    if row is None:
        raise ValueError('Unknown or ambiguous library key. Copy source from assets.search.')
    relative = asset_path(row['source'])
    path = (root / relative).resolve()
    if (path != root / relative or not path.is_file()
            or path.suffix.lower() not in FORMATS[row['kind']]):
        raise ValueError(f'Invalid catalog file: {relative}')
    if not 0 < row['bytes'] <= 64 * 1024 * 1024 or row['bytes'] != path.stat().st_size:
        raise ValueError('Catalog file size changed or exceeds 64 MiB')
    return row, path


def _load(row, path, folder, remaining):
    """Read one bounded snapshot and validate the exact bytes that will be installed."""
    folder.mkdir()
    model = row['kind'] == '3D'
    image = None
    if model:
        fingerprint = source_fingerprint(path, folder, max_bytes=remaining)
        staged = folder / path.name
        paths = model_dependencies(staged)
        content = {p.relative_to(folder).as_posix(): p.read_bytes() for p in paths}
        data = content[path.name]
    else:
        if row['bytes'] > remaining:
            raise ValueError('Split library imports into batches of at most 128 MiB')
        with path.open('rb') as stream:
            data = stream.read(row['bytes'] + 1)
        fingerprint = sha256(data).hexdigest()
        staged = folder / ('media' + path.suffix.lower())
        content = {staged.name: data}
    digest = sha256(data).hexdigest() if model else fingerprint
    if len(data) != row['bytes'] or digest != row['sha256']:
        raise ValueError('Catalog file changed. Refresh the index and preview again.')
    info = dict(fingerprint=fingerprint)
    if model:
        doc = model_document(staged)
        info['triangles'] = model_triangles(doc)
        if not doc.get('scenes') or not info['triangles']:
            raise ValueError('Expected a glTF scene with triangles')
        check_buffers(doc)
        for buffer in doc['buffers']:
            with ExitStack() as streams:
                _buffer(staged, buffer, streams)
        info['clips'] = [dict(name=c.name, duration=c.duration) for c in model_clips(staged, staged.name)]
        info['dependencies'] = sorted(set(content) - {staged.name})
    elif row['kind'] == '2D':
        staged.write_bytes(data)
        try:
            image = sprites._read_image(staged)
        except ValueError as error:
            # Release Qt's file handle before the staging directory is removed on Windows.
            raise error.with_traceback(None)
        info['width'], info['height'] = image.width(), image.height()
    return staged.name, content, info, image


def _model_viewer(root, filename, info, title):
    from editor.core.portable_layout import data_url, layout_html

    model = root / 'assets' / filename
    if model.suffix.lower() == '.glb' and info['dependencies']:
        # An embedded GLB loses its base URL. Convert just the preview to glTF so
        # layout_html can inline sibling images and buffers alongside the BIN chunk.
        doc = model_document(model)
        for buffer in doc['buffers']:
            if not buffer.get('uri'):
                with ExitStack() as files:
                    stream, offset = _buffer(model, buffer, files)
                    stream.seek(offset)
                    buffer['uri'] = data_url(stream.read(buffer['byteLength']), 'application/octet-stream')
        model = model.with_suffix('.gltf')
        with model.open('x', encoding='utf8') as output:
            json.dump(doc, output)
    name = escape(model.relative_to(root).as_posix(), quote=True)
    markup = f'<rml><body><div ne-model="{name}" style="width:100%;height:100%"></div></body></rml>'
    return layout_html(markup, title, root)


def dispatch(window, method, args):
    if method == 'assets.search':
        _, (_, _, terms) = _library()
        return _search(terms, args)
    if method != 'assets.preview':
        raise ValueError('Unknown asset library method')
    row, source = _lookup(args['source'])
    with TemporaryDirectory(prefix='nodescp-library-') as tmp:
        root = Path(tmp)
        filename, _, info, image = _load(row, source, root / 'assets', MAX_BYTES)
        result = dict(row, **info, path=str(source))
        if row['kind'] == 'Audio':
            return result
        from PySide6.QtCore import QTemporaryDir, Qt
        if not hasattr(window, '_asset_preview_dir'):
            window._asset_preview_dir = QTemporaryDir()
        if not window._asset_preview_dir.isValid():
            raise OSError('Cannot create asset preview directory')
        folder = Path(window._asset_preview_dir.path())
        if row['kind'] == '2D':
            target = folder / (info['fingerprint'] + '.png')
            if not target.exists():
                if max(info['width'], info['height']) > 256:
                    image = image.scaled(256, 256, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                if not image.save(str(target)):
                    raise ValueError('Unable to save image thumbnail')
            result['thumbnail'] = str(target)
        else:
            target = folder / (info['fingerprint'] + '.html')
            if not target.exists():
                target.write_text(_model_viewer(root, filename, info, row['title']), encoding='utf8')
            result['viewer'] = str(target)
        return result


def _replace_hud_image(scene, old, new):
    if old == new:
        return
    # Keep user markup intact, including comments, CDATA and labels. Managed HUDs
    # also store their editable recipe and a nine-patch stylesheet alongside img.
    pattern = re.compile(
        r'<!--.*?-->|<!\[CDATA\[.*?\]\]>'
        r'|<img\b[^>]*?\ssrc\s*=\s*["\']' + re.escape(old) + r'["\']'
        r'|\bdata-ne-hud="[^"]*"'
        r'|<style\b[^>]*\sdata-ne-for="[^"]*"[^>]*>.*?</style>', re.DOTALL)

    def replace(match):
        markup = match[0]
        if markup.startswith('data-ne-hud='):
            for key in ('icon', 'emptyIcon', 'activeIcon', 'src'):
                prefix = f'&quot;{key}&quot;:&quot;'
                markup = markup.replace(prefix + old + '&quot;', prefix + new + '&quot;')
        elif markup.startswith('<style'):
            markup = markup.replace('src:' + old + ';', 'src:' + new + ';')
        elif markup.startswith('<img'):
            markup = markup[:-len(old)-1] + new + markup[-1]
        return markup

    for template in scene.get('ui_assets', []):
        if old in template['rml']:
            template['rml'] = pattern.sub(replace, template['rml'])


def _register(scene, args, record, previous, info):
    aid, kind, path = record['id'], record['kind'], record['path']
    provider = sprites if kind == '2D' else audio
    library = scene.setdefault('sprite_assets' if kind == '2D' else 'audio_assets', [])
    field = 'texture' if kind == '2D' else 'file'
    asset = next((a for a in library if a['id'] == aid), None)
    if previous:
        if not asset or asset[field] != previous['path']:
            raise ValueError('The asset registration changed. Import with a fresh ID.')
        asset[field] = path
    elif asset:
        raise ValueError(f'Duplicate asset ID: {aid}')
    else:
        asset = provider.new_asset(path, args.get('name', record['title']))
        asset['id'] = aid
        library.append(asset)
    asset.update({k: args[k] for k in SPRITE_FIELDS if k in args})
    provider.validate_assets([asset])
    if kind == '2D':
        if info['width'] % asset['columns'] or info['height'] % asset['rows']:
            raise ValueError('Sprite grid must divide texture dimensions exactly')
        if previous:
            _replace_hud_image(scene, previous['path'], path)


def _bind(scene, args, record, previous, info):
    aid, kind, path = record['id'], record['kind'], record['path']
    updates = args.keys() & (set(TRANSFORM) | {'place'})
    if kind != '2D' and args.keys() & set(SPRITE_FIELDS):
        raise ValueError('Sprite size, grid and filter options require a 2D image')
    if kind == 'Audio' and updates:
        raise ValueError('A sound is registered by ID and has no transform')
    if kind == '3D' and 'place' in args:
        raise ValueError('Models create an entity. Use place for 2D sprites.')
    if kind == '3D' and previous:
        actor = entity(scene, aid)
        if actor.get('mesh') != previous['path']:
            raise ValueError('The model binding changed. Import with a fresh ID.')
        record_instance_write(scene, aid, 'mesh')
        actor['mesh'] = path
        return
    if kind != '3D':
        _register(scene, args, record, previous, info)
        if previous or kind == 'Audio':
            return
        place = args.get('place', bool(updates))
        if type(place) is not bool or (not place and updates - {'place'}):
            raise ValueError('Use place=true with sprite transforms')
        if not place:
            return
    if any(e['id'] == aid for e in scene['entities']):
        raise ValueError(f'Duplicate entity ID: {aid}')
    actor = dict(id=aid, name=args.get('name', record['title']),
                 position=[0, 0, 0], rotation=[0, 0, 0], scale=[1, 1, 1])
    actor.update({k: args[k] for k in TRANSFORM if k in args})
    if kind == '2D':
        actor['sprite'] = sprites.binding(aid)
    else:
        actor['mesh'] = path
    scene['entities'].append(actor)


def apply_operation(scene, args, assets):
    if args['op'] != 'assets.kit':
        return _import_one(scene, args, assets)
    items = args['items']
    if not isinstance(items, dict) or not 1 <= len(items) <= 512:
        raise ValueError('Supply 1–512 library items keyed by ID')
    prefix = ''
    if 'pack' in args:
        if not entity_text(args['pack'], 256):
            raise ValueError('Expected a catalog pack name')
        prefix = args['pack'] + '/'
    allowed = {field.rstrip('?') for field in OPERATIONS['assets.import'].split()} - {'id'}
    catalog = _library()
    results = {}
    for aid, value in items.items():
        options = {'source': value} if isinstance(value, str) else value
        if (not isinstance(options, dict) or options.keys() - allowed
                or not entity_text(options.get('source'), 4096)):
            raise ValueError(f'{aid}: supply a source or assets.import options without id')
        item = dict(options, op='assets.import', id=aid, source=prefix + options['source'])
        try:
            results[aid] = _import_one(scene, item, assets, catalog)
        except ValueError as error:
            raise ValueError(f'{aid}: {error}') from error
    return results


def _import_one(scene, args, assets, catalog=None):
    aid = args['id']
    if not isinstance(aid, str) or not re.fullmatch('[A-Za-z0-9_-]{1,48}', aid):
        raise ValueError('Use a library ID with 1–48 letters, digits, hyphens or underscores')
    if aid in assets.library_ids:
        raise ValueError(f'Only one library operation per ID in a batch: {aid}')
    if len(assets.library_ids) >= 512:
        raise ValueError('Split library edits into batches of at most 512 IDs')
    assets.library_ids.add(aid)
    library = scene.setdefault('library_assets', {})
    previous = library.get(aid)
    if args['op'] == 'assets.reimport':
        if not previous:
            raise ValueError(f'Unknown library asset: {aid}')
    elif previous:
        raise ValueError(f'Duplicate library asset ID: {aid}')
    row, source = _lookup(args.get('source', previous['source'] if previous else None), catalog)
    if previous and previous['kind'] != row['kind']:
        raise ValueError('Reimport requires an asset of the same kind')
    with TemporaryDirectory(prefix='nodescp-import-') as tmp:
        filename, files, info, _ = _load(row, source, Path(tmp) / 'assets', MAX_BYTES - assets.library_bytes)
    digest = info['fingerprint']
    if 'fingerprint' in args and args['fingerprint'] != digest:
        raise ValueError('Source or dependencies changed. Call assets.preview again.')
    # Versioned paths allow Undo to switch an entire model and its dependencies together.
    folder = f'assets/library/{aid}-{digest[:20]}'
    record = dict(row, id=aid, path=f'{folder}/{filename}', fingerprint=digest)
    for name, data in files.items():
        relative = f'{folder}/{name}'
        asset_target(assets.root, relative)
        assets.library_bytes += len(data)
        assets.library_files[relative] = data
    _bind(scene, args, record, previous, info)
    if row['kind'] == '3D':
        assets.animations.staged_clips[record['path']] = {clip['name']: clip['duration'] for clip in info['clips']}
    library[aid] = record
    return dict(record, **info)
