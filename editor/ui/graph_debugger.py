"""Interactive node breakpoints and bounded native execution history."""
import json
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QPushButton, QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)


class GraphDebugger(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.runtime = window.runtime
        self.breaks = {}
        self.halted = False
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.status = QLabel('Ready')
        row.addWidget(self.status)
        for label, cmd in [('Step node', 'debug_step'), ('Continue', 'debug_continue'), ('Read history', 'debug_history')]:
            button = QPushButton(label)
            row.addWidget(button)
            button.clicked.connect(lambda _, c=cmd: self.runtime.send(c) if self.runtime.ready else None)
            setattr(self, cmd, button)
        self.record = QCheckBox('Record nodes')
        self.record.toggled.connect(self.sync)
        row.addWidget(self.record)
        row.addStretch()
        self.watch = QLineEdit()
        self.watch.setPlaceholderText('Watch variable names, separated by commas')
        self.watch.editingFinished.connect(self.sync)
        layout.addWidget(self.watch)
        panels = QSplitter()
        self.points = QListWidget()
        self.points.setAccessibleName('Breakpoints. Double-click to remove.')
        self.points.itemDoubleClicked.connect(self.remove)
        panels.addWidget(self.points)
        self.values = QTreeWidget()
        self.values.setHeaderLabels(['Watch', 'Value'])
        panels.addWidget(self.values)
        self.history = QListWidget()
        self.history.setAccessibleName('Recent node executions')
        self.history.itemActivated.connect(lambda item: self.focus(*item.data(Qt.UserRole)))
        panels.addWidget(self.history)
        layout.addWidget(panels)
        self.runtime.stopped.connect(self.reset_session)
        self.reset_session()

    def reset_session(self, *_):
        self.halted = False
        self.debug_step.setEnabled(False)
        self.debug_continue.setEnabled(False)
        self.debug_history.setEnabled(self.runtime.ready)
        self.status.setText('Ready')

    def entries(self):
        return self.breaks.setdefault(str(self.window.project_path), {})

    def toggle(self):
        nodes = self.window.adapter.graph.selected_nodes()
        if not nodes:
            self.window.statusBar().showMessage('Select a graph node for the breakpoint.')
            return
        for node in nodes:
            spec = self.window.adapter.spec_for(node)
            if spec.kind == 'event' and spec.event in ('start','update','quit','fixed_update','late_update','scene_loaded'):
                outgoing = node.outputs()['Out'].connected_ports()
                if not outgoing:
                    self.window.statusBar().showMessage('Connect the event to the first action to break on entry.')
                    continue
                node = outgoing[0].node()
            key = (self.window.scene_id, node.get_property('stable_id'))
            if key in self.entries():
                del self.entries()[key]
            else:
                self.entries()[key] = node.name()
        self.open()
        self.sync()

    def open(self):
        self.window.docks['OutputDock'].show()
        self.window.output_tabs.setCurrentWidget(self)
        self.refresh_points()

    def remove(self, item):
        self.entries().pop(tuple(item.data(Qt.UserRole)), None)
        self.sync()

    def refresh_points(self):
        self.points.clear()
        for key, label in self.entries().items():
            self.points.addItem(f'●  {key[0]} / {label}')
            self.points.item(self.points.count()-1).setData(Qt.UserRole, list(key))

    def sync(self, *_):
        self.refresh_points()
        if self.runtime.ready:
            names = list(dict.fromkeys(k.strip() for k in self.watch.text().split(',') if k.strip()))
            self.runtime.send('debug_config', breakpoints=list(self.entries()), watches=names[:32],
                              record=self.record.isChecked())
            self.debug_history.setEnabled(True)
            if self.halted:
                self.runtime.send('debug_history')

    def focus(self, scene, node):
        if scene == self.window.scene_id:
            self.window.adapter.focus(node)

    def handle(self, message):
        event = message.get('event')
        if event == 'debug_resumed':
            self.reset_session()
            self.status.setText('Running')
            return True
        if event == 'debug_notice':
            self.status.setText(message['message'])
            return True
        if event not in ('debug_break', 'debug_history'):
            if event == 'state' and message.get('state') == 'stopped':
                self.reset_session()
            return False
        self.history.clear()
        names = {n.get_property('stable_id'): n.name() for n in self.window.adapter.graph.all_nodes()}
        for item in message['history']:
            scene, node = item['scene'], item['node']
            self.history.addItem(f"{item['frame']}  ·  {item.get('kind','node')}  ·  {scene} / {names.get(node, node)}")
            self.history.item(self.history.count()-1).setData(Qt.UserRole, [scene, node])
        self.history.scrollToBottom()
        self.values.clear()
        for key, value in message['watches'].items():
            if isinstance(value, dict) and 'value' in value:
                value = value['value']
            QTreeWidgetItem(self.values, [key, 'Unavailable' if value is None else json.dumps(value, ensure_ascii=False)])
        if event == 'debug_break':
            self.halted = True
            self.open()
            self.debug_continue.setEnabled(True)
            self.debug_step.setEnabled(True)
            self.status.setText(f"Paused at {names.get(message['node'], message['node'])}")
            self.focus(message['scene'], message['node'])
        return True
