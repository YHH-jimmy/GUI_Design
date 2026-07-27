from dataclasses import dataclass

from PySide6.QtCore import (
    QEvent,
    QObject,
    QRect,
    QSettings,
    QSize,
    QTimer,
    Signal,
)
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import QMenu

from .detached_view_window import DetachedViewWindow
from .docked_view_container import DockedViewContainer
from .view_descriptor import ViewDescriptor


@dataclass
class _ManagedView:
    descriptor: ViewDescriptor
    host: DockedViewContainer
    window: DetachedViewWindow
    action: QAction
    detached: bool = False
    locked: bool = False
    available: bool = True
    saved_widget_constraints: tuple[QSize, QSize] | None = None


class ViewManager(QObject):
    viewDetached = Signal(str)
    viewAttached = Signal(str)
    viewSizeChanged = Signal(str, int, int)

    def __init__(
        self,
        settings: QSettings,
        view_menu: QMenu,
        parent=None,
    ):
        super().__init__(parent)
        self.settings = settings
        self.view_menu = view_menu
        self._views: dict[str, _ManagedView] = {}
        self._shutting_down = False
        self._state_timer = QTimer(self)
        self._state_timer.setSingleShot(True)
        self._state_timer.timeout.connect(self.save_all_states)

    def register(
        self,
        descriptor: ViewDescriptor,
        host: DockedViewContainer,
    ) -> QAction:
        view_id = descriptor.view_id
        if view_id in self._views:
            raise ValueError(f"View is already registered: {view_id}")
        host.set_view(descriptor.widget)
        window = DetachedViewWindow(descriptor.title)
        window.resize(*descriptor.default_size)
        action = self.view_menu.addAction(f"Detach {descriptor.title}")
        action.setCheckable(True)
        managed = _ManagedView(
            descriptor=descriptor,
            host=host,
            window=window,
            action=action,
        )
        self._views[view_id] = managed
        action.toggled.connect(
            lambda detached, current=view_id: self.set_detached(
                current,
                detached,
            )
        )
        window.attachRequested.connect(
            lambda current=view_id: self.set_detached(current, False)
        )
        window.geometryChanged.connect(
            lambda current=view_id: self._view_geometry_changed(current)
        )
        descriptor.widget.installEventFilter(self)
        self._update_action_enabled(managed)
        return action

    def restore_all(self) -> None:
        for view_id, managed in self._views.items():
            detached = self.settings.value(
                self._state_key(view_id, "detached"),
                False,
                type=bool,
            )
            if detached and managed.descriptor.detachable:
                self.set_detached(
                    view_id,
                    True,
                    restore_geometry=True,
                    persist=False,
                )

    def set_detached(
        self,
        view_id: str,
        detached: bool,
        *,
        restore_geometry: bool = False,
        persist: bool = True,
    ) -> None:
        managed = self._view(view_id)
        detached = bool(detached)
        if detached == managed.detached:
            self._set_action_checked(managed, detached)
            return
        if (
            self._shutting_down
            or managed.locked
            or not managed.available
            or (detached and not managed.descriptor.detachable)
        ):
            self._set_action_checked(managed, managed.detached)
            return
        if detached:
            self._detach(managed, restore_geometry)
        else:
            self._attach(managed)
        if persist:
            self.save_view_state(view_id)

    def _detach(
        self,
        managed: _ManagedView,
        restore_geometry: bool,
    ) -> None:
        descriptor = managed.descriptor
        self._call(descriptor.before_detach)
        widget = managed.host.take_view()
        managed.window.set_view(widget)
        managed.detached = True
        self._set_action_checked(managed, True)
        if restore_geometry:
            geometry = self.settings.value(
                self._state_key(descriptor.view_id, "geometry")
            )
            if geometry is not None:
                managed.window.restoreGeometry(geometry)
        preferred_screen = self.settings.value(
            self._state_key(descriptor.view_id, "screen")
        )
        self._ensure_window_on_screen(
            managed.window,
            None if preferred_screen is None else str(preferred_screen),
        )
        managed.window.show()
        if restore_geometry and self.settings.value(
            self._state_key(descriptor.view_id, "maximized"),
            False,
            type=bool,
        ):
            managed.window.showMaximized()
        self._call(descriptor.after_detach)
        self._schedule_view_refresh(managed)
        self.viewDetached.emit(descriptor.view_id)
        self._emit_size(descriptor.view_id)

    def _attach(self, managed: _ManagedView) -> None:
        descriptor = managed.descriptor
        self._call(descriptor.before_attach)
        self.save_view_state(descriptor.view_id)
        widget = managed.window.take_view()
        managed.window.hide()
        managed.host.set_view(widget)
        managed.detached = False
        self._set_action_checked(managed, False)
        self._call(descriptor.after_attach)
        self._schedule_view_refresh(managed)
        self.viewAttached.emit(descriptor.view_id)
        self._emit_size(descriptor.view_id)

    def set_locked(self, view_id: str, locked: bool) -> None:
        managed = self._view(view_id)
        locked = bool(locked)
        if locked == managed.locked:
            return
        managed.locked = locked
        managed.window.set_locked(managed.locked and managed.detached)
        widget = managed.descriptor.widget
        if locked and not managed.detached:
            managed.saved_widget_constraints = (
                widget.minimumSize(),
                widget.maximumSize(),
            )
            widget.setMinimumSize(widget.size())
            widget.setMaximumSize(widget.size())
        elif managed.saved_widget_constraints is not None:
            minimum, maximum = managed.saved_widget_constraints
            widget.setMinimumSize(minimum)
            widget.setMaximumSize(maximum)
            managed.saved_widget_constraints = None
        self._update_action_enabled(managed)

    def set_available(self, view_id: str, available: bool) -> None:
        managed = self._view(view_id)
        managed.available = bool(available)
        self._update_action_enabled(managed)

    def is_detached(self, view_id: str) -> bool:
        return self._view(view_id).detached

    def window(self, view_id: str) -> DetachedViewWindow:
        return self._view(view_id).window

    def action(self, view_id: str) -> QAction:
        return self._view(view_id).action

    def save_view_state(self, view_id: str) -> None:
        managed = self._view(view_id)
        self.settings.setValue(
            self._state_key(view_id, "detached"),
            managed.detached,
        )
        if managed.detached:
            self.settings.setValue(
                self._state_key(view_id, "geometry"),
                managed.window.saveGeometry(),
            )
            self.settings.setValue(
                self._state_key(view_id, "maximized"),
                managed.window.isMaximized(),
            )
            screen = managed.window.screen()
            if screen is not None:
                self.settings.setValue(
                    self._state_key(view_id, "screen"),
                    screen.name(),
                )

    def save_all_states(self) -> None:
        for view_id in self._views:
            self.save_view_state(view_id)
        self.settings.sync()

    def shutdown(self) -> None:
        if self._shutting_down:
            return
        self._shutting_down = True
        self.save_all_states()
        for managed in self._views.values():
            managed.window.begin_shutdown()
            managed.window.close()

    def eventFilter(self, watched, event) -> bool:
        if event.type() in {
            QEvent.Type.Resize,
            QEvent.Type.Show,
            QEvent.Type.ScreenChangeInternal,
            QEvent.Type.DevicePixelRatioChange,
        }:
            for view_id, managed in self._views.items():
                if watched is managed.descriptor.widget:
                    QTimer.singleShot(
                        0,
                        lambda current=view_id: self._emit_size(current),
                    )
                    break
        return super().eventFilter(watched, event)

    def _view_geometry_changed(self, view_id: str) -> None:
        managed = self._view(view_id)
        if managed.detached:
            self._state_timer.start(250)
            self._emit_size(view_id)

    def _emit_size(self, view_id: str) -> None:
        managed = self._view(view_id)
        provider = managed.descriptor.size_provider
        if provider is None:
            widget = managed.descriptor.widget
            ratio = float(widget.devicePixelRatioF())
            width = max(1, int(widget.width() * ratio))
            height = max(1, int(widget.height() * ratio))
        else:
            width, height = provider()
        self.viewSizeChanged.emit(view_id, int(width), int(height))

    def _schedule_view_refresh(self, managed: _ManagedView) -> None:
        hook = managed.descriptor.refresh
        if hook is None:
            return
        QTimer.singleShot(0, hook)
        QTimer.singleShot(100, hook)

    def _update_action_enabled(self, managed: _ManagedView) -> None:
        managed.action.setEnabled(
            managed.descriptor.detachable
            and managed.available
            and not managed.locked
        )

    @staticmethod
    def _set_action_checked(
        managed: _ManagedView,
        checked: bool,
    ) -> None:
        managed.action.blockSignals(True)
        managed.action.setChecked(checked)
        managed.action.blockSignals(False)

    @staticmethod
    def _call(hook) -> None:
        if hook is not None:
            hook()

    @staticmethod
    def _ensure_window_on_screen(
        window: DetachedViewWindow,
        preferred_screen_name: str | None,
    ) -> None:
        screens = QGuiApplication.screens()
        if not screens:
            return
        frame = window.frameGeometry()
        if any(
            screen.availableGeometry().intersects(frame)
            for screen in screens
        ):
            return
        screen = next(
            (
                candidate
                for candidate in screens
                if candidate.name() == preferred_screen_name
            ),
            None,
        )
        screen = screen or QGuiApplication.primaryScreen() or screens[0]
        available = screen.availableGeometry()
        width = min(max(480, frame.width()), available.width())
        height = min(max(360, frame.height()), available.height())
        target = QRect(0, 0, width, height)
        target.moveCenter(available.center())
        window.setGeometry(target)

    def _view(self, view_id: str) -> _ManagedView:
        try:
            return self._views[view_id]
        except KeyError as exc:
            raise KeyError(f"Unknown view: {view_id}") from exc

    @staticmethod
    def _state_key(view_id: str, name: str) -> str:
        return f"workspace/views/{view_id}/{name}"
