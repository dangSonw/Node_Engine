"""Keyboard-accessible search shared by graph and editor commands."""
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QVBoxLayout,
                               QLineEdit, QListWidget, QListWidgetItem, QLabel)


class SearchDialog(QDialog):
    def __init__(self, items, title, parent, *, hint='', empty_text='No matches. Try another search.', search_terms=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(520, 420)
        self.items = items
        self.search_terms = search_terms
        self.result_value = None
        layout = QVBoxLayout(self)
        if hint:
            label = QLabel(hint)
            label.setWordWrap(True)
            layout.addWidget(label)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Type to search…')
        self.search.setAccessibleName(title + ' search')
        self.list = QListWidget()
        self.list.setAccessibleName(title + ' results')
        self.empty = QLabel(empty_text)
        self.empty.setWordWrap(True)
        layout.addWidget(self.search)
        layout.addWidget(self.empty)
        layout.addWidget(self.list)
        self.search.textChanged.connect(self.filter)
        self.list.itemActivated.connect(self.choose)
        self.search.returnPressed.connect(lambda: self.choose(self.list.currentItem()))
        self.search.installEventFilter(self)
        self.filter('')
        self.search.setFocus()

    def filter(self, query):
        self.list.clear()
        words = query.casefold().split()
        for label, value in self.items:
            extra = self.search_terms(value) if words and self.search_terms else ''
            if all(word in (label + ' ' + extra).casefold() for word in words):
                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, value)
                self.list.addItem(item)
        self.list.setCurrentRow(0)
        self.empty.setVisible(self.list.count() == 0)

    def eventFilter(self, watched, event):
        if watched is self.search and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                delta = 1 if event.key() == Qt.Key.Key_Down else -1
                self.list.setCurrentRow(max(0, min(self.list.count()-1, self.list.currentRow()+delta)))
                return True
        return super().eventFilter(watched, event)

    def choose(self, item):
        if item:
            self.result_value = item.data(Qt.ItemDataRole.UserRole)
            self.accept()


class VariableModeDialog(QDialog):
    """Choose one of the typed readers or writers without scrolling through all signatures."""

    def __init__(self, specs, initial, parent):
        super().__init__(parent)
        self.setWindowTitle('Variable settings')
        self.resize(350, 180)
        self.scope = QComboBox()
        self.container = QComboBox()
        self.value_type = QComboBox()
        self.description = QLabel()
        self.choices = {}
        self.result_value = None
        fields = (self.scope, self.container, self.value_type)
        for spec in specs:
            container, separator, element = spec.variable_type.partition('<')
            key = (spec.variable_scope or 'Automatic', container.title() if separator else 'Value',
                   element.removesuffix('>') if separator else spec.variable_type)
            self.choices[key] = spec
            for box, value in zip(fields, key):
                if box.findData(value) < 0:
                    box.addItem(value, value)
                if spec.id == initial:
                    box.setCurrentIndex(box.findData(value))
        form = QFormLayout(self)
        for label, box in zip(('Scope', 'Container', 'Type'), fields):
            form.addRow(label, box)
            box.currentIndexChanged.connect(self.refresh)
        form.addRow(self.description)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        form.addRow(self.buttons)
        self.refresh()

    def refresh(self):
        key = (self.scope.currentData(), self.container.currentData(), self.value_type.currentData())
        spec = self.choices.get(key)
        self.result_value = spec.id if spec else None
        self.description.setText(spec.name if spec else 'Unavailable in this graph')
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(spec is not None)


def mode_dialog(specs, parent, *, query='', current=None):
    words = query.casefold().split()
    matches = [s for s in specs if all(word in s.name.casefold() for word in words)]
    if all(s.variable_access in ('read','write') and s.variable_type for s in specs):
        initial = current or (matches or specs)[0].id
        return VariableModeDialog(specs, initial, parent)
    hint = 'Keep the same ID and compatible input values. All connected ports must match.' if current else ''
    dialog = SearchDialog([(s.name, s.id) for s in specs], 'Choose node operation and type', parent, hint=hint)
    if query and matches:
        dialog.search.setText(query)
    if current:
        dialog.list.setCurrentRow(next(i for i, spec in enumerate(specs) if spec.id == current))
    return dialog
