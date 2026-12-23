from __future__ import annotations

import json
import os
import subprocess
import traceback
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, QObject, QThread, QTimer, Signal, Qt
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import QApplication, QFileDialog, QFormLayout, QFrame, QGroupBox, QHBoxLayout, QLineEdit, QLabel, QListWidget, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QScrollArea, QTabWidget, QWidget, QVBoxLayout, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox

from app.workshop_discovery import discover_workshops
from app.commands.context import CommandContext, ContextCommandRouter, WorkspaceKind
from app.commands.providers import CoreCommandProvider, PipelineCommandProvider, WorkshopCommandProvider
from setup.runtime_manager import RuntimeManager
from ui.config_store import ConfigStore
from ui.theme_controller import ThemeController
from .adapters import BINDINGS
from .window_manager import WindowManager
from .process_manager import ProcessManager
from .pipeline import PipelineController
from .layout_adapter import LayoutAdapter
from .photo_adapter import PhotoAdapter
from .onboarding_adapter import OnboardingAdapter
from .windows import QtWorkshopWindow, QtSidePanelWindow, canonical_logo_icon, canonical_title_logo, PROJECT_ROOT


class _WeightSyncWorker(QObject):
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, project_root: Path) -> None:
        super().__init__()
        self.project_root = project_root

    def run(self) -> None:
        try:
            from setup.weight_manager import CoreWeightManager
            manager = CoreWeightManager(self.project_root)
            failed = manager.sync_declared_resources_via_gate()
            inventory = manager.inventory()
            resolved = {resource_id: record.get("path") for resource_id, record in inventory.items() if isinstance(record, dict) and manager.resolve(resource_id) is not None}
            self.finished.emit({"inventory": len(inventory), "failed": failed, "resolved": resolved})
        except Exception as exc:
            self.failed.emit(str(exc))


class QtNaChanceWindow(WindowManager, ProcessManager, PipelineController,
                       LayoutAdapter, PhotoAdapter, OnboardingAdapter, QMainWindow):
    """Qt presentation for the current NaChance runtime and Workshops."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("NaChance")
        self.setWindowIcon(canonical_logo_icon())
        self.resize(1180, 760)
        self._layout_thread: QThread | None = None
        self._layout_worker: Any = None
        self._photo_engine: Any = None
        self._photo_revision_registry = None
        self._photo_current_state_fingerprint: str | None = None
        self._photo_request_generation = 0
        self._photo_thread: QThread | None = None
        self._photo_worker: Any = None
        self._weight_thread: QThread | None = None
        self._weight_worker: _WeightSyncWorker | None = None
        self._core_resource_paths: dict[str, str] = {}
        self._source_path = ""
        self._photo_source_paths: list[str] = []
        self._photo_orientation_queue: dict[str, Any] | None = None
        self._workshop_windows: dict[str, QtWorkshopWindow] = {}
        self._side_panel_windows: dict[str, QtSidePanelWindow] = {}
        self._self_hosted_processes: dict[str, subprocess.Popen[Any]] = {}
        self._process_timer = QTimer(self)
        self._process_timer.setInterval(400)
        self._process_timer.timeout.connect(self._poll_workshop_processes)
        self._workshop_order: list[str] = []
        self._active_workshop_id: str | None = None
        self._active_workshop_index = -1
        self._config_store = ConfigStore()
        self.save_dir = str(Path(self._config_store.get("save_dir", Path.home() / "Pictures" / "ANHTHE")))
        Path(self.save_dir).mkdir(parents=True, exist_ok=True)
        self._theme_controller = ThemeController(PROJECT_ROOT / "config" / "presets" / "themes.json")
        self._config_path = self._config_store.path  # legacy inspection compatibility
        self._font_scale = self._theme_controller.clamp_font_scale(self._config_store.get("font_scale", 1.0))
        self._themes = self._theme_controller.themes
        self._theme_groups = self._theme_controller.groups()
        self._theme_name = self._theme_controller.normalize_name(self._config_store.get("theme"))
        self._theme = self._theme_controller.palette(self._theme_name)
        self._theme_actions: dict[str, QAction] = {}
        self._photo_menu_actions: dict[str, QAction] = {}
        self._context_actions: dict[str, QAction] = {}
        self._managed_workshop_watcher = None
        self._workshop_change_pending = False
        self._workshop_change_payload: tuple[Any, Any] | None = None
        self._command_router = ContextCommandRouter([
            PipelineCommandProvider(), WorkshopCommandProvider(), CoreCommandProvider()
        ])
        self._discovered_workshops = discover_workshops(PROJECT_ROOT / "workshops", load_ui=False)
        order = {key: index for index, key in enumerate(BINDINGS)}
        self._discovered_workshops.sort(key=lambda item: order.get(item.workshop_id, len(order)))
        self._adapters = {
            item.workshop_id: BINDINGS[item.workshop_id]
            for item in self._discovered_workshops
            if item.workshop_id in BINDINGS and not item.self_hosted
        }
        self._session_order = [item.workshop_id for item in self._discovered_workshops]
        self._active_workshop_index = 0 if self._session_order else -1
        from app.pipeline_store import PipelineStore
        self.pipeline_store = PipelineStore(PROJECT_ROOT / "data" / "pipelines.db")
        self._build_actions()
        self._build_ui()
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        self._install_core_shortcuts_qt()
        self._load_runtime_report()
        self._start_workshop_watcher_qt()

    def _build_actions(self) -> None:
        file_menu = self.menuBar().addMenu("&File")
        open_action = QAction("Open image…", self)
        open_action.setShortcut("Ctrl+O")
        open_action.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
        open_action.triggered.connect(self._open_input_qt)
        file_menu.addAction(open_action)
        choose_save_dir = QAction("Choose Save Folder…", self)
        choose_save_dir.triggered.connect(self._choose_save_dir_qt)
        file_menu.addAction(choose_save_dir)
        open_save_dir = QAction("Open Save Folder", self)
        open_save_dir.triggered.connect(self._open_save_dir_qt)
        file_menu.addAction(open_save_dir)
        saved_state_action = QAction("Open Saved State…", self)
        saved_state_action.setShortcut("Ctrl+Shift+O")
        saved_state_action.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
        saved_state_action.triggered.connect(self._open_saved_state_qt)
        file_menu.addAction(saved_state_action)
        file_menu.addSeparator()
        exit_action = QAction("Exit", self)
        exit_action.setShortcut("Ctrl+Q")
        exit_action.triggered.connect(self.close)
        file_menu.addAction(exit_action)

        edit_menu = self.menuBar().addMenu("&Edit")
        for label, shortcut, handler in (
            ("Undo", "Ctrl+Z", lambda: self._dispatch_context_command("edit.undo", self._undo_qt)),
            ("Redo", "Ctrl+Y", lambda: self._dispatch_context_command("edit.redo", self._redo_qt)),
            ("Save", "Ctrl+S", lambda: self._dispatch_context_command("file.save", self._save_state_qt)),
        ):
            action = QAction(label, self)
            action.setShortcut(shortcut)
            action.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
            action.triggered.connect(handler)
            edit_menu.addAction(action)
            self._context_actions[label.lower()] = action
        edit_menu.addSeparator()
        self._refresh_context_action_state()
        refresh_action = QAction("Refresh runtime", self)
        refresh_action.triggered.connect(self._load_runtime_report)
        edit_menu.addAction(refresh_action)

        pipeline_menu = self.menuBar().addMenu("&Pipeline")
        pipeline_open = QAction("Open Pipeline Builder", self)
        pipeline_open.triggered.connect(self._show_pipeline_builder_qt)
        pipeline_menu.addAction(pipeline_open)
        pipeline_run = QAction("Run active pipeline", self)
        pipeline_run.setShortcut("Ctrl+R")
        pipeline_run.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
        pipeline_run.triggered.connect(self._shortcut_run_qt)
        pipeline_menu.addAction(pipeline_run)

        window_menu = self.menuBar().addMenu("&Window")
        core_action = QAction("Core", self)
        core_action.triggered.connect(lambda: self._select_tab(0))
        window_menu.addAction(core_action)
        for item in self._discovered_workshops:
            workshop_menu = window_menu.addMenu(item.menu_label or item.workshop_name)
            open_action = QAction("Open / Focus", self)
            open_action.triggered.connect(lambda checked=False, wid=item.workshop_id: self._open_workshop_window(wid))
            workshop_menu.addAction(open_action)
            close_action = QAction("Close", self)
            close_action.triggered.connect(lambda checked=False, wid=item.workshop_id: self._close_workshop_by_id(wid))
            workshop_menu.addAction(close_action)
            adapter = self._adapters.get(item.workshop_id)
            if adapter:
                getattr(self, adapter.menu)(workshop_menu)
        window_menu.addSeparator()
        preview_active = QAction("Preview active Workshop", self)
        preview_active.setShortcut("F2")
        # EventFilter owns F2 across detached Workshop windows; this QAction
        # keeps the menu/shortcut contract without competing globally.
        preview_active.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        preview_active.triggered.connect(self._toggle_active_preview_qt)
        window_menu.addAction(preview_active)
        next_action = QAction("Next Workshop", self)
        next_action.setShortcut("Ctrl+`")
        next_action.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
        next_action.triggered.connect(self._next_workshop_qt)
        window_menu.addAction(next_action)
        previous_action = QAction("Previous Workshop", self)
        previous_action.setShortcut("Ctrl+Shift+`")
        previous_action.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
        previous_action.triggered.connect(self._previous_workshop_qt)
        window_menu.addAction(previous_action)
        close_active = QAction("Close active Workshop", self)
        close_active.setShortcut("Ctrl+W")
        close_active.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
        close_active.triggered.connect(self._close_active_workshop_qt)
        window_menu.addAction(close_active)

        view_menu = self.menuBar().addMenu("&View")
        view_menu.addAction("Mini", lambda: self._set_display_mode_qt("mini"))
        view_menu.addAction("Full Screen", lambda: self._set_display_mode_qt("full"))
        view_menu.addAction("Half Screen", lambda: self._set_display_mode_qt("half"))
        view_menu.addSeparator()
        self.inspector_action = QAction("Inspector", self)
        self.inspector_action.setCheckable(True)
        self.inspector_action.setChecked(True)
        self.inspector_action.triggered.connect(self._toggle_inspector)
        view_menu.addAction(self.inspector_action)
        status_action = QAction("Status bar", self)
        status_action.setCheckable(True)
        status_action.setChecked(True)
        status_action.triggered.connect(lambda checked: self.status_label.setVisible(checked))
        view_menu.addAction(status_action)
        theme_menu = view_menu.addMenu("Theme")
        font_menu = view_menu.addMenu("Font size")
        font_group = QActionGroup(self)
        font_group.setExclusive(True)
        for percent in (90, 100, 110, 125, 150):
            font_action = QAction(f"{percent}%", self)
            font_action.setCheckable(True)
            font_action.setChecked(round(self._font_scale * 100) == percent)
            font_action.triggered.connect(lambda checked=False, value=percent / 100: self._on_font_scale_change(value))
            font_group.addAction(font_action)
            font_menu.addAction(font_action)
        theme_group = QActionGroup(self)
        theme_group.setExclusive(True)
        for category in sorted(self._theme_groups, key=str.casefold):
            category_menu = theme_menu.addMenu(category)
            for theme_name in self._theme_groups[category]:
                theme_action = QAction(theme_name, self)
                theme_action.setCheckable(True)
                theme_action.setChecked(theme_name == self._theme_name)
                theme_action.triggered.connect(lambda checked=False, name=theme_name: self._on_theme_change(name))
                theme_group.addAction(theme_action)
                category_menu.addAction(theme_action)
                self._theme_actions[theme_name] = theme_action

        tool_menu = self.menuBar().addMenu("&Tool")
        runtime_menu = tool_menu.addMenu("Runtime")
        runtime_menu.addAction("Open Runtime", self._load_runtime_report)
        runtime_menu.addAction("Workshop Requirements & Overlap…", self._show_workshop_requirements_qt)
        system_tools = tool_menu.addMenu("System")
        system_tools.addAction("Resource Compatibility…", self._show_resource_compatibility_qt)
        system_tools.addAction("Sync Workshop Models…", self._start_core_weight_sync)
        system_tools.addAction("Show Environment Report", self._show_environment_report_qt)
        system_tools.addAction("Check Workshop manifests", self._check_workshops_qt)

        help_menu = self.menuBar().addMenu("&Help")
        about_action = QAction("About NaChance", self)
        about_action.triggered.connect(self._show_about)
        help_menu.addAction(about_action)

    def _noop_context_action(self) -> None:
        self.log.appendPlainText("Command is reserved for the active Core/Workshop context.")

    def _current_command_context(self) -> CommandContext:
        focused = QApplication.focusWidget()
        if isinstance(focused, (QLineEdit, QPlainTextEdit)):
            return CommandContext(kind=WorkspaceKind.TEXT_INPUT, workspace_id="text-input", target=focused, focused_widget=focused, metadata={"host": self})
        workshop_id = self._active_workshop_id
        target = self._workshop_windows.get(workshop_id or "")
        if workshop_id:
            kind = WorkspaceKind.PIPELINE if workshop_id == "pipeline" else WorkspaceKind.WORKSHOP
            return CommandContext(kind=kind, workspace_id=workshop_id, target=target, metadata={"host": self})
        return CommandContext(kind=WorkspaceKind.CORE, workspace_id="core", target=self, metadata={"host": self})

    def _install_core_shortcuts_qt(self) -> None:
        # Keyboard commands are routed by eventFilter so they remain reliable
        # when focus is inside a separate Workshop top-level window.
        self._qt_shortcuts = []

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() != QEvent.Type.KeyPress:
            return super().eventFilter(watched, event)
        key_event = event
        if getattr(key_event, "isAutoRepeat", lambda: False)():
            return super().eventFilter(watched, event)
        modifiers = key_event.modifiers()
        key = key_event.key()
        control = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        alt = bool(modifiers & Qt.KeyboardModifier.AltModifier)
        if key == Qt.Key.Key_F2 and not control and not shift and not alt:
            self._toggle_active_preview_qt()
            return True
        if key == Qt.Key.Key_R and control and not shift and not alt:
            self._shortcut_run_qt()
            return True
        if key == Qt.Key.Key_QuoteLeft and control and alt and not shift:
            self._return_to_core_qt()
            return True
        if key == Qt.Key.Key_QuoteLeft and control and shift and not alt:
            self._previous_workshop_qt()
            return True
        if key == Qt.Key.Key_QuoteLeft and control and not shift and not alt:
            self._next_workshop_qt()
            return True
        if key == Qt.Key.Key_Escape and not control and not shift and not alt:
            self._cancel_active_qt()
            return True
        if key == Qt.Key.Key_W and control and not shift and not alt:
            self._close_active_workshop_qt()
            return True
        return super().eventFilter(watched, event)

    def _shop_action(self, wid, callback):
        def invoke():
            self._open_workshop_window(wid)
            callback()
        return invoke

    def _open_input_qt(self) -> None:
        adapter = self._adapters.get(self._active_workshop_id)
        if adapter and adapter.choose:
            getattr(self, adapter.choose)()
            return
        path, _ = QFileDialog.getOpenFileName(self, "Core input", "", "Images (*.png *.jpg *.jpeg *.bmp)")
        if path:
            self._source_path = path
            self.status_bar.showMessage(path, 5000)

    def _toggle_active_preview_qt(self) -> None:
        adapter = self._adapters.get(self._active_workshop_id)
        if adapter and adapter.preview:
            getattr(self, adapter.preview)()

    def _cancel_active_qt(self) -> None:
        if self._layout_thread is not None and self._layout_thread.isRunning():
            self._cancel_layout_qt()
        if self._photo_thread is not None and self._photo_thread.isRunning():
            self._cancel_photo_qt()

    def _shortcut_run_qt(self) -> None:
        context = self._current_command_context()
        if context.kind is WorkspaceKind.CORE:
            if self._selected_pipeline_qt():
                self._run_selected_pipeline_qt()
            return
        command_id = {
            WorkspaceKind.PIPELINE: "pipeline.run",
            WorkspaceKind.WORKSHOP: "workshop.run",
        }.get(context.kind)
        if command_id:
            self._dispatch_context_command(command_id, self._run_active_workshop_qt)

    def _return_to_core_qt(self) -> None:
        for workshop_id in list(self._workshop_windows):
            self._close_workshop_by_id(workshop_id)
        self._active_workshop_id = None
        self._update_workspace_state_qt()
        self.quick_run.setEnabled(False)
        self._refresh_context_action_state()
        self.raise_()
        self.activateWindow()

    def _refresh_context_action_state(self) -> None:
        context = self._current_command_context()
        for label, action in self._context_actions.items():
            command_id = {"undo": "edit.undo", "redo": "edit.redo", "save": "file.save"}.get(label)
            command = self._command_router.resolve(command_id, context) if command_id else None
            action.setEnabled(True if command is None else command.is_enabled())

    def _dispatch_context_command(self, command_id: str, fallback=None) -> None:
        context = self._current_command_context()
        command = self._command_router.resolve(command_id, context)
        if command is not None and command.is_enabled():
            command.execute()
            return
        if context.kind is WorkspaceKind.TEXT_INPUT:
            return
        if callable(fallback):
            fallback()

    def _undo_qt(self) -> None:
        target = self._workshop_windows.get(self._active_workshop_id or "")
        callback = getattr(target, "undo", None) or getattr(target, "_undo", None)
        if callable(callback):
            callback()
        else:
            self.log.appendPlainText("Undo: active Workshop chưa cung cấp document history.")

    def _redo_qt(self) -> None:
        target = self._workshop_windows.get(self._active_workshop_id or "")
        callback = getattr(target, "redo", None) or getattr(target, "_redo", None)
        if callable(callback):
            callback()
        else:
            self.log.appendPlainText("Redo: active Workshop chưa cung cấp document history.")

    def _state_payload_qt(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"version": 1, "theme": self._theme_name, "active_workshop": self._active_workshop_id}
        if hasattr(self, "layout_preset_vars"):
            payload["layout"] = self._layout_config_qt()
            payload["layout"]["advanced_expanded"] = self.layout_advanced_body.isVisible()
        if hasattr(self, "photo_preset"):
            payload["photo"] = {"preset": self.photo_preset.currentData(), "options": self._photo_options_qt(), "background_mode": self.photo_bg_mode.currentText(), "background_hex": self.photo_bg_hex.text()}
        if hasattr(self, "repo_source"):
            payload["onboarding"] = {"source": self.repo_source.text(), "profile": {key: field.text() for key, field in self.repo_profile_fields.items()}, "plan": self.repo_plan.currentData().value if hasattr(self.repo_plan.currentData(), "value") else self.repo_plan.currentData()}
        return payload

    def _save_current_state(self) -> None:
        self._save_state_qt()

    def save_workspace(self) -> None:
        self._save_state_qt()

    def _document_for_qt_state(self):
        from PIL import Image
        from core.document import Document
        source = self._source_path or getattr(self, "_latest_output_path", "")
        if not source or not Path(source).is_file():
            return None
        image = __import__("numpy").asarray(Image.open(source).convert("RGB")).copy()
        return Document(str(source), image)

    def _save_state_qt(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save NaChance State", "nachance-state.nachance-state", "NaChance State (*.nachance-state)")
        if not path:
            return
        try:
            document = self._document_for_qt_state()
            if document is None:
                raise ValueError("Chưa có ảnh nguồn hoặc output để tạo state bundle.")
            if not path.endswith(".nachance-state"):
                path += ".nachance-state"
            active = self._active_workshop_id or "core"
            state = dict(self._state_payload_qt().get(active) or {})
            document.save_state(path, workshop_id=active, workshop_version=None, workshop_state=state)
            self.status_bar.showMessage(f"Đã lưu state bundle: {path}", 4000)
        except (ImportError, OSError, ValueError, TypeError) as exc:
            QMessageBox.critical(self, "Save State", str(exc))

    def _choose_save_dir_qt(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose Save Folder", self.save_dir)
        if not folder:
            return
        self.save_dir = str(Path(folder).resolve())
        self._config_store.update(save_dir=self.save_dir)
        self.status_bar.showMessage(f"Thư mục lưu: {self.save_dir}", 3000)

    def _open_save_dir_qt(self) -> None:
        import subprocess
        import sys
        path = Path(self.save_dir)
        path.mkdir(parents=True, exist_ok=True)
        try:
            if sys.platform.startswith("win"):
                os.startfile(str(path))
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except OSError as exc:
            self.status_bar.showMessage(f"Không mở được thư mục lưu: {exc}", 4000)

    def _open_saved_state_qt(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open Saved State", "", "NaChance State (*.nachance-state *.json)")
        if not path:
            return
        try:
            if path.endswith(".nachance-state"):
                from core.document import Document
                import tempfile
                document, manifest = Document.load_state(path)
                output_path = str(Path(tempfile.gettempdir()) / "nachance_restored_state.png")
                from PIL import Image
                Image.fromarray(document.current_image).save(output_path)
                self._source_path = output_path
                self._latest_output_path = output_path
                self._restored_state_manifest = manifest
                workshop_id = manifest.get("workshop_id") or "photo"
                if workshop_id in self._adapters:
                    self._open_workshop_window(workshop_id)
                    self._apply_pipeline_step_state_qt(workshop_id, manifest.get("workshop_state") or {})
                    if self._adapters[workshop_id].receive:
                        self._receive_workshop_input_qt(workshop_id, output_path)
                self.status_bar.showMessage(f"Đã mở state bundle: bước {document.cursor + 1}/{len(document.steps)}", 5000)
                return
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
            theme = payload.get("theme")
            if theme in self._themes:
                self._on_theme_change(theme)
            for wid in self._adapters:
                if payload.get(wid):
                    self._apply_pipeline_step_state_qt(wid, payload[wid])
            self.status_bar.showMessage(f"Đã mở state: {path}", 4000)
        except (ImportError, OSError, ValueError, TypeError) as exc:
            QMessageBox.critical(self, "Open State", str(exc))

    def _load_theme_catalog(self) -> dict[str, dict[str, str]]:
        path = PROJECT_ROOT / "config" / "presets" / "themes.json"
        fallback = {
            "Dark Blue (mặc định)": {
                "bg_dark": "#0d1117", "bg_card": "#161b22", "bg_hover": "#21262d",
                "border": "#30363d", "text_primary": "#c9d1d9", "text_secondary": "#8b949e",
                "accent": "#58a6ff", "accent_hover": "#79c0ff", "success": "#238636",
                "warning": "#d29922", "danger": "#da3633", "info": "#1f6feb",
            }
        }
        required = {"bg_dark", "bg_card", "bg_hover", "border", "text_primary", "text_secondary", "accent", "accent_hover", "success", "warning", "danger", "info"}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            valid = {name: fields for name, fields in raw.items() if required.issubset(fields)}
            return valid or fallback
        except (OSError, ValueError, TypeError):
            return fallback

    def _group_themes(self) -> dict[str, list[str]]:
        groups: dict[str, list[str]] = {}
        for name, fields in self._themes.items():
            groups.setdefault(str(fields.get("category", "Khác")), []).append(name)
        for names in groups.values():
            names.sort(key=str.casefold)
        return groups

    def _load_font_scale(self) -> float:
        return self._theme_controller.clamp_font_scale(self._config_store.get("font_scale", 1.0))

    def _load_theme_name(self) -> str:
        return self._theme_controller.normalize_name(self._config_store.get("theme"))

    def _theme_palette(self, theme_name: str) -> dict[str, str]:
        return self._theme_controller.palette(theme_name)

    def _save_theme_name(self) -> None:
        try:
            # Transitional compatibility: legacy tests/callers may replace this path.
            self._config_store.path = self._config_path
            self._config_store.update(theme=self._theme_name, font_scale=self._font_scale)
        except (OSError, TypeError, ValueError) as exc:
            self.log.appendPlainText(f"Không thể lưu theme: {exc}")

    def _apply_theme_to_open_windows(self, stylesheet: str | None = None) -> None:
        stylesheet = stylesheet or self._stylesheet()
        for child in list(self._workshop_windows.values()) + list(self._side_panel_windows.values()):
            apply_theme = getattr(child, "apply_theme", None)
            if callable(apply_theme):
                apply_theme(stylesheet)
            else:
                child.setStyleSheet(stylesheet)

    def _on_font_scale_change(self, scale: float) -> None:
        self._font_scale = max(0.9, min(1.5, float(scale)))
        self._save_theme_name()
        stylesheet = self._stylesheet()
        self.setStyleSheet(stylesheet)
        self._apply_theme_to_open_windows(stylesheet)
        self.status_bar.showMessage(f"Cỡ chữ: {round(self._font_scale * 100)}%", 2500)

    def _on_theme_change(self, theme_name: str) -> None:
        if theme_name not in self._themes or theme_name == self._theme_name:
            return
        if self._layout_thread is not None and self._layout_thread.isRunning():
            QMessageBox.information(self, "Đang xử lý", "Đợi xử lý hiện tại xong rồi đổi giao diện nhé.")
            return
        if self._photo_thread is not None and self._photo_thread.isRunning():
            QMessageBox.information(self, "Đang xử lý", "Đợi xử lý hiện tại xong rồi đổi giao diện nhé.")
            return
        self._theme_name = theme_name
        self._theme = self._theme_palette(theme_name)
        self._save_theme_name()
        stylesheet = self._stylesheet()
        self.setStyleSheet(stylesheet)
        self._apply_theme_to_open_windows(stylesheet)
        for action_name, action in self._theme_actions.items():
            action.setChecked(action_name == theme_name)
        self._apply_theme_to_open_windows(self._stylesheet())
        self.status_bar.showMessage(f"Theme: {theme_name}", 3000)

    def _build_ui(self) -> None:
        self.setStyleSheet(self._stylesheet())
        root = QWidget(self)
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        self.setCentralWidget(root)

        root_layout.addWidget(self._build_title_bar())
        self.status_label = QLabel("Starting Core…")
        self.status_label.setObjectName("statusLabel")

        self.tabs = QTabWidget()
        self.tabs.tabBar().hide()
        self.tabs.addTab(self._build_home_tab(), "Core")

        splitter = QSplitter()
        splitter.setObjectName("mainSplitter")
        splitter.addWidget(self._build_navigation())
        splitter.addWidget(self.tabs)
        self.inspector_panel = self._build_inspector()
        splitter.addWidget(self.inspector_panel)
        splitter.setSizes([210, 720, 280])
        root_layout.addWidget(splitter, 1)
        root_layout.addWidget(self.status_label)

        self.status_bar = self.statusBar()
        self.status_bar.showMessage("Core is starting…")

    def _build_title_bar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("titleBar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(10, 5, 8, 5)
        row.setSpacing(8)
        logo = QLabel()
        logo.setObjectName("logoBadge")
        title_icon = canonical_title_logo().pixmap(28, 28)
        if not title_icon.isNull():
            logo.setPixmap(title_icon)
        else:
            logo.setText("NC")
        logo.setToolTip("NaChance")
        row.addWidget(logo)
        brand = QLabel("NaChance")
        brand.setObjectName("brandLabel")
        row.addWidget(brand)
        row.addStretch(1)
        self.workspace_label = QLabel("CORE / HOME")
        self.workspace_label.setObjectName("workspaceLabel")
        row.addWidget(self.workspace_label)
        self.quick_run = QPushButton("▶ RUN")
        self.quick_run.setObjectName("primaryButton")
        self.quick_run.setEnabled(False)
        self.quick_run.clicked.connect(self._run_active_workshop_qt)
        row.addWidget(self.quick_run)
        info = QPushButton("i")
        info.setObjectName("titleIconButton")
        info.setFixedSize(30, 28)
        info.clicked.connect(self._show_about)
        row.addWidget(info)
        menu_button = QPushButton("☰")
        menu_button.setObjectName("titleIconButton")
        menu_button.setFixedSize(30, 28)
        menu_button.clicked.connect(lambda: self.menuBar().setVisible(not self.menuBar().isVisible()))
        row.addWidget(menu_button)
        # The native QMainWindow frame already owns the close button.
        # Keep this custom strip limited to NaChance actions only.
        return bar

    def _build_navigation(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("navigationPanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 16, 12, 12)
        heading = QLabel("WORKSHOPS — phiên hiện tại")
        heading.setObjectName("sectionLabel")
        layout.addWidget(heading)
        self.nav_workshops = QLabel("Đang nạp Workshop…")
        self.nav_workshops.setWordWrap(True)
        self.nav_workshops.setObjectName("mutedLabel")
        layout.addWidget(self.nav_workshops)
        self.workshop_launcher = QWidget()
        self.workshop_launcher_layout = QVBoxLayout(self.workshop_launcher)
        self.workshop_launcher_layout.setContentsMargins(0, 6, 0, 0)
        self.workshop_launcher_layout.setSpacing(6)
        self._workshop_launcher_buttons: dict[str, QPushButton] = {}
        for index, descriptor in enumerate(self._discovered_workshops, start=1):
            workshop_id = descriptor.workshop_id
            title = descriptor.name or workshop_id
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            label = QLabel(f"{index}. {title}")
            label.setObjectName("launcherLabel")
            row_layout.addWidget(label, 1)
            button = QPushButton("OPEN")
            button.setAccessibleName(title)
            button.setToolTip(descriptor.description or workshop_id)
            button.setObjectName("launcherButton")
            button.clicked.connect(lambda checked=False, wid=workshop_id: self._toggle_workshop_window(wid))
            row_layout.addWidget(button)
            self.workshop_launcher_layout.addWidget(row)
            self._workshop_launcher_buttons[workshop_id] = button
        layout.addWidget(self.workshop_launcher)
        layout.addSpacing(18)
        self.core_mode_label = QLabel("Lite mode ready")
        self.core_mode_label.setObjectName("modeBadge")
        layout.addWidget(self.core_mode_label)
        layout.addStretch(1)
        return panel

    def _build_inspector(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("inspectorPanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 16, 14, 12)
        title = QLabel("INSPECTOR")
        title.setObjectName("sectionLabel")
        layout.addWidget(title)
        self.inspector_title = QLabel("Core status")
        self.inspector_title.setObjectName("panelTitle")
        layout.addWidget(self.inspector_title)
        self.inspector_details = QLabel("Runtime and Workshop state")
        self.inspector_details.setWordWrap(True)
        self.inspector_details.setObjectName("mutedLabel")
        layout.addWidget(self.inspector_details)
        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setObjectName("separator")
        layout.addWidget(separator)
        log_title = QLabel("EVENT LOG")
        log_title.setObjectName("sectionLabel")
        layout.addWidget(log_title)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(1000)
        layout.addWidget(self.log, 1)
        return panel

    def _stylesheet(self) -> str:
        c = self._theme
        base_font = round(13 * self._font_scale)
        small_font = max(10, round(11 * self._font_scale))
        brand_font = round(20 * self._font_scale)
        panel_font = round(16 * self._font_scale)
        quantity_font = round(13 * self._font_scale)
        quantity_height = max(30, round(30 * self._font_scale))
        return f"""
        QMainWindow, QWidget {{ background: {c['bg']}; color: {c['text']}; font-size: {base_font}px; }}
        QMenuBar {{ background: {c['surface']}; color: {c['text']}; padding: 4px 8px; border-bottom: 1px solid {c['border']}; }}
        QMenuBar::item:selected, QMenu::item:selected {{ background: {c['surface2']}; }}
        QMenu {{ background: {c['surface']}; color: {c['text']}; border: 1px solid {c['border']}; }}
        QMenu::item {{ padding: 7px 24px; }}
        #titleBar {{ background: {c['surface']}; border-bottom: 1px solid {c['border']}; }}
        #brandLabel {{ color: {c['accent_hover']}; font-size: {brand_font}px; font-weight: 700; }}
        #workspaceLabel, #sectionLabel {{ color: {c['muted']}; font-size: {small_font}px; font-weight: 700; letter-spacing: 1px; }}
        #navigationPanel, #inspectorPanel {{ background: {c['surface']}; border: 1px solid {c['border']}; }}
        #navButton {{ text-align: left; padding: 10px 12px; border: 1px solid transparent; border-radius: 6px; color: {c['text']}; }}
        #navButton:hover {{ background: {c['surface2']}; }}
        #navButton:checked {{ background: {c['accent']}; color: white; }}
        #primaryButton, QPushButton {{ background: {c['accent']}; color: white; border: none; border-radius: 6px; padding: 8px 14px; }}
        QPushButton:hover {{ background: {c['accent_hover']}; }}
        QPushButton:disabled {{ background: {c['surface2']}; color: {c['muted']}; }}
        QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {{ background: {c['bg']}; color: {c['text']}; border: 1px solid {c['border']}; border-radius: 5px; padding: 6px; }}
        QSpinBox#quantitySpin {{ min-height: {quantity_height}px; padding: 2px 4px; font-size: {quantity_font}px; }}
        QPushButton#quantityMinus, QPushButton#quantityPlus {{ min-width: 30px; max-width: 30px; min-height: {quantity_height}px; max-height: {quantity_height}px; padding: 0px; }}
        QGroupBox {{ border: 1px solid {c['border']}; border-radius: 8px; margin-top: 12px; padding: 12px; }}
        QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 4px; color: {c['accent_hover']}; }}
        #panelTitle {{ font-size: {panel_font}px; font-weight: 600; }}
        #mutedLabel {{ color: {c['muted']}; }}
        #modeBadge {{ color: {c['success']}; padding: 6px; border: 1px solid {c['success']}; border-radius: 5px; }}
        #statusLabel {{ background: {c['surface']}; color: {c['muted']}; padding: 5px 12px; border-top: 1px solid {c['border']}; }}
        #separator {{ color: {c['border']}; }}
        QSplitter::handle {{ background: {c['border']}; }}
        """

    def _select_tab(self, index: int) -> None:
        if index == 0:
            self.tabs.setCurrentIndex(0)
            self._active_workshop_id = None
            self.workspace_label.setText("CORE / HOME")
            return
        order = self._session_workshop_ids()
        offset = index - 1
        if not 0 <= offset < len(order):
            return
        workshop_id = order[offset]
        self._open_workshop_window(workshop_id)
        self.workspace_label.setText(f"WORKSHOP / {workshop_id.upper()}")

    def _run_active_workshop(self) -> None:
        self._run_active_workshop_qt()

    def _run_active_workshop_qt(self) -> None:
        wid = self._active_workshop_id
        if not wid:
            self.status_bar.showMessage("Chưa chọn Workshop.", 3000)
            return
        adapter = self._adapters.get(wid)
        if adapter and adapter.run:
            if not getattr(self, "_pipeline_run", None):
                getattr(self, adapter.run)()
        elif wid in self._self_hosted_processes:
            self._open_workshop_window(wid)
        else:
            self.status_bar.showMessage(f"{wid} chưa hỗ trợ Run.", 3000)

    def _toggle_inspector(self, checked: bool) -> None:
        self.inspector_panel.setVisible(checked)

    def _set_display_mode_qt(self, mode: str) -> None:
        if mode == "full":
            self.showFullScreen()
            return
        if mode == "mini":
            self.showNormal()
            self.resize(480, 120)
            return
        self.showNormal()
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        self.resize(max(640, available.width() // 2), max(480, available.height() - 80))
        self.move(available.left(), available.top())

    def _show_about(self) -> None:
        QMessageBox.about(
            self,
            "About NaChance",
            "NaChance — Qt desktop frontend\\n\\nLogic and Workshop engines are reused from the main application.",
        )

    def _show_text_dialog_qt(self, title: str, text: str, width: int = 720, height: int = 560) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.resize(width, height)
        layout = QVBoxLayout(dialog)
        box = QPlainTextEdit(dialog)
        box.setReadOnly(True)
        box.setPlainText(text)
        layout.addWidget(box)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()

    def _show_environment_report_qt(self) -> None:
        report = getattr(self, "runtime_report", None) or getattr(self, "_runtime_report", None)
        text = report.summary_text() if report is not None and hasattr(report, "summary_text") else "Không có báo cáo môi trường."
        self._show_text_dialog_qt("Environment Report", text)

    def _show_workshop_requirements_qt(self) -> None:
        try:
            from app.workshop_requirements import analyze
            report = analyze(PROJECT_ROOT / "workshops")
            lines = [f"Workshops: {len(report.get('workshops', []))}", ""]
            for req in report.get("workshops", []):
                lines.extend([
                    f"[{req.workshop_name}] ({req.workshop_id})",
                    f"  Resources: {', '.join(f'{key}={value}' for key, value in req.resources.items()) if req.resources else '(không khai báo)'}",
                    f"  Packages: {', '.join(req.packages) if req.packages else '(không khai báo)'}",
                    f"  Models: {', '.join(req.models) if req.models else '(không khai báo)'}",
                    f"  Capabilities: {', '.join(req.capabilities) if req.capabilities else '(không khai báo)'}",
                    "",
                ])
            lines.append("OVERLAP / DÙNG CHUNG")
            for label, key in (("Packages", "shared_packages"), ("Models", "shared_models"), ("Capabilities", "shared_capabilities")):
                lines.append(f"{label}:")
                for name, count, workshops in report.get(key, []):
                    lines.append(f"  {name} ({count}): {', '.join(workshops)}")
            lines.append("Workshop pairs:")
            for overlap in report.get("overlaps", []):
                shared = []
                if overlap.get("shared_packages"): shared.append("packages=" + ", ".join(overlap["shared_packages"]))
                if overlap.get("shared_models"): shared.append("models=" + ", ".join(overlap["shared_models"]))
                if overlap.get("shared_capabilities"): shared.append("capabilities=" + ", ".join(overlap["shared_capabilities"]))
                lines.append(f"  {overlap['a']} ↔ {overlap['b']} ({overlap['score']}%): " + "; ".join(shared))
            self._show_text_dialog_qt("Workshop Requirements & Overlap", "\\n".join(lines), 900, 760)
        except Exception as exc:
            QMessageBox.critical(self, "Workshop Requirements", str(exc))

    def _show_resource_compatibility_qt(self) -> None:
        try:
            from app.resource_policy import load_policy, save_policy
            policy = load_policy()
        except Exception as exc:
            QMessageBox.critical(self, "Resource Compatibility", str(exc))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Resource Compatibility")
        dialog.resize(620, 360)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Điều chỉnh tolerance tài nguyên theo policy của main."))
        result_label = QLabel("Chưa đánh giá lại.")
        result_label.setWordWrap(True)
        layout.addWidget(result_label)
        form = QFormLayout()
        fields: dict[str, QDoubleSpinBox] = {}
        for key, label in (("ram", "RAM tolerance (%)"), ("vram", "VRAM tolerance (%)"), ("storage", "Storage tolerance (%)"), ("cpu_cores", "CPU cores tolerance (%)")):
            spin = QDoubleSpinBox(dialog)
            spin.setRange(0.0, 100.0)
            spin.setDecimals(2)
            spin.setValue(float(policy.get("resource_tolerance", {}).get(key, 0.98)) * 100.0)
            fields[key] = spin
            form.addRow(label, spin)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        def evaluate_policy_qt() -> None:
            try:
                from setup.runtime_manager import verify_workshop_environment
                report = RuntimeManager(weights_dir=str(PROJECT_ROOT / "weights")).detect()
                problems: list[str] = []
                for manifest_path in sorted((PROJECT_ROOT / "workshops").glob("*/manifest.json")):
                    problems.extend(verify_workshop_environment(str(manifest_path), report))
                hardware = [
                    f"RAM: {getattr(report, 'ram_gb', None) or '?'} GB",
                    f"VRAM: {getattr(report, 'vram_gb', None) or '?'} GB",
                    f"Storage: {getattr(report, 'storage_free_gb', None) or '?'} GB",
                    f"CPU cores: {getattr(report, 'cpu_cores', None) or '?'}",
                ]
                if problems:
                    result_label.setText("⚠ Workshop chưa đủ tài nguyên:\n" + "\n".join(f"• {problem}" for problem in problems) + "\n\n" + " | ".join(hardware))
                else:
                    result_label.setText("✓ Tất cả Workshop hiện tại đạt Resource Compatibility.\n" + " | ".join(hardware))
                self._load_runtime_report()
            except Exception as exc:
                result_label.setText(f"Không thể đánh giá lại: {exc}")
        evaluate_button = QPushButton("Re-evaluate")
        evaluate_button.clicked.connect(evaluate_policy_qt)
        layout.addWidget(evaluate_button)
        def save_policy_qt() -> None:
            tolerance = policy.setdefault("resource_tolerance", {})
            for key, spin in fields.items():
                tolerance[key] = spin.value() / 100.0
            save_policy(policy)
            evaluate_policy_qt()
            dialog.accept()
        buttons.accepted.connect(save_policy_qt)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()

    def _build_home_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.runtime_label = QLabel("Runtime: checking…")
        self.runtime_label.setWordWrap(True)
        layout.addWidget(self.runtime_label)
        self.workshop_label = QLabel("Workshops: checking…")
        self.workshop_label.setWordWrap(True)
        layout.addWidget(self.workshop_label)
        exchange_group = QGroupBox("Workshop Exchange")
        exchange_layout = QHBoxLayout(exchange_group)
        self.exchange_target_combo = QComboBox()
        self._refresh_exchange_targets_qt()
        exchange_button = QPushButton("Gửi output hiện tại")
        exchange_button.clicked.connect(self._send_core_output_to_workshop_qt)
        exchange_layout.addWidget(self.exchange_target_combo, 1)
        exchange_layout.addWidget(exchange_button)
        layout.addWidget(exchange_group)
        quick_group = QGroupBox("Quick Pipelines")
        quick_layout = QVBoxLayout(quick_group)
        self.quick_pipeline_list = QListWidget()
        self.quick_pipeline_list.itemDoubleClicked.connect(self._open_saved_pipeline_qt)
        quick_layout.addWidget(self.quick_pipeline_list)
        pipeline_actions = QHBoxLayout()
        load_pipeline = QPushButton("Nạp snapshot")
        load_pipeline.clicked.connect(self._load_selected_pipeline_qt)
        run_pipeline = QPushButton("Chạy Pipeline")
        run_pipeline.clicked.connect(self._run_selected_pipeline_qt)
        refresh_pipelines = QPushButton("Làm mới")
        refresh_pipelines.clicked.connect(self._refresh_quick_pipelines_qt)
        pipeline_actions.addWidget(load_pipeline)
        pipeline_actions.addWidget(run_pipeline)
        pipeline_actions.addWidget(refresh_pipelines)
        quick_layout.addLayout(pipeline_actions)
        layout.addWidget(quick_group)
        self._refresh_quick_pipelines_qt()
        layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(page)
        return scroll

    def _start_core_weight_sync(self) -> None:
        if self._weight_thread is not None and self._weight_thread.isRunning():
            return
        self.status_bar.showMessage("Core đang kiểm tra kho weight…")
        self._weight_thread = QThread(self)
        self._weight_worker = _WeightSyncWorker(PROJECT_ROOT)
        self._weight_worker.moveToThread(self._weight_thread)
        self._weight_thread.started.connect(self._weight_worker.run)
        self._weight_worker.finished.connect(self._on_core_weight_sync_finished)
        self._weight_worker.failed.connect(self._on_core_weight_sync_failed)
        self._weight_worker.finished.connect(self._weight_thread.quit)
        self._weight_worker.failed.connect(self._weight_thread.quit)
        self._weight_thread.finished.connect(self._weight_worker.deleteLater)
        self._weight_thread.finished.connect(self._weight_thread.deleteLater)
        self._weight_thread.finished.connect(self._clear_weight_thread)

        self._weight_thread.start()

    def _clear_weight_thread(self):
        self._weight_thread = None
        self._weight_worker = None

    def _on_core_weight_sync_finished(self, result: object) -> None:
        payload = result if isinstance(result, dict) else {}
        failed = payload.get("failed", [])
        inventory = payload.get("inventory", 0)
        self._core_resource_paths = {str(key): str(value) for key, value in (payload.get("resolved") or {}).items() if value}
        for window in self._workshop_windows.values():
            window.core_resource_paths = dict(self._core_resource_paths)
        if failed:
            text = f"Core weight sync: {len(failed)} resource chưa sẵn sàng"
            self.status_label.setText(text)
            self.status_bar.showMessage(text)
            self.log.appendPlainText(f"Core weight sync failed: {failed}")
        else:
            text = f"Core weight store ready: {inventory} resource(s) verified"
            self.status_label.setText(text)
            self.status_bar.showMessage(text)
            self.log.appendPlainText(text)

    def _on_core_weight_sync_failed(self, message: str) -> None:
        text = f"Core weight sync blocked: {message}"
        self.status_label.setText(text)
        self.status_bar.showMessage(text)
        self.log.appendPlainText(text)

    def _start_workshop_watcher_qt(self) -> None:
        try:
            from app.workshop_watcher import WorkshopWatcher
            previous = self._managed_workshop_watcher
            if previous is not None:
                previous.stop()
            self._managed_workshop_watcher = WorkshopWatcher(
                PROJECT_ROOT / "workshops",
                callback=lambda current=None, previous=None: (setattr(self, "_workshop_change_payload", (current, previous)), setattr(self, "_workshop_change_pending", True)),
                interval=1.0,
            )
            self._managed_workshop_watcher.start()
            self._watcher_ui_timer = QTimer(self)
            self._watcher_ui_timer.setInterval(500)
            self._watcher_ui_timer.timeout.connect(self._flush_workshop_watcher_status)
            self._watcher_ui_timer.start()
        except Exception as exc:
            self.log.appendPlainText(f"Workshop watcher unavailable: {exc}")

    def _flush_workshop_watcher_status(self) -> None:
        if not self._workshop_change_pending:
            return
        self._workshop_change_pending = False
        current, previous = self._workshop_change_payload or ([], [])
        current_map = {row[0]: row[1] for row in (current or [])}
        previous_map = {row[0]: row[1] for row in (previous or [])}
        added = sorted(set(current_map) - set(previous_map))
        removed = sorted(set(previous_map) - set(current_map))
        changed = sorted(name for name in set(current_map) & set(previous_map) if current_map[name] != previous_map[name])
        parts = []
        if added:
            parts.append("thêm: " + ", ".join(added))
        if removed:
            parts.append("xóa: " + ", ".join(removed))
        if changed:
            parts.append("thay đổi: " + ", ".join(changed))
        detail = " | ".join(parts) or "approval/resource snapshot thay đổi"
        self.status_label.setText("Managed Workshop thay đổi — cần reload phiên.")
        self.status_bar.showMessage(detail, 8000)
        self.log.appendPlainText("Managed Workshop changed: " + detail)
        if self._workshop_windows:
            self.log.appendPlainText("Các cửa sổ đang mở được giữ nguyên; reload thủ công để áp dụng discovery mới.")

    def closeEvent(self, event) -> None:
        # A running QThread must outlive its worker, even on slow model downloads.
        running = [thread for thread in self.findChildren(QThread) if thread.isRunning()]
        if running:
            event.ignore()
            self._pipeline_run = None
            for thread in running:
                thread.requestInterruption()
                thread.quit()
            self.status_bar.showMessage("Đang chờ tác vụ nền dừng…")
            QTimer.singleShot(200, self.close)
            return
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        watcher = getattr(self, "_managed_workshop_watcher", None)
        if watcher is not None:
            watcher.stop()
        timer = getattr(self, "_watcher_ui_timer", None)
        if timer is not None:
            timer.stop()
        for panel in list(self._side_panel_windows.values()):
            panel.close()
        for window in list(self._workshop_windows.values()):
            window.close()
        self._process_timer.stop()
        for name in list(self._self_hosted_processes):
            self._close_workshop_by_id(name)
        self._self_hosted_processes.clear()
        super().closeEvent(event)

    def _receive_workshop_input_qt(self, workshop_id: str, source_path: str) -> None:
        adapter = self._adapters.get(workshop_id)
        if adapter and adapter.receive:
            getattr(self, adapter.receive)(source_path)
            return
        raise RuntimeError(f"Workshop {workshop_id} chưa khai báo receiver cho image.")

    def _refresh_exchange_targets_qt(self) -> None:
        if not hasattr(self, "exchange_target_combo"):
            return
        self.exchange_target_combo.clear()
        targets = []
        for item in self._discovered_workshops:
            manifest_path = PROJECT_ROOT / "workshops" / item.workshop_id / "manifest.json"
            try:
                data = json.loads(manifest_path.read_text(encoding="utf-8"))
                accepts = (data.get("io") or {}).get("accepts") or []
                if "image" in accepts:
                    targets.append((item.workshop_id, item.menu_label or item.workshop_name))
            except (OSError, ValueError, TypeError):
                continue
        for workshop_id, label in targets:
            self.exchange_target_combo.addItem(label, workshop_id)
        if not targets:
            self.exchange_target_combo.addItem("(Không có Workshop nhận ảnh)", "")

    def _send_core_output_to_workshop_qt(self) -> None:
        output = getattr(self, "_latest_output_path", None)
        target_id = self.exchange_target_combo.currentData() if hasattr(self, "exchange_target_combo") else None
        if not output or not Path(output).is_file():
            QMessageBox.information(self, "Workshop Exchange", "Chưa có kết quả ảnh để gửi.")
            return
        if not target_id:
            QMessageBox.information(self, "Workshop Exchange", "Không có Workshop nào khai báo nhận ảnh.")
            return
        target = self._open_workshop_window(str(target_id))
        process = self._self_hosted_processes.get(str(target_id))
        if process is not None and self._send_process_command(process, "open", path=str(Path(output).resolve())):
            self.status_bar.showMessage(f"Đã gửi ảnh tới {target_id}.", 4000)
            return
        receiver = getattr(target, "receive_input", None)
        if callable(receiver):
            receiver(output)
            self.status_bar.showMessage(f"Core đã chuyển output tới {target_id}.", 4000)
            return
        QMessageBox.warning(self, "Workshop Exchange", f"Workshop '{target_id}' chưa cung cấp cổng nhận dữ liệu cho Core.")

    def _check_workshops_qt(self):
        found = discover_workshops(PROJECT_ROOT / "workshops", load_ui=False)
        current = {item.workshop_id: item for item in self._discovered_workshops}
        if current != {item.workshop_id: item for item in found}:
            self.status_bar.showMessage("Danh sách Workshop đã đổi. Mở lại NaChance để cập nhật.", 8000)
        else:
            self.status_bar.showMessage("Danh sách Workshop hiện tại đã cập nhật.", 4000)

    def _load_runtime_report(self) -> None:
        try:
            workshops = self._discovered_workshops
            rows = [f"{item.workshop_id} {item.version}" for item in workshops]
            workshop_text = ", ".join(rows) or "none"
            self.workshop_label.setText("Discovered Workshops: " + workshop_text)
            self.nav_workshops.setText(workshop_text)
            self.inspector_details.setText(f"{len(workshops)} Workshop(s) discovered\\n{workshop_text}")
            self.log.appendPlainText(f"Discovered {len(workshops)} Workshop(s).")
        except Exception:
            self.workshop_label.setText("Discovered Workshops: unavailable")
            self.log.appendPlainText(traceback.format_exc())

        try:
            from setup.weight_manager import CoreWeightManager
            self._weight_manager = CoreWeightManager(PROJECT_ROOT)
            weight_inventory = self._weight_manager.inventory()
            if weight_inventory:
                self.log.appendPlainText(f"Core weight inventory: {len(weight_inventory)} resource(s) hashed")
            manager = RuntimeManager(weights_dir=str(PROJECT_ROOT / "weights"))
            manager.ensure_weights_dir()
            report = manager.detect()
            self.runtime_label.setText(report.summary_text())
            ready_text = (
                "Core READY — Lite/Compatibility mode; missing Workshop dependencies are isolated."
                if not report.can_run_full_ai
                else "Core READY — Full runtime available."
            )
            self.status_label.setText(ready_text)
            self.status_bar.showMessage(ready_text)
            self.core_mode_label.setText("Lite mode ready" if not report.can_run_full_ai else "Full runtime ready")
            self._core_resource_paths = {
                key: record["path"] for key, record in weight_inventory.items()
                if isinstance(record, dict) and record.get("path") and self._weight_manager.resolve(key) is not None
            }
        except Exception:
            self.status_label.setText("Core startup failed; Workshop discovery remains available")
            self.runtime_label.setText("Runtime report unavailable")
            self.log.appendPlainText(traceback.format_exc())
