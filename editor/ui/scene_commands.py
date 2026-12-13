"""Scene edits share the graph's undo stack and update the one domain document."""
import pickle
import zlib

from PySide6.QtGui import QUndoCommand


class SceneCommand(QUndoCommand):
    # These bytes live only on the in-process undo stack. Project files never
    # supply a serialized snapshot. Preserve tuples, numeric types and aliases.
    @staticmethod
    def _snapshot(scene):
        return zlib.compress(pickle.dumps(scene, protocol=5), level=1)

    def __init__(self, window, label, after, selection=None):
        super().__init__(label)
        self.window = window
        stack = window.adapter.graph.undo_stack()
        previous = stack.command(stack.index() - 1) if stack.index() else None
        self.before = self._snapshot(window.scene)
        if isinstance(previous, SceneCommand) and previous.after == self.before:
            self.before = previous.after
        self.after = self._snapshot(after)
        self.before_selection, self.after_selection = tuple(window.selected_entity_ids()), selection

    def _apply(self, snapshot, selection):
        self.window.apply_scene(pickle.loads(zlib.decompress(snapshot)), selection)

    def redo(self):
        self._apply(self.after, self.after_selection)

    def undo(self):
        self._apply(self.before, self.before_selection)
