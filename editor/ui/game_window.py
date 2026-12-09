from pathlib import Path
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox)
from editor.core.game_window import game_window


class GameWindowDialog(QDialog):
    def __init__(self, project, root, parent):
        super().__init__(parent)
        self.setWindowTitle('Standalone game window')
        self.form = QFormLayout(self)
        settings = game_window(project)
        self.title = QLineEdit(settings['title'])
        self.form.addRow('Window title', self.title)
        self.mode = QComboBox()
        self.mode.addItems(['Windowed','Maximized','Fullscreen'])
        self.mode.setCurrentText(settings['mode'])
        self.form.addRow('Startup mode', self.mode)
        self.width_field, self.height_field = QSpinBox(), QSpinBox()
        for widget, key in [(self.width_field,'width'),(self.height_field,'height')]:
            widget.setRange(160,16384)
            widget.setValue(settings[key])
            self.form.addRow(key.title(), widget)
        self.icon = QLineEdit(settings['icon'])
        self.icon.setPlaceholderText('NodeEngine icon')
        row = QHBoxLayout()
        row.addWidget(self.icon)
        browse = QPushButton('Browse…')
        row.addWidget(browse)
        self.form.addRow('Project icon', row)
        self.menu = QCheckBox('F10 opens the game menu')
        self.menu.setChecked(settings['menu'])
        self.form.addRow(self.menu)
        error = QLabel()
        self.form.addRow(error)
        def choose():
            path,_ = QFileDialog.getOpenFileName(self,'Choose an image in the project',str(root),'Icons (*.png *.ico *.jpg *.bmp)')
            if path:
                try: self.icon.setText(Path(path).resolve().relative_to(root.resolve()).as_posix())
                except ValueError: error.setText('Choose an image inside the project folder.')
        browse.clicked.connect(choose)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        self.form.addRow(buttons)
        def save():
            from editor.core.projects import project_child
            try:
                self.settings = game_window(dict(game_window=dict(title=self.title.text().strip(), mode=self.mode.currentText(),
                                  width=self.width_field.value(), height=self.height_field.value(), icon=self.icon.text().strip(),
                                  menu=self.menu.isChecked())))
                if self.settings['icon'] and not project_child(root,self.settings['icon']).is_file():
                    raise ValueError('The project icon file is missing.')
            except ValueError as problem:
                error.setText(str(problem))
                return
            self.accept()
        buttons.accepted.connect(save)
        buttons.rejected.connect(self.reject)
