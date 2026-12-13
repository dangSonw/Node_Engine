"""Edit the current scene's branching conversation as one undoable change."""
from copy import deepcopy

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
    QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QPushButton,
    QTableWidget, QVBoxLayout,
)

from editor.core.dialogue import (
    MAX_CHOICES, MAX_LINES, condition_values, starter, valid_id, with_dialogue,
)
from editor.core.scene import validate_scene


def _select(combo, value):
    index = combo.findData(value)
    if index < 0:
        combo.addItem(f'Missing ({value})', value)
        index = combo.count() - 1
    combo.setCurrentIndex(index)


class DialogueDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.setWindowTitle('Dialogue')
        self.resize(940, 490)
        self.scene = window.scene
        existing = self.scene.get('features', {}).get('gameplay', {}).get('dialogue')
        self.story = deepcopy(existing) if existing is not None else starter(self.scene)
        self.lines = self.story['lines']
        self.row = -1

        layout = QVBoxLayout(self)
        settings = QFormLayout()
        self.entry = QComboBox()
        self.output = QLineEdit(self.story['output'])
        settings.addRow('Opening line', self.entry)
        settings.addRow('Current line variable', self.output)
        layout.addLayout(settings)

        columns = QHBoxLayout()
        layout.addLayout(columns, 1)
        left = QVBoxLayout()
        columns.addLayout(left, 1)
        self.listing = QListWidget()
        self.listing.currentRowChanged.connect(self.show_line)
        left.addWidget(self.listing)
        self.add = QPushButton('Add line')
        self.add.clicked.connect(self.add_line)
        self.rename = QPushButton('Rename ID')
        self.rename.clicked.connect(self.rename_line)
        self.remove = QPushButton('Remove line')
        self.remove.clicked.connect(self.remove_line)
        for button in (self.add, self.rename, self.remove):
            left.addWidget(button)

        details = QVBoxLayout()
        columns.addLayout(details, 4)
        fields = QFormLayout()
        self.speaker = QLineEdit()
        self.text = QLineEdit()
        fields.addRow('Speaker', self.speaker)
        fields.addRow('Text', self.text)
        details.addLayout(fields)
        self.choices = QTableWidget(0, 4)
        self.choices.setHorizontalHeaderLabels(['Choice', 'Condition', 'Next / true', 'False'])
        self.choices.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.choices.verticalHeader().setDefaultSectionSize(36)
        details.addWidget(self.choices)
        controls = QHBoxLayout()
        details.addLayout(controls)
        self.add_choice = QPushButton('Add choice')
        self.add_choice.clicked.connect(self.append_choice)
        self.remove_choice = QPushButton('Remove choice')
        self.remove_choice.clicked.connect(self.delete_choice)
        controls.addWidget(self.add_choice)
        controls.addWidget(self.remove_choice)
        controls.addStretch()
        controls.addWidget(QLabel('A line without choices ends the conversation.'))

        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setTextFormat(Qt.PlainText)
        layout.addWidget(self.error)
        self.delete = QCheckBox('Remove this dialogue from the scene')
        self.delete.setVisible(existing is not None)
        layout.addWidget(self.delete)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.refresh(0)

    def refresh(self, row):
        self.row = -1
        with QSignalBlocker(self.listing):
            self.listing.clear()
            self.entry.clear()
            for line in self.lines:
                self.listing.addItem(line['id'])
                self.entry.addItem(line['id'], line['id'])
            _select(self.entry, self.story['entry'])
        self.add.setEnabled(len(self.lines) < MAX_LINES)
        self.remove.setEnabled(len(self.lines) > 1)
        self.listing.setCurrentRow(row)

    def capture(self):
        self.story['entry'] = self.entry.currentData()
        self.story['output'] = self.output.text()
        if self.row < 0:
            return
        choices = []
        for i in range(self.choices.rowCount()):
            label, condition, target, alternate = (self.choices.cellWidget(i, j) for j in range(4))
            choice = dict(label=label.text(), target=target.currentData())
            if condition.currentData():
                choice.update(condition=condition.currentData(), otherwise=alternate.currentData())
            choices.append(choice)
        self.lines[self.row].update(speaker=self.speaker.text(), text=self.text.text(), choices=choices)

    def show_line(self, row):
        self.capture()
        self.row = row
        if row < 0:
            return
        line = self.lines[row]
        self.speaker.setText(line['speaker'])
        self.text.setText(line['text'])
        self.choices.setRowCount(0)
        for choice in line['choices']:
            self.insert_choice(choice)
        self.update_buttons()

    def ask_id(self, initial):
        key, ok = QInputDialog.getText(self, 'Dialogue line', 'Line ID', text=initial)
        if not ok:
            return None
        if not valid_id(key) or any(line['id'] == key for line in self.lines):
            self.error.setText('Use a unique ID with 1–32 letters, digits, hyphens or underscores.')
            return None
        return key

    def add_line(self):
        key = self.ask_id('')
        if key:
            self.capture()
            self.lines.append(dict(id=key, speaker='', text='', choices=[]))
            self.refresh(len(self.lines) - 1)
            self.text.setFocus()

    def rename_line(self):
        old = self.lines[self.row]['id']
        key = self.ask_id(old)
        if key:
            self.capture()
            self.lines[self.row]['id'] = key
            if self.story['entry'] == old:
                self.story['entry'] = key
            for line in self.lines:
                for choice in line['choices']:
                    for field in ('target', 'otherwise'):
                        if choice.get(field) == old:
                            choice[field] = key
            self.refresh(self.row)

    def remove_line(self):
        self.capture()
        self.lines.pop(self.row)
        self.refresh(min(self.row, len(self.lines) - 1))

    def update_buttons(self):
        count = self.choices.rowCount()
        self.add_choice.setEnabled(count < MAX_CHOICES)
        self.remove_choice.setEnabled(count > 0)

    def insert_choice(self, choice):
        row = self.choices.rowCount()
        self.choices.insertRow(row)
        condition = QComboBox()
        condition.addItem('Always', '')
        for name in condition_values(self.scene):
            condition.addItem(name, name)
        _select(condition, choice.get('condition', ''))
        target, alternate = QComboBox(), QComboBox()
        for combo in (target, alternate):
            for line in self.lines:
                combo.addItem(line['id'], line['id'])
        _select(target, choice['target'])
        _select(alternate, choice.get('otherwise', choice['target']))
        alternate.setEnabled(condition.currentIndex() > 0)
        condition.currentIndexChanged.connect(lambda index: alternate.setEnabled(index > 0))
        for column, field in enumerate((QLineEdit(choice['label']), condition, target, alternate)):
            self.choices.setCellWidget(row, column, field)
        self.choices.setCurrentCell(row, 0)

    def append_choice(self):
        self.insert_choice(dict(label='', target=self.lines[(self.row + 1) % len(self.lines)]['id']))
        self.update_buttons()

    def delete_choice(self):
        self.choices.removeRow(self.choices.currentRow())
        self.update_buttons()

    def result_scene(self):
        self.capture()
        return validate_scene(with_dialogue(self.scene, None if self.delete.isChecked() else self.story))

    def accept(self):
        try:
            self.result_scene()
        except ValueError as error:
            self.error.setText(str(error))
            return
        super().accept()
