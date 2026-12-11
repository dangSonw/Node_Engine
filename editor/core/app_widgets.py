"""Reusable RmlUi controls and layouts for application templates."""
import re
from html import escape


# {id} is unique within the document, including related element IDs in composites.
ICON_NAMES=('calendar','tasks','stats','settings','plus','moon','sun','prev','next','close','check')
WIDGETS = {
    'Input': {
        'Text field': '<input id="{id}" type="text" class="text" maxlength="256" />',
        'Password': '<input id="{id}" type="password" class="text" maxlength="128" />',
        'Multiline notes': '<textarea id="{id}" rows="4" cols="24">Notes</textarea>',
        'Button': '<input id="{id}" class="button" type="button" value="Apply" />',
        'Checkbox': '<label><input id="{id}" type="checkbox" class="checkbox" /> Enabled</label>',
        'Radio group': '<div><label><input id="{id}" type="radio" name="{id}" checked="checked" /> Low</label> <label><input id="{id}-high" type="radio" name="{id}" /> High</label></div>',
        'Dropdown': '<select id="{id}"><option value="auto">Automatic</option><option value="manual">Manual</option></select>',
        'Slider': '<input id="{id}" type="range" class="range" min="0" max="100" step="1" value="50" />',
    },
    'Display': {
        'Project image': '<img id="{id}" src="{asset}" style="width:160px;" />',
        '3D model (portable)': '<div id="{id}" ne-model="{asset}" style="display:block; width:100%; height:260px;"></div>',
        'Heading': '<h2 id="{id}">Section</h2>',
        'Paragraph': '<p id="{id}">Description</p>',
        'Progress bar': '<progress id="{id}" value="0.65" max="1" />',
        'Metric': '<div class="card"><p>Temperature</p><h2 id="{id}">24 °C</h2></div>',
        'Status message': '<p id="{id}" class="notice">Ready</p>',
        'Key-value row': '<div class="row"><span>Mode</span><span id="{id}">Automatic</span></div>',
        'Data table': '<table id="{id}"><tr><th>Channel</th><th>Value</th></tr><tr><td>A</td><td id="{id}-value">0</td></tr></table>',
        'Checklist': '<div id="{id}"><label><input type="checkbox" id="{id}-first" /> Power</label><label><input type="checkbox" id="{id}-second" /> Signal</label></div>',
    },
    'Layout': {
        'Card': '<div id="{id}" class="card"><h2>Details</h2><p>Content</p></div>',
        'Horizontal row': '<div id="{id}" class="row"><span>Left</span><span>Right</span></div>',
        'Vertical stack': '<div id="{id}" class="stack"><p>First item</p><p>Second item</p></div>',
        'Scroll panel': '<div id="{id}" style="height:120px; overflow:auto;"><p>Scrollable content</p></div>',
        'Tab panel': '<tabset id="{id}"><tab>Overview</tab><panel><p>Overview</p></panel><tab>Details</tab><panel><p>Details</p></panel></tabset>',
        'Toolbar': '<div id="{id}" class="row"><input id="{id}-back" class="button" type="button" value="Back" /><input id="{id}-next" class="button" type="button" value="Next" /></div>',
        'Settings group': '<div id="{id}" class="card"><h2>Settings</h2><label><input id="{id}-enable" type="checkbox" /> Enabled</label><input id="{id}-level" class="range" type="range" min="0" max="10" value="5" /></div>',
    },
    'Application · HTML / Android': {
        'Saved preference': '<label><input id="{id}" ne-pref="{id}" type="checkbox" /> Enable option</label>',
        'Editable saved list': '<section id="{id}" ne-records="{id}"><form><label>Item <input type="text" maxlength="120" required="required" /></label><input type="submit" value="Save" /></form><ul></ul><p role="status"></p><input type="button" value="Back up" /><label>Restore <input type="file" accept=".json,application/json" /></label><dialog><p></p><input type="button" value="Confirm" /><input type="button" value="Cancel" /></dialog></section>',
        'Numeric field': '<label>Quantity <input id="{id}" type="number" min="0" max="100" step="1" value="1" required="required" /></label>',
        'Date picker': '<label>Date <input id="{id}" type="date" /></label>',
        'Time picker': '<label>Time <input id="{id}" type="time" /></label>',
        'Color picker': '<label>Color <input id="{id}" type="color" value="#49b5aa" /></label>',
        'File picker': '<label>Choose a file <input id="{id}" type="file" /></label>',
        'Email form': '<form ne-form="{id}-status"><label>Email <input id="{id}" type="email" required="required" /></label><input type="submit" value="Validate" /><span id="{id}-status" role="status"></span></form>',
        'Bound slider': '<label>Level <input id="{id}" type="range" min="0" max="100" value="50" ne-output="{id}-value" /> <span id="{id}-value">50</span></label>',
        'Expandable section': '<details id="{id}"><summary>Details</summary><p>Section content</p></details>',
        'Tree view': '<details id="{id}" open="open"><summary>Project</summary><ul><li><details><summary>Assets</summary><ul><li>Models</li><li>Textures</li></ul></details></li><li>Scenes</li></ul></details>',
        'Searchable list': '<div class="card"><label>Filter <input id="{id}" type="search" ne-filter="{id}-items" /></label><ul id="{id}-items"><li>Camera</li><li>Light</li><li>Mesh</li></ul></div>',
        'Modal dialog': '<div><input id="{id}" type="button" value="Details" ne-open="{id}-dialog" /><dialog id="{id}-dialog" aria-label="Details"><h2>Details</h2><p>Project information</p><form method="dialog"><input type="submit" value="Close" /></form></dialog></div>',
        'Telemetry replay': '<div class="card telemetry" ne-telemetry="true" id="{id}"><h2>Telemetry replay</h2><label>Samples in CSV format (time,value) <textarea rows="4">time,value\n0,18\n1,24\n2,22\n3,31</textarea></label><label>Import CSV <input type="file" accept=".csv,text/csv,text/plain" /></label><label>High alarm <input type="number" value="30" step="any" /></label><input type="button" value="Load samples" /><input type="button" value="Play" /><div class="plot"></div><label>Sample <input type="range" min="0" max="0" value="0" /></label><progress value="0" max="1"></progress><p role="status"></p></div>',
        'Annotated 3D model': '<div ne-model="{asset}" id="{id}" style="width:100%;height:300px;"><span slot="hotspot-center" data-position="0m 0.5m 0m" data-normal="0m 1m 0m" class="model-note">Top</span></div>',
    },
    'Offline icons · HTML / Android': {
        f'Icon · {name}': '<span id="{id}" ne-icon="'+name+'" aria-label="'+name+'">'+name+'</span>' for name in ICON_NAMES
    },
}

APP_STYLE = """
body { display:block; width:100%; height:100%; margin:0; font-family:node-ui; font-size:16px; color:#e7edf4; }
div, h2, p, tabset, panel { display:block; } .app-page { position:absolute; top:0; bottom:0; left:0; right:0; background-color:#111923; overflow:auto; padding:4%; }
.card { background-color:#203040; padding:16px; margin-bottom:12px; border-radius:8px; }
.row { display:flex; flex-direction:row; justify-content:space-between; align-items:center; }
.stack, label { display:block; }
h2 { font-size:22px; margin:0 0 12px; } p, label { margin:0 0 8px; }
.notice { color:#75dfc6; }
input.text, textarea, select { color:#f0f5fa; background-color:#101921; padding:8px; border:1px #506273; }
input.button, tab { color:#eefaff; background-color:#246378; padding:8px 14px; border-radius:4px; }
input.button:hover, tab:selected { background-color:#347e91; }
input.checkbox, input[type=checkbox], input[type=radio] { width:18px; height:18px; background-color:#384859; }
input:checked, progress fill { background-color:#63dcb8; }
input.range { height:24px; width:85%; }
slidertrack { height:5px; margin-top:9px; background-color:#44586a; }
sliderbar { width:14px; height:22px; background-color:#6ce0c8; }
progress { display:block; width:85%; height:10px; background-color:#101921; }
td, th { padding:5px; }
table { display:table; } tr { display:table-row; } th, td { display:table-cell; }
input.text, input.button { vertical-align:middle; margin-bottom:5px; }
"""


def widget_fragment(markup, label, asset=''):
    snippet = next(items[label] for items in WIDGETS.values() if label in items)
    base = re.sub('[^a-z0-9]+','-',label.lower()).strip('-')
    if '{asset}' in snippet and not asset:
        raise ValueError('Select a project asset for this widget.')
    ids = set(re.findall(r'''\bid\s*=\s*["']([^"']+)["']''', markup, re.I))
    number = 1
    while True:
        key = f'{base}-{number}'
        block = snippet.format(id=key,asset=escape(asset,quote=True))
        if not ids.intersection(re.findall(r'id="([^"]+)"', block)):
            return block, key
        number += 1


def insert_widget(markup, label, asset=''):
    block,key=widget_fragment(markup,label,asset)
    marker = '<!-- widgets -->'
    end = markup.rfind(marker)
    if end < 0:
        end = markup.lower().rfind('</body>')
    if end < 0:
        raise ValueError('Add a closing </body> before inserting a widget.')
    return markup[:end] + block + '\n' + markup[end:], key
