from copy import deepcopy
import math

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QToolButton, QVBoxLayout, QWidget)
from editor.core.prefabs import record_instance_write
from editor.core.scene import validate_scene


class InspectorTools(QWidget):
    def __init__(self, window, scroll):
        super().__init__(window)
        self.window = window
        self.pinned_ids = ()
        self.pinned_node = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 0)
        tools = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText('Filter properties…')
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter)
        tools.addWidget(self.search)
        self.lock = QToolButton()
        self.lock.setText('Lock')
        self.lock.setToolTip('Keep inspecting the current selection')
        self.lock.setCheckable(True)
        self.lock.clicked.connect(self.toggle_lock)
        tools.addWidget(self.lock)
        layout.addLayout(tools)
        layout.addWidget(scroll)

    def reset_lock(self):
        self.lock.setChecked(False)
        self.pinned_ids = ()
        self.pinned_node = None

    def toggle_lock(self, checked):
        if checked:
            self.pinned_node = self.window.inspected_node
            self.pinned_ids = tuple(self.window.selected_entity_ids()) if self.pinned_node is None else ()
            if not self.pinned_ids and self.pinned_node is None:
                self.reset_lock()
        else:
            self.reset_lock()
            nodes = self.window.adapter.graph.selected_nodes()
            if nodes and not self.window.selected_entity_ids():
                self.window.inspect_node(nodes[0])
            else:
                self.window.inspected_node = None
                self.window.select_entity()

    def filter(self):
        query = self.search.text().strip().casefold()
        form = self.window.inspector_form
        section = ''
        for i in range(form.rowCount()):
            words = []
            for role in (QFormLayout.LabelRole, QFormLayout.FieldRole, QFormLayout.SpanningRole):
                item = form.itemAt(i, role)
                widget = item.widget() if item else None
                if widget is None:
                    continue
                if widget.property('section'):
                    section = widget.property('section').casefold()
                words.append(widget.accessibleName())
                if isinstance(widget, (QLabel, QCheckBox, QPushButton)):
                    words.append(widget.text())
            form.setRowVisible(i, query in (' '.join(words)+' '+section).casefold())

    def section(self, name):
        label = QLabel(name)
        label.setProperty('section', name)
        label.setStyleSheet('font-weight: 600; color: #9dcacd; padding-top: 8px')
        self.window.inspector_form.addRow(label)

    def edit(self, ids, prop, edit_value):
        window = self.window
        after = deepcopy(window.scene)
        selected = set(ids)
        try:
            for item in after['entities']:
                if item['id'] in selected:
                    value = edit_value(item)
                    if value != item.get(prop, True):
                        record_instance_write(after, item['id'], prop)
                        item[prop] = value
            window.push_scene('Edit ' + prop, validate_scene(after), tuple(ids))
        except (ValueError, OverflowError) as error:
            window.statusBar().showMessage(str(error), 5000)
            window.select_entity()

    def reset_axes(self, ids):
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0,0,0,0)
        field = QComboBox()
        field.addItems(['Position', 'Rotation', 'Scale'])
        field.setAccessibleName('Reset transform property')
        layout.addWidget(field, 1)
        for index, axis in enumerate('XYZ'):
            button = QToolButton()
            button.setText(axis)
            button.setAccessibleName('Reset axis ' + axis)
            button.setToolTip('Restore this axis to its default')
            def reset(checked=False, n=index):
                prop = field.currentText().lower()
                self.commit_axis(ids, prop, n, 1 if prop == 'scale' else 0)
            button.clicked.connect(reset)
            layout.addWidget(button)
        self.window.inspector_form.addRow('Reset axis', row)

    def commit_axis(self, ids, prop, axis, value):
        def updated(item):
            vector = list(item[prop])
            vector[axis] = value
            return vector
        self.edit(ids, prop, updated)

    def multiple(self, ids, entities):
        form = self.window.inspector_form
        form.addRow(QLabel(f'{len(ids)} entities selected'))
        self.section('Transform')
        for prop in ('position', 'rotation', 'scale'):
            row = QWidget()
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0,0,0,0)
            for axis, name in enumerate('XYZ'):
                layout.addWidget(QLabel(name))
                field = QLineEdit()
                values = {item[prop][axis] for item in entities}
                if len(values) == 1:
                    field.setText(format(values.pop(), '.9g'))
                else:
                    field.setPlaceholderText('Mixed')
                field.setAccessibleName(f'Selection {prop} {name}')
                def commit(p=prop, n=axis, widget=field):
                    if not widget.isModified():
                        return
                    try:
                        value = float(widget.text())
                        if not math.isfinite(value):
                            raise ValueError()
                    except ValueError:
                        widget.setToolTip('Enter a finite number.')
                        return
                    widget.setModified(False)
                    QTimer.singleShot(0, self, lambda: self.commit_axis(ids,p,n,value))
                field.editingFinished.connect(commit)
                layout.addWidget(field, 1)
            form.addRow(prop.title(), row)
        self.reset_axes(ids)
        self.section('Entity')
        for prop in ('visible', 'active'):
            flag = QCheckBox(prop.title())
            values = {item.get(prop, True) for item in entities}
            flag.setCheckState((Qt.Checked if values.pop() else Qt.Unchecked) if len(values)==1 else Qt.PartiallyChecked)
            flag.clicked.connect(lambda checked,p=prop: self.edit(ids,p,lambda item: checked))
            form.addRow(flag)
