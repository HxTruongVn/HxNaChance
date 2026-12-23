from __future__ import annotations

import importlib

from PySide6.QtWidgets import QApplication

from .windows import QtWorkshopWindow


class WindowManager:
    def _toggle_workshop_window(self, workshop_id: str) -> None:
        process = self._self_hosted_processes.get(workshop_id)
        if process is not None and process.poll() is None:
            self._close_workshop_by_id(workshop_id)
            return
        existing = self._workshop_windows.get(workshop_id)
        if existing is not None and existing.isVisible():
            existing.close()
            self._workshop_windows.pop(workshop_id, None)
            self._refresh_launcher_buttons()
            return
        self._open_workshop_window(workshop_id)

    def _refresh_launcher_buttons(self) -> None:
        for workshop_id, button in self._workshop_launcher_buttons.items():
            window = self._workshop_windows.get(workshop_id)
            process = self._self_hosted_processes.get(workshop_id)
            is_open = bool(
                (window is not None and window.isVisible())
                or (process is not None and process.poll() is None)
            )
            button.setText("CLOSE" if is_open else "OPEN")
            button.setProperty("openState", is_open)
            button.style().unpolish(button)
            button.style().polish(button)

    def _update_workspace_state_qt(self) -> None:
        active = self._active_workshop_id
        if active:
            self.workspace_label.setText(f"WORKSHOP / {active.upper()}")
            self.status_bar.showMessage(f"Active Workshop: {active}", 2500)
        else:
            self.workspace_label.setText("CORE / HOME")
            self.status_bar.showMessage("Active context: Core", 2500)
        for workshop_id, button in self._workshop_launcher_buttons.items():
            button.setProperty("activeState", workshop_id == active)
            button.style().unpolish(button)
            button.style().polish(button)
        self._refresh_context_action_state()

    def _session_workshop_ids(self) -> list[str]:
        """Return the immutable per-session order used by main's WindowManager."""
        return list(self._session_order)

    def _next_workshop_qt(self) -> None:
        order = self._session_workshop_ids()
        if not order:
            return
        self._active_workshop_index = (self._active_workshop_index + 1) % len(order)
        self._open_workshop_window(order[self._active_workshop_index])

    def _previous_workshop_qt(self) -> None:
        order = self._session_workshop_ids()
        if not order:
            return
        self._active_workshop_index = (self._active_workshop_index - 1) % len(order)
        self._open_workshop_window(order[self._active_workshop_index])

    def _close_active_workshop_qt(self) -> None:
        if self._active_workshop_id:
            self._close_workshop_by_id(self._active_workshop_id)

    def _close_workshop_by_id(self, workshop_id: str) -> None:
        window = self._workshop_windows.get(workshop_id)
        if window is not None:
            window.close()
            return
        process = self._self_hosted_processes.get(workshop_id)
        if process is not None and process.poll() is None:
            if process.stdin is not None:
                # EOF asks the independent UI to close and save its session.
                process.stdin.close()
            else:
                process.terminate()
        self._poll_workshop_processes()

    def _open_workshop_window(self, workshop_id: str) -> QtWorkshopWindow | None:
        existing = self._workshop_windows.get(workshop_id)
        if existing is not None:
            self._active_workshop_id = workshop_id
            if workshop_id in self._session_order:
                self._active_workshop_index = self._session_order.index(workshop_id)
            existing.showNormal()
            existing.raise_()
            existing.activateWindow()
            self._refresh_launcher_buttons()
            self._update_workspace_state_qt()
            return existing
        descriptor = next(
            (item for item in self._discovered_workshops if item.workshop_id == workshop_id),
            None,
        )
        if descriptor is None:
            raise KeyError(f"Workshop '{workshop_id}' không tồn tại trong Core discovery")
        if descriptor.self_hosted and descriptor.launcher:
            self._launch_self_hosted_workshop(
                workshop_id,
                {"self_hosted": True, "launcher": dict(descriptor.launcher)},
            )
            return None

        adapter = self._adapters.get(workshop_id)
        if adapter:
            title = adapter.title
            content = getattr(self, adapter.build)()
        else:
            if not descriptor.ui:
                raise KeyError(f"Workshop '{workshop_id}' không có UI descriptor hợp lệ")
            module = importlib.import_module(str(descriptor.ui["module"]))
            mixin_class = getattr(module, str(descriptor.ui["mixin_class"]))
            build_method = getattr(mixin_class, str(descriptor.ui["build_method"]))
            title = descriptor.name or workshop_id
            content = build_method(self)
        window = QtWorkshopWindow(workshop_id, title, content, self)
        window.core_resource_paths = dict(self._core_resource_paths)
        window.apply_theme(self._stylesheet())
        self._workshop_windows[workshop_id] = window
        if workshop_id not in self._workshop_order:
            self._workshop_order.append(workshop_id)
        self._place_workshop_window(window)
        self._active_workshop_id = workshop_id
        if workshop_id in self._session_order:
            self._active_workshop_index = self._session_order.index(workshop_id)
        window.closed.connect(self._on_workshop_closed)
        window.activated.connect(self._on_workshop_activated)
        window.show()
        window.raise_()
        window.activateWindow()
        self._refresh_launcher_buttons()
        self._update_workspace_state_qt()
        return window

    def _on_workshop_closed(self, workshop_id: str) -> None:
        self._workshop_windows.pop(workshop_id, None)
        # Match main: closing a Workshop clears the active target but does not
        # rewrite the session cursor. Next/Previous continue from that cursor.
        if self._active_workshop_id == workshop_id:
            self._active_workshop_id = None
            self.quick_run.setEnabled(False)
        self._refresh_launcher_buttons()
        self._update_workspace_state_qt()

    def _on_workshop_activated(self, workshop_id: str) -> None:
        self._active_workshop_id = workshop_id
        if workshop_id in self._session_order:
            self._active_workshop_index = self._session_order.index(workshop_id)
        self.quick_run.setEnabled(True)
        self._update_workspace_state_qt()
        self._refresh_launcher_buttons()

    def _place_workshop_window(self, window: QtWorkshopWindow) -> None:
        index = self._workshop_order.index(window.workshop_id) if window.workshop_id in self._workshop_order else 0
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        x = self.x() + self.width() + 8
        y = self.y() + index * 34
        if x + window.width() > available.right():
            x = max(available.left(), self.x() - window.width() - 8)
        if y + window.height() > available.bottom():
            y = max(available.top(), available.bottom() - window.height())
        window.move(x, y)
