"""Editable RmlUi game controls shared by the template editor and NodeSCP."""
import json
import re
from xml.etree import ElementTree as ET

from . import ui
from .scene import asset_path, finite_number


_COMMON = 'id template? anchor? x? y? safe? width? height? color? background? frame? visible?'
OPERATIONS = {
    'hud.bar': _COMMON + ' value? min? max? segments? track?',
    'hud.hearts': _COMMON + ' value? max? icon? emptyIcon? track?',
    'hud.counter': _COMMON + ' value? icon? label?',
    'hud.timer': _COMMON + ' value? icon? label?',
    'hud.iconButton': _COMMON + ' icon? activeIcon? value? enabled?',
    'hud.button': _COMMON + ' text? bind? font? enabled?',
    'hud.label': _COMMON + ' text? bind? font? align?',
    'hud.input': _COMMON + ' text? font? limit? enabled?',
    'hud.check': _COMMON + ' checked? enabled?',
    'hud.patch': _COMMON + ' text? bind? font? align? enabled? limit? checked? value? min? max? segments? track? icon? emptyIcon? activeIcon? label?',
    'hud.remove': 'id template?',
}
LABELS = {'Health / progress bar': 'hud.bar', 'Lives / hearts': 'hud.hearts',
          'Score counter': 'hud.counter', 'Game timer': 'hud.timer', 'Icon button': 'hud.iconButton',
          'HUD button': 'hud.button', 'HUD label': 'hud.label', 'HUD text input': 'hud.input',
          'HUD checkbox': 'hud.check'}
ANCHORS = ('top-left', 'top', 'top-right', 'left', 'center', 'right', 'bottom-left', 'bottom', 'bottom-right')
DEFAULTS = {
    'hud.bar': ('top', '28%', 20, '#ffd361'),
    'hud.hearts': ('top-left', 110, 40, '#ff587c'),
    'hud.counter': ('top-left', 110, 36, '#ffda6e'),
    'hud.timer': ('top', 98, 34, '#fff3df'),
    'hud.iconButton': ('top-right', 46, 46, '#fff3df'),
    'hud.button': ('bottom-right', 136, 48, '#fff3df'),
    'hud.label': ('top-left', 180, 38, '#fff3df'),
    'hud.input': ('top-left', 220, 44, '#fff3df'),
    'hud.check': ('top-left', 42, 42, '#ffc554'),
}
EMPTY = """<rml><head><title>HUD</title><style>
body { display:block; width:100%; height:100%; margin:0; font-family:node-ui; }
</style></head><body></body></rml>"""


def _number(value, lo, hi):
    if not finite_number(value) or not lo <= value <= hi:
        raise ValueError(f'Expected a number from {lo} to {hi}')
    return value


def _color(value):
    if not isinstance(value, str) or not re.fullmatch(r'#[a-fA-F0-9]{6}([a-fA-F0-9]{2})?', value):
        raise ValueError('Use #RRGGBB or #RRGGBBAA colors')
    return value


def _image(path):
    if not asset_path(path).startswith('assets/') or not path.lower().endswith(('.png', '.jpg', '.jpeg')):
        raise ValueError('Select a PNG or JPEG in assets/')
    return path


def _style(element, css):
    element.set('style', element.get('style', '') + css)


def _div(parent, css, **attrs):
    return ET.SubElement(parent, 'div', style='display:block;position:absolute;' + css, **attrs)


def _position(args, width, height, siblings):
    anchor = args.get('anchor', DEFAULTS[args['op']][0])
    if anchor not in ANCHORS:
        raise ValueError(f'Choose an anchor from {ANCHORS}')
    safe = args.get('safe', 16)
    if not isinstance(safe, list):
        safe = [safe] * 4
    if len(safe) != 4:
        raise ValueError('Safe area expects one inset or [top, right, bottom, left]')
    top, right, bottom, left = [_number(v, 0, 4096) for v in safe]
    x = _number(args.get('x', 0), -8192, 8192)
    y = args.get('y')
    if y is None:
        y = max((float(s.get('data-ne-end', '0')) for s in siblings if s.get('data-ne-anchor') == anchor), default=0)
    y = _number(y, -8192, 8192)
    if isinstance(width, str) and re.fullmatch(r'\d+(?:\.\d+)?%', width):
        w = _number(float(width[:-1]), 1, 100)
        unit = '%'
    else:
        w, unit = _number(width, 12, 8192), 'px'
    css = f'width:{w:g}{unit};height:{height:g}px;'
    if 'left' in anchor:
        css += f'left:{left+x:g}px;'
    elif 'right' in anchor:
        css += f'right:{right+x:g}px;'
    else:
        css += f'left:50%;margin-left:{-w/2:g}{unit};'
        if x:
            css += f'transform:translateX({x:g}px);'
    if 'top' in anchor:
        css += f'top:{top+y:g}px;'
    elif 'bottom' in anchor:
        css += f'bottom:{bottom+y:g}px;'
    else:
        css += f'top:50%;margin-top:{y-height/2:g}px;'
    return css, anchor, y


def _frame(frame, key):
    if not isinstance(frame, dict) or set(frame) != {'src','width','height','border'}:
        raise ValueError('Frame expects src, width, height and border in pixels')
    path = _image(frame['src'])
    if not re.fullmatch(r'[a-zA-Z0-9_./-]+', path):
        raise ValueError('Use a simple asset path for a ninepatch spritesheet')
    w, h, b = (frame[name] for name in ('width', 'height', 'border'))
    if not all(type(x) is int and 0 < x <= 16384 for x in (w, h, b)) or min(w,h) <= 2*b:
        raise ValueError('The frame must have a positive inner rectangle')
    return (f'@spritesheet {key} {{src:{path}; {key}-outer:0px 0px {w}px {h}px; '
            f'{key}-inner:{b}px {b}px {w-2*b}px {h-2*b}px;}}\n'
            f'#{key} {{ decorator:ninepatch({key}-outer, {key}-inner, 1.0); }}\n')


def _slot(parent, element, visible, threshold, invert=False):
    """A full-size layer for a visible state, independent of the hit target."""
    layer = _div(parent, 'left:0;top:0;width:100%;height:100%;', id=element)
    if isinstance(visible, str):
        layer.set('ne-bind-visible', visible)
        layer.set('ne-threshold', str(threshold))
        if invert:
            layer.set('ne-invert', 'true')
    elif (visible >= threshold) == invert:
        _style(layer, 'display:none;')
    return layer


def _icon(parent, name, color, size):
    # Local geometry avoids depending on a platform emoji font.
    box = _div(parent, f'top:50%;left:50%;width:{size:g}px;height:{size:g}px;'
                       f'margin-top:{-size/2:g}px;margin-left:{-size/2:g}px;')
    def shape(css):
        return _div(box, f'background-color:{color};'+css)
    if name == 'heart':
        _style(box, 'transform:rotate(-45deg);')
        shape('left:12%;bottom:12%;width:56%;height:56%;')
        shape(f'left:12%;top:4%;width:56%;height:56%;border-radius:{size*.28:g}px;')
        shape(f'right:4%;bottom:12%;width:56%;height:56%;border-radius:{size*.28:g}px;')
    elif name == 'pause':
        for x in (16, 60):
            shape(f'left:{x}%;top:6%;width:24%;height:88%;border-radius:2px;')
    elif name == 'play':
        for i in range(7):
            shape(f'left:{18+i*10}%;top:{8+i*6}%;width:11%;height:{84-i*12}%;')
    elif name in ('sound','mute'):
        shape('left:1%;top:32%;width:31%;height:36%;')
        for i in range(4):
            shape(f'left:{20+i*8}%;top:{29-i*6}%;width:9%;height:{42+i*12}%;')
        if name == 'mute':
            for angle in (45, -45):
                shape(f'left:76%;top:23%;width:11%;height:54%;transform:rotate({angle}deg);')
        else:
            for x, h in ((64, 42), (85, 76)):
                shape(f'left:{x}%;top:{(100-h)//2}%;width:11%;height:{h}%;border-radius:2px;')
    else:
        ET.SubElement(box, 'img', src=_image(name), style='width:100%;height:100%;')


def _bar(panel, args, value, color):
    low, high = args.get('min', 0), args.get('max', 1)
    if not finite_number(low) or not finite_number(high) or low >= high or not finite_number(high-low):
        raise ValueError('A bar needs finite min < max')
    segments = args.get('segments', 1)
    if type(segments) is not int or not 1 <= segments <= 64:
        raise ValueError('Use 1–64 bar segments')
    track = _color(args.get('track', '#485269'))
    key = args['id']
    initial = 0 if isinstance(value, str) else min(1, max(0, (value-low)/(high-low)))
    area = _div(panel, 'left:6px;right:6px;top:5px;bottom:5px;')
    progress = ET.SubElement(area, 'progress', id=key, value=str(initial),
        style=f'display:block;width:100%;height:100%;margin:0;background-color:{track};border-radius:4px;')
    if isinstance(value, str):
        progress.set('ne-bind-value', value)
        progress.set('ne-min', str(low))
        progress.set('ne-max', str(high))
    for i in range(1,segments):
        _div(area, f'left:{i*100/segments:g}%;margin-left:-1px;top:0;width:2px;height:100%;background-color:#161f31;')
    return f'#{key} fill {{ background-color:{color};border-radius:4px; }}'


def _hearts(panel, args, value, color, height):
    count = args.get('max', 3)
    track = _color(args.get('track', '#5e526b'))
    row = _div(panel, 'top:0;bottom:0;left:6px;right:6px;', id=args['id'])
    for i in range(count):
        cell = _div(row, f'left:{i*100/count:g}%;top:0;width:{100/count:g}%;height:100%;')
        _icon(cell, args.get('emptyIcon', 'heart'), track, height*.68)
        full = _slot(cell, f"{args['id']}__{i+1}", value, i+1)
        _icon(full, args.get('icon', 'heart'), color, height*.68)


def _button(panel, args, value, color, height):
    key = args['id']
    icon = args.get('icon','pause')
    alt = args.get('activeIcon', {'pause':'play','play':'pause','sound':'mute','mute':'sound'}.get(icon))
    if 'activeIcon' in args and 'value' not in args:
        raise ValueError('Set a value or variable to switch the active icon')
    if 'value' in args:
        if not alt:
            raise ValueError('Provide an activeIcon for a custom stateful button')
        _icon(_slot(panel, key+'__off', value, .5, True), icon, color, height*.5)
        _icon(_slot(panel, key+'__on', value, .5), alt, color, height*.5)
    else:
        _icon(panel, icon, color, height*.5)
    button = ET.SubElement(panel, 'input', type='button', id=key, value='',
        style=f'display:block;position:absolute;top:0;left:0;width:100%;height:100%;padding:0;margin:0;border-radius:{height/2:g}px;')
    if 'enabled' in args:
        button.set('ne-bind-enabled', args['enabled'])
    return (f'#{key} {{ background-color:#ffffff00; }} #{key}:hover {{ background-color:#ffffff24; }} '
            f'#{key}:active {{ background-color:#ffffff45; }} #{key}:disabled {{ background-color:#21273999; }}')


def _control(panel, args, color, height):
    op, key = args['op'], args['id']
    text = args.get('text', 'Button' if op == 'hud.button' else '')
    if not isinstance(text, str) or len(text) > 4096:
        raise ValueError('Use at most 4096 characters of HUD text')
    align = args.get('align', 'center')
    if align not in ('left', 'center', 'right'):
        raise ValueError('Choose left, center or right for HUD text alignment')
    font = _number(args.get('font', 17), 6, 256)
    css = (f'display:block;position:absolute;left:0;top:0;width:100%;height:100%;'
           f'padding:0;margin:0;color:{color};font-size:{font:g}px;line-height:{height:g}px;'
           f'text-align:{align};border-radius:{height/2:g}px;')
    if op == 'hud.label':
        element = ET.SubElement(panel, 'div', id=key, style=css)
        element.text = text
        states = ''
    else:
        kind = {'hud.input': 'text', 'hud.button': 'button', 'hud.check': 'checkbox'}[op]
        element = ET.SubElement(panel, 'input', type=kind, id=key, style=css)
        states = (f'#{key} {{ background-color:#ffffff00; }} #{key}:hover {{ background-color:#ffffff24; }} '
                  f'#{key}:active, #{key}:focus {{ background-color:#ffffff36; }} '
                  f'#{key}:disabled {{ background-color:#21273999; }}')
        if 'enabled' in args:
            element.set('ne-bind-enabled', args['enabled'])
        if op == 'hud.check':
            checked = args.get('checked', False)
            if isinstance(checked, str):
                element.set('ne-bind-checked', checked)
            elif type(checked) is not bool:
                raise ValueError('Use a checkbox boolean or variable name')
            elif checked:
                element.set('checked', 'checked')
            states += f' #{key}:checked {{ background-color:{color}; }}'
        else:
            element.set('value', text)
        if op == 'hud.input':
            limit = args.get('limit', 128)
            if type(limit) is not int or not 1 <= limit <= 4096 or len(text) > limit:
                raise ValueError('Choose an input limit from 1 to 4096 covering the initial text')
            element.set('maxlength', str(limit))
    if 'bind' in args:
        element.set('ne-bind-text', args['bind'])
    return states


def _readout(panel, args, value, color, height):
    offset=0
    if 'icon' in args:
        holder = _div(panel, f'left:4px;top:0;width:{height:g}px;height:100%;')
        _icon(holder, args['icon'], color, height*.74)
        offset=height
    if 'label' in args:
        label = args['label']
        if not isinstance(label, str) or len(label)>64:
            raise ValueError('Label must be a short string')
        _div(panel, f'left:{offset+10:g}px;top:0;line-height:{height:g}px;font-size:14px;color:#fbf2df;').text=label
        offset += len(label)*9+8
    text = _div(panel, f'left:{offset:g}px;right:0;top:0;line-height:{height:g}px;text-align:center;'
                       f'font-size:18px;color:{color};', id=args['id'])
    clock = args['op']=='hud.timer'
    if isinstance(value, str):
        text.set('ne-bind-text',value)
        text.set('ne-format', 'clock' if clock else 'integer')
        value = 0
    seconds = max(0,min(359999,int(value)))
    text.text = f'{seconds//60:02d}:{seconds%60:02d}' if clock else str(int(value))


def _patch_control(panel, changes):
    args = json.loads(panel.get('data-ne-hud'))
    if not isinstance(args, dict) or args.get('op') not in DEFAULTS or args.get('id') != changes['id']:
        raise ValueError('Invalid HUD control metadata')
    allowed = {field.rstrip('?') for field in OPERATIONS[args['op']].split()}
    for key, value in changes.items():
        if key == 'op':
            continue
        if key not in allowed:
            raise ValueError(f"{args['op']} has no property {key}")
        if value is None:
            args.pop(key, None)
        else:
            args[key] = value
    if args.keys() - allowed - {'op'}:
        raise ValueError('Unknown HUD control metadata')
    return args


def apply_operation(scene, args):
    """Insert or replace one managed control while preserving unrelated RML."""
    op = args['op']
    key = args['id']
    template = args.get('template', 'hud')
    if op not in OPERATIONS or not isinstance(key,str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]{0,63}', key):
        raise ValueError('Use a HUD operation and an element ID starting with a letter or underscore')
    assets=list(scene.get('ui_assets', []))
    original = next((a for a in assets if a['id']==template), None)
    asset = dict(original) if original else dict(ui.new_asset(rml=EMPTY), id=template)
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True, insert_pis=True))
    try:
        root = ET.fromstring(asset['rml'], parser=parser)
    except ET.ParseError as error:
        raise ValueError(f'Invalid HUD markup: {error}') from error
    head, body=root.find('head'),root.find('body')
    if body is None or root.tag!='rml':
        raise ValueError('HUD controls require an RML body')
    if head is None:
        head=ET.Element('head')
        root.insert(0,head)
    panel_id = 'ne-hud-'+key
    old = body.find(f"div[@id='{panel_id}'][@data-ne-hud]")
    if op in ('hud.patch', 'hud.remove') and old is None:
        raise ValueError(f'Unknown HUD control: {template}.{key}')
    if op == 'hud.patch':
        args = _patch_control(old, args)
        op = args['op']
    for name in ('enabled', 'visible', 'icon', 'activeIcon', 'emptyIcon', 'bind'):
        if name in args and not isinstance(args[name],str):
            raise ValueError(f'{name} expects a name')
    index=len(body)
    if old is not None:
        index=list(body).index(old)
        body.remove(old)
        style=head.find(f"style[@data-ne-for='{key}']")
        if style is not None:
            head.remove(style)
    if op != 'hud.remove':
        _insert_control(args, head, body, panel_id, index)
    asset['rml']=ET.tostring(root,encoding='unicode')
    if original is None:
        assets.append(asset)
    else:
        assets[assets.index(original)]=asset
    ui.validate_assets(assets)
    scene['ui_assets']=assets
    return {'template':template,'id':key,'panel':panel_id}


def _insert_control(args, head, body, panel_id, index):
    op, key = args['op'], args['id']
    _, width, height, default_color = DEFAULTS[op]
    if op=='hud.hearts':
        maximum=args.get('max',3)
        if type(maximum) is not int or not 1 <= maximum <= 20:
            raise ValueError('Use 1–20 hearts')
        width = maximum*32+14
    height=_number(args.get('height',height),12,1024)
    color=_color(args.get('color',default_color))
    background=_color(args.get('background','#151c32e8'))
    css, anchor, y = _position(args,args.get('width',width),height,body[:index])
    panel=ET.Element('div', id=panel_id, style='display:block;position:absolute;'+css+
        f'background-color:{background};border-radius:{height/2:g}px;font-family:node-ui;')
    panel.set('data-ne-hud', json.dumps(args, ensure_ascii=False, separators=(',',':')))
    panel.set('data-ne-anchor', anchor)
    panel.set('data-ne-y', str(y))
    panel.set('data-ne-end', str(y+height+8))
    if 'visible' in args:
        panel.set('ne-bind-visible', args['visible'])
    value=args.get('value',args.get('max',3) if op=='hud.hearts' else 0)
    if not (isinstance(value,str) or finite_number(value) or (op=='hud.iconButton' and isinstance(value,bool))):
        raise ValueError('Bind a numeric scene variable or give a constant')
    css = _frame(args['frame'],panel_id) if 'frame' in args else ''
    if op=='hud.bar':
        css+=_bar(panel,args,value,color)
    elif op=='hud.hearts':
        _hearts(panel,args,value,color,height)
    elif op=='hud.iconButton':
        css+=_button(panel,args,value,color,height)
    elif op in ('hud.label', 'hud.button', 'hud.input', 'hud.check'):
        css += _control(panel, args, color, height)
    else:
        _readout(panel,args,value,color,height)
    if css:
        ET.SubElement(head,'style',{'data-ne-for':key}).text=css
    ids = [e.get('id') for e in body.iter() if e.get('id')]
    if set(ids).intersection(e.get('id') for e in panel.iter() if e.get('id')):
        raise ValueError(f'Existing UI element conflicts with HUD ID {key}')
    body.insert(index,panel)
