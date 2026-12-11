"""Editor plugins share the lifecycle start(window), stop()."""
from dataclasses import dataclass
from importlib.metadata import entry_points


@dataclass
class Plugin:
    name: str
    version: str
    description: str
    load: object
    instance: object = None
    error: str = ''


class PluginManager:
    def __init__(self, window):
        from .nodescp import NodeSCP
        self.window = window
        self.plugins = {'nodescp': Plugin('NodeSCP', '1.0', 'Node Software Control Protocol · Local AI access to the open project.', lambda: NodeSCP)}
        for entry in entry_points(group='nodeengine.plugins'):
            if entry.name in self.plugins or not entry.name.replace('-', '').replace('_', '').isalnum():
                continue
            self.plugins[entry.name] = Plugin(entry.name, entry.dist.version, entry.dist.metadata.get('Summary', ''), entry.load)
        for key, plugin in self.plugins.items():
            if window.settings.value('plugins/' + key, False, type=bool):
                try:
                    self.enable(key)
                except Exception as error:
                    window.console.appendPlainText(f'{plugin.name}: {error}')

    def enable(self, key):
        plugin = self.plugins[key]
        if plugin.instance is not None:
            return
        instance = None
        try:
            instance = plugin.load()()
            instance.start(self.window)
        except Exception as error:
            plugin.error = str(error)
            if instance is not None:
                try:
                    instance.stop()
                except Exception as cleanup_error:
                    self.window.console.appendPlainText(f'{plugin.name} cleanup: {cleanup_error}')
            raise
        plugin.instance = instance
        plugin.error = ''

    def disable(self, key):
        plugin = self.plugins[key]
        if plugin.instance is not None:
            plugin.instance.stop()
            plugin.instance = None
        plugin.error = ''

    def close(self):
        for key in reversed(self.plugins):
            try:
                self.disable(key)
            except Exception as error:
                self.window.console.appendPlainText(f'{key}: {error}')
