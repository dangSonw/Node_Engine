"""Edit the RML template behind a widget picked in the native preview."""
from xml.etree import ElementTree as ET

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QDockWidget, QFormLayout, QLabel, QLineEdit, QPushButton, QWidget

from editor.core.live_design import PROPERTIES, design_css, style_change
from editor.core.ui import put_asset


class HudInspector(QDockWidget):
    def __init__(self, window):
        super().__init__('Game HUD', window)
        self.window = window
        self.setObjectName('gameHudInspector')
        self.target = {}
        panel = QWidget()
        form = QFormLayout(panel)
        self.label = QLabel()
        self.property = QComboBox()
        self.property.addItems(('text', *PROPERTIES))
        self.value = QLineEdit()
        self.notice = QLabel()
        self.notice.setWordWrap(True)
        form.addRow(self.label)
        form.addRow('Property', self.property)
        form.addRow('Value', self.value)
        for label, slot in [('Apply', self.commit), ('Pin note for AI', window.pin_scene_note)]:
            button = QPushButton(label)
            button.clicked.connect(slot)
            form.addRow(button)
        form.addRow(self.notice)
        self.property.currentTextChanged.connect(self.refresh)
        self.value.returnPressed.connect(self.commit)
        self.setWidget(panel)
        window.addDockWidget(Qt.RightDockWidgetArea, self)

    def select(self, target):
        self.target = target
        self.label.setText(f"{target['widget']} / #{target['element']}")
        self.refresh()
        self.show()
        self.raise_()

    def source(self):
        asset = next((a for a in self.window.scene.get('ui_assets', []) if a['id'] == self.target.get('layout')), None)
        if asset is None:
            raise ValueError('This layout is no longer in the active scene')
        root = ET.fromstring(asset['rml'], parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True)))
        node = next((e for e in root.iter() if e.get('id') == self.target['element']), None)
        if node is None:
            raise ValueError('This element no longer exists')
        return asset, root, node

    def refresh(self, *_):
        try:
            asset, _, node = self.source()
            prop = self.property.currentText()
            if prop == 'text':
                value = node.get('value') if node.tag == 'input' else node.text
            else:
                prefix = f"#{node.get('id')} {{ {prop}: "
                value = next((s[len(prefix):-3] for s in design_css(asset['rml']).splitlines() if s.startswith(prefix)), '')
            self.value.setText(value or '')
            self.notice.clear()
        except (ValueError, ET.ParseError) as error:
            self.notice.setText(str(error))

    def apply(self, prop, value):
        if not self.window.inspect_play or self.target != self.window.play_selection:
            raise ValueError('Pick a widget in the paused preview')
        asset, root, node = self.source()
        if prop == 'text':
            if not isinstance(value, str) or len(value) > 2048:
                raise ValueError('Expected up to 2048 characters')
            if node.tag == 'input' and node.get('type') == 'button':
                node.set('value', value)
            elif node.tag in ('p', 'span', 'label', 'div', 'h1', 'h2', 'h3'):
                node.text = value
            else:
                raise ValueError('Pick a label or button to edit its text')
            markup = ET.tostring(root, encoding='unicode')
        else:
            markup = style_change(asset['rml'], '#'+node.get('id'), prop, value, important=False)
        scene = put_asset(self.window.scene, {**asset, 'rml':markup})
        self.window.push_scene('Edit HUD '+prop, scene, self.window.selected_entity_id())

    def commit(self):
        try:
            self.apply(self.property.currentText(), self.value.text())
        except (ValueError, ET.ParseError) as error:
            self.notice.setText(str(error))
