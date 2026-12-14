"""Import formulas into the active scene using a single undo command."""
from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from editor.core.script_library import import_library
from .functions import FunctionsCommand


def choose_library(window):
    path, _ = QFileDialog.getOpenFileName(
        window, 'Import Script Library', str(window.project_path.parent),
        'Game formulas (*.js *.mjs *.py);;JavaScript (*.js *.mjs);;Python (*.py)')
    if not path:
        return
    path = Path(path)
    prefix, ok = QInputDialog.getText(
        window, 'Import Script Library',
        'Function prefix (optional)\nNumeric formulas become editable native nodes.',
        text=path.stem)
    if not ok:
        return
    before = {f['id']: f for f in window.adapter.functions}
    try:
        definitions = import_library(path, window.adapter.functions, prefix=prefix,
                                     schema=getattr(window.adapter.registry, 'type_schema', None))
        changed = [f for f in definitions if before.get(f['id']) != f]
        if not changed:
            window.statusBar().showMessage('Script library is up to date', 5000)
            return
        graph = window.adapter.document()
        graph['functions'] = definitions
        window._compile_snapshot(window.snapshot_project(preview=True, graph=graph))
    except (OSError, ValueError, RuntimeError) as exc:
        QMessageBox.warning(window, 'Cannot import script library', str(exc))
        return
    summary = [f"{'Update' if f['id'] in before else 'Add'}  {f['name']}" for f in changed]
    message = '\n'.join(summary[:12])
    if len(summary) > 12:
        message += f'\n… and {len(summary) - 12} more'
    if QMessageBox.question(window, f'Import {len(changed)} functions?', message) != QMessageBox.Yes:
        return
    window.adapter.graph.undo_stack().push(FunctionsCommand(window, definitions, 'Import script library'))
    window.library_search.setText(prefix.strip() or changed[0]['name'])
    window.statusBar().showMessage(f'Imported {len(changed)} functions from {path.name}', 6000)
