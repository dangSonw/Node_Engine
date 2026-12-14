"""Android game export settings kept separate from gameplay and portable apps."""
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QSpinBox,
)


class AndroidGameDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Build Android Game APK')
        layout = QFormLayout(self)
        self.abi = QComboBox()
        self.abi.addItem('Universal · ARM64 and x86-64', ('arm64-v8a', 'x86_64'))
        self.abi.addItem('ARM64 · phones and tablets', ('arm64-v8a',))
        self.abi.addItem('x86-64 · desktop emulator', ('x86_64',))
        layout.addRow('Processor', self.abi)
        self.compress_jni = QCheckBox('Compress native libraries in the APK')
        self.compress_jni.setChecked(True)
        self.compress_jni.setToolTip('Android extracts the libraries during installation. '
                                     'Clear this option for direct loading and lower installed storage use.')
        layout.addRow(self.compress_jni)
        self.webp = QCheckBox('Compress eligible PNG sprites as WebP')
        layout.addRow(self.webp)
        self.quality = QSpinBox()
        self.quality.setRange(1, 100)
        self.quality.setValue(92)
        self.quality.setEnabled(False)
        self.webp.toggled.connect(self.quality.setEnabled)
        layout.addRow('WebP quality', self.quality)
        help_text = QLabel('100 uses lossless WebP. Lower settings may change colors and alpha. '
                           'The source artwork stays in the project.')
        help_text.setWordWrap(True)
        layout.addRow(help_text)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText('Build APK')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def arguments(self):
        args = []
        for abi in self.abi.currentData():
            args.extend(('--abi', abi))
        if not self.compress_jni.isChecked():
            args.append('--direct-native-libs')
        if self.webp.isChecked():
            args.extend(('--webp-quality', str(self.quality.value())))
        return args
