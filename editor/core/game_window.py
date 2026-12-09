from pathlib import Path
from .scene import asset_path, entity_text


def game_window(project):
    settings = dict(title=project.get('name') or 'NodeEngine', mode='Windowed',
                    width=960, height=640, icon='', menu=True)
    saved = project.get('game_window', {})
    if not isinstance(saved, dict) or set(saved) - settings.keys():
        raise ValueError('Invalid game window settings')
    settings.update(saved)
    if not entity_text(settings['title'], 512):
        raise ValueError('Enter a window title of 1–512 UTF-8 bytes.')
    if settings['mode'] not in ('Windowed', 'Maximized', 'Fullscreen'):
        raise ValueError('Choose Windowed, Maximized or Fullscreen.')
    for key in ('width','height'):
        if type(settings[key]) is not int or not 160 <= settings[key] <= 16384:
            raise ValueError('Window dimensions must be between 160 and 16384 pixels.')
    if type(settings['menu']) is not bool or not isinstance(settings['icon'], str):
        raise ValueError('Invalid game menu or icon setting.')
    if settings['icon']:
        asset_path(settings['icon'])
    return settings


def build_icon(project_root, settings, generated):
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
    from PySide6.QtGui import QImageReader
    from .projects import project_child
    from .registry import ROOT
    import hashlib
    if not settings['icon']:
        return ROOT/'editor/assets/NodeEngine.ico'
    reader = QImageReader(str(project_child(project_root,settings['icon'])))
    image = reader.read()
    if image.isNull():
        raise ValueError('Cannot read game icon: '+reader.errorString())
    image = image.scaled(128,128,Qt.KeepAspectRatio,Qt.SmoothTransformation)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    if not image.save(buffer,'ICO'):
        raise ValueError('Could not convert the project icon to ICO.')
    content = bytes(data)
    path = Path(generated)/('game-icon-'+hashlib.sha256(content).hexdigest()[:16]+'.ico')
    if not path.exists() or path.read_bytes()!=content:
        path.write_bytes(content)
    return path
