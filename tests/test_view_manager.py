import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from tum_bag_gui.gui.workspace import (
    DockedViewContainer,
    ViewDescriptor,
    ViewManager,
)


def app():
    return QApplication.instance() or QApplication([])


def test_view_manager_detaches_parentless_non_modal_window_and_reattaches(
    tmp_path,
):
    application = app()
    settings = QSettings(
        str(tmp_path / "views.ini"),
        QSettings.Format.IniFormat,
    )
    menu = QMenu()
    manager = ViewManager(settings, menu)
    host = DockedViewContainer()
    widget = QWidget()
    action = manager.register(
        ViewDescriptor("example", "Example View", widget),
        host,
    )

    action.setChecked(True)
    application.processEvents()
    window = manager.window("example")
    assert manager.is_detached("example")
    assert window.parent() is None
    assert not window.isModal()
    assert window.centralWidget() is widget
    assert host.view() is None

    window.close()
    application.processEvents()
    assert not manager.is_detached("example")
    assert host.view() is widget
    assert not action.isChecked()
    manager.shutdown()


def test_view_manager_lock_blocks_state_change_and_freezes_detached_size(
    tmp_path,
):
    application = app()
    settings = QSettings(
        str(tmp_path / "views.ini"),
        QSettings.Format.IniFormat,
    )
    manager = ViewManager(settings, QMenu())
    host = DockedViewContainer()
    manager.register(
        ViewDescriptor("example", "Example View", QWidget()),
        host,
    )

    manager.set_locked("example", True)
    manager.set_detached("example", True)
    assert not manager.is_detached("example")
    assert not manager.action("example").isEnabled()

    manager.set_locked("example", False)
    manager.set_detached("example", True)
    application.processEvents()
    window = manager.window("example")
    size = window.size()
    manager.set_locked("example", True)
    assert window.minimumSize() == size
    assert window.maximumSize() == size
    window.close()
    application.processEvents()
    assert manager.is_detached("example")
    manager.set_locked("example", False)
    manager.set_detached("example", False)
    manager.shutdown()


def test_view_manager_restores_detached_state_and_geometry(tmp_path):
    application = app()
    settings = QSettings(
        str(tmp_path / "views.ini"),
        QSettings.Format.IniFormat,
    )
    first = ViewManager(settings, QMenu())
    first_host = DockedViewContainer()
    first.register(
        ViewDescriptor("example", "Example View", QWidget()),
        first_host,
    )
    first.set_detached("example", True)
    first.window("example").resize(720, 540)
    application.processEvents()
    first.save_all_states()
    first.shutdown()

    restored = ViewManager(settings, QMenu())
    restored_host = DockedViewContainer()
    widget = QWidget()
    restored.register(
        ViewDescriptor("example", "Example View", widget),
        restored_host,
    )
    restored.restore_all()
    application.processEvents()
    assert restored.is_detached("example")
    assert restored.window("example").centralWidget() is widget
    assert restored.action("example").isChecked()
    restored.shutdown()


def test_view_manager_emits_custom_physical_view_size(tmp_path):
    application = app()
    settings = QSettings(
        str(tmp_path / "views.ini"),
        QSettings.Format.IniFormat,
    )
    manager = ViewManager(settings, QMenu())
    host = DockedViewContainer()
    widget = QWidget()
    sizes = []
    manager.viewSizeChanged.connect(
        lambda view_id, width, height: sizes.append(
            (view_id, width, height)
        )
    )
    manager.register(
        ViewDescriptor(
            "example",
            "Example View",
            widget,
            size_provider=lambda: (1280, 720),
        ),
        host,
    )
    widget.resize(640, 360)
    application.processEvents()
    assert ("example", 1280, 720) in sizes
    manager.shutdown()


def test_view_manager_disables_non_detachable_view(tmp_path):
    settings = QSettings(
        str(tmp_path / "views.ini"),
        QSettings.Format.IniFormat,
    )
    manager = ViewManager(settings, QMenu())
    host = DockedViewContainer()
    manager.register(
        ViewDescriptor(
            "fixed",
            "Fixed View",
            QWidget(),
            detachable=False,
        ),
        host,
    )
    assert not manager.action("fixed").isEnabled()
    manager.set_detached("fixed", True)
    assert not manager.is_detached("fixed")
    manager.shutdown()
