"""Keep one QApplication alive across all editor test modules on Windows."""
import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope='session')
def app():
    # All editor modules share the same application lifetime.
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    yield application
    for widget in application.topLevelWidgets():
        widget.deleteLater()
    application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    application.processEvents()


@pytest.fixture(autouse=True)
def pump_gui_events(request):
    """Drain Windows/Qt notifications between tests that use the editor."""
    if 'app' not in request.fixturenames:
        yield
        return
    application = request.getfixturevalue('app')
    application.processEvents()
    yield
    application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    application.processEvents()


def pytest_addoption(parser):
    parser.addoption('--clean-native', action='store_true', help='Build native fixture in a fresh temporary directory')


@pytest.fixture(scope='session')
def native_session(tmp_path_factory, pytestconfig):
    # Imported test fixtures have a separate FixtureDef in each collecting module.
    # The session owner lives here so every module sees the same build directory.
    from tests.native_session import native_build
    with native_build(tmp_path_factory, pytestconfig) as run:
        yield run
