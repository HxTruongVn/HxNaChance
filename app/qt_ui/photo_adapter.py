from __future__ import annotations

import os
import traceback
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QThread, Signal, Qt
from PySide6.QtGui import QAction, QImage, QPixmap
from PySide6.QtWidgets import QFileDialog, QCheckBox, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLineEdit, QLabel, QMessageBox, QPushButton, QScrollArea, QSlider, QWidget, QVBoxLayout, QComboBox, QDialog, QDialogButtonBox

from core.business_storage import BusinessOutputStore
from .windows import QtSidePanelWindow, PROJECT_ROOT


class _PhotoWorker(QObject):
    finished = Signal(str, str)
    failed = Signal(str)

    def __init__(self, engine: Any, source: str, output: str, preset: str, options: dict[str, Any], bg_color: tuple[int, int, int]) -> None:
        super().__init__()
        self.engine = engine
        self.source = source
        self.output = output
        self.preset = preset
        self.options = options
        self.bg_color = bg_color

    def run(self) -> None:
        try:
            from PIL import Image
            from workshops.photo.spec import SPEC_PRESETS
            from app.photo_agent import PhotoQAAgent

            spec = SPEC_PRESETS[self.preset]
            if QThread.currentThread().isInterruptionRequested():
                self.failed.emit("Đã hủy tác vụ")
                return
            agent_result = PhotoQAAgent(self.engine, max_retries=3).process(
                self.source, spec, self.bg_color, self.options
            )
            if QThread.currentThread().isInterruptionRequested():
                self.failed.emit("Đã hủy tác vụ")
                return
            result = agent_result.engine_result
            if not result.get("success") or result.get("image") is None:
                errors = "; ".join(result.get("validation_errors", [])) or agent_result.verdict
                raise RuntimeError(errors)
            image = result["image"]
            if getattr(image, "ndim", 0) == 3 and image.shape[2] == 3:
                image = image[:, :, ::-1]
            Image.fromarray(image).save(self.output, quality=95)
            if QThread.currentThread().isInterruptionRequested():
                self.failed.emit("Đã hủy tác vụ")
                return
            self.finished.emit(self.output, agent_result.verdict)
        except Exception:
            self.failed.emit(traceback.format_exc())


class _PhotoPreviewWorker(QObject):
    finished = Signal(int, int, object, str)

    def __init__(self, engine: Any, source: str, spec: Any, options: dict[str, Any], bg_color: tuple[int, int, int], revision: int, request_generation: int) -> None:
        super().__init__()
        self.engine = engine
        self.source = source
        self.spec = spec
        self.options = options
        self.bg_color = bg_color
        self.revision = revision
        self.request_generation = request_generation

    def run(self) -> None:
        try:
            result = self.engine.process(self.source, self.spec, self.bg_color, dict(self.options))
            image = result.get("image") if result.get("success") else None
            error = "" if image is not None else "; ".join(result.get("validation_errors", []))
            self.finished.emit(self.revision, self.request_generation, image, error)
        except Exception as exc:
            self.finished.emit(self.revision, self.request_generation, None, str(exc))


class PhotoAdapter:
    def _photo_menu(self, workshop_menu):
        workshop_menu.addAction("Open Preview", self._shop_action("photo", self._toggle_active_preview_qt))
        workshop_menu.addAction("Run Photo", self._shop_action("photo", self._run_active_workshop_qt))
        workshop_menu.addSeparator()
        for group_name, options in (("Face", (("Face Restore", "photo_face_restore"), ("Skin Smoothing", "photo_skin"), ("Brighten Eyes", "photo_eye"), ("Whiten Teeth", "photo_teeth"))), ("Pose & Alignment", (("Auto-detect Orientation", "photo_auto_rotate"), ("Confirm Before Processing", "photo_confirm_orientation"), ("Shoulder Warp", "photo_shoulder_warp"))), ("Background & Post-processing", (("Remove Background", "photo_remove_bg"), ("Upscale 2x", "photo_upscale"))), ("Validation & Safety", (("Validate Standard", "photo_validate"), ("Preview", "photo_preview_enabled")))):
            group_menu = workshop_menu.addMenu(group_name)
            for label_text, attr in options:
                option_action = QAction(label_text, self)
                option_action.setCheckable(True)
                option_action.triggered.connect(lambda checked=False, name=attr: self._set_photo_option_from_menu(name, checked))
                group_menu.addAction(option_action)
                self._photo_menu_actions[attr] = option_action
        workshop_menu.aboutToShow.connect(self._sync_photo_menu_checks)

    def _receive_photo(self, source_path):
        self._photo_source_paths = [source_path]
        self._photo_source_path = source_path
        if hasattr(self, "photo_input_label"):
            self.photo_input_label.setText(source_path)
        if hasattr(self, "photo_status"):
            self.photo_status.setText(f"Đã nhận output từ Core: {source_path}")

    def _photo_busy_qt(self) -> bool:
        return self._photo_thread is not None and self._photo_thread.isRunning()

    def _snapshot_photo_qt(self):
        if not hasattr(self, "photo_preset"):
            return None
        return {
            "preset": self.photo_preset.currentData(),
            "options": self._photo_options_qt(),
            "background_mode": self.photo_bg_mode.currentText(),
            "background_hex": self.photo_bg_hex.text(),
        }

    def _restore_photo_state_qt(self, state):
        if hasattr(self, "photo_preset") and state.get("preset"):
            index = self.photo_preset.findData(state["preset"])
            if index >= 0:
                self.photo_preset.setCurrentIndex(index)
        if hasattr(self, "photo_bg_mode"):
            self.photo_bg_mode.setCurrentText(state.get("background_mode", self.photo_bg_mode.currentText()))
            self.photo_bg_hex.setText(state.get("background_hex", self.photo_bg_hex.text()))
        options = state.get("options") or {}
        checks = {
            "face_restore": "photo_face_restore", "skin_smooth": "photo_skin",
            "eye_enhance": "photo_eye", "teeth_whiten": "photo_teeth",
            "upscale": "photo_upscale", "remove_bg": "photo_remove_bg",
            "validate": "photo_validate", "preview": "photo_preview_enabled",
            "auto_rotate_detect": "photo_auto_rotate", "confirm_orientation": "photo_confirm_orientation",
            "shoulder_warp": "photo_shoulder_warp",
        }
        for key, name in checks.items():
            if key in options and hasattr(self, name):
                getattr(self, name).setChecked(bool(options[key]))
        for key, name in (("face_restore_fidelity", "photo_fidelity"), ("skin_strength", "photo_skin_strength")):
            if key in options and hasattr(self, name):
                getattr(self, name).setValue(round(float(options[key]) * 100))

    def _run_photo_for_pipeline_qt(self) -> None:
        run = self._pipeline_run
        if not self._photo_source_path or run is None:
            self._pipeline_step_failed_qt("Photo không có input hợp lệ")
            return
        output = self._pipeline_output_path_qt("photo", run["index"] - 1)
        try:
            if self._photo_engine is None:
                from workshops.photo import NaChanceEngine
                self._photo_engine = NaChanceEngine(weights_dir=str(PROJECT_ROOT / "weights"))
            self.photo_run_button.setEnabled(False)
            self.photo_cancel_button.setEnabled(True)
            self._photo_thread = QThread(self)
            self._photo_worker = _PhotoWorker(self._photo_engine, self._photo_source_path, output, self.photo_preset.currentData(), self._photo_options_qt(), self._photo_bg_color_qt())
            self._photo_worker.moveToThread(self._photo_thread)
            self._photo_thread.started.connect(self._photo_worker.run)
            self._photo_worker.finished.connect(self._pipeline_worker_finished_qt)
            self._photo_worker.failed.connect(self._pipeline_worker_failed_qt)
            self._photo_worker.finished.connect(self._photo_thread.quit)
            self._photo_worker.failed.connect(self._photo_thread.quit)
            self._photo_thread.finished.connect(lambda: (self.photo_run_button.setEnabled(True), self.photo_cancel_button.setEnabled(False)))
            self._photo_thread.start()
        except Exception as exc:
            self._pipeline_step_failed_qt(str(exc))

    def _build_photo_tab(self) -> QWidget:
        from workshops.photo.preview_controller import PhotoRevisionRegistry
        if self._photo_revision_registry is None:
            self._photo_revision_registry = PhotoRevisionRegistry()
        page = QWidget()
        layout = QVBoxLayout(page)
        self.photo_input_label = QLabel("No input selected")
        choose = QPushButton("Choose portrait…")
        choose.clicked.connect(self._choose_photo_source)
        layout.addWidget(self.photo_input_label)
        layout.addWidget(choose)
        self.photo_preset = QComboBox()
        from workshops.photo.spec import SPEC_PRESETS
        for key in SPEC_PRESETS:
            self.photo_preset.addItem(key, key)
        self.photo_preset.currentIndexChanged.connect(self._photo_controls_changed)
        layout.addWidget(QLabel("Preset"))
        layout.addWidget(self.photo_preset)

        face_group = QGroupBox("Face")
        face_grid = QGridLayout(face_group)
        face_grid.setHorizontalSpacing(14)
        face_grid.setVerticalSpacing(5)
        self.photo_face_restore = QCheckBox("Face Restore")
        self.photo_face_restore.setChecked(True)
        self.photo_face_restore.toggled.connect(self._photo_controls_changed)
        self.photo_fidelity = QSlider(Qt.Orientation.Horizontal)
        self.photo_fidelity.valueChanged.connect(self._photo_controls_changed)
        self.photo_fidelity.setRange(0, 100)
        self.photo_fidelity.setValue(70)
        self.photo_skin = QCheckBox("Skin Smoothing")
        self.photo_skin.setChecked(True)
        self.photo_skin.toggled.connect(self._photo_controls_changed)
        self.photo_skin_strength = QSlider(Qt.Orientation.Horizontal)
        self.photo_skin_strength.valueChanged.connect(self._photo_controls_changed)
        self.photo_skin_strength.setRange(0, 100)
        self.photo_skin_strength.setValue(50)
        self.photo_eye = QCheckBox("Brighten Eyes")
        self.photo_eye.setChecked(True)
        self.photo_eye.toggled.connect(self._photo_controls_changed)
        self.photo_teeth = QCheckBox("Whiten Teeth")
        self.photo_teeth.setChecked(True)
        self.photo_teeth.toggled.connect(self._photo_controls_changed)
        face_grid.addWidget(self.photo_face_restore, 0, 0)
        face_grid.addWidget(QLabel("Restore fidelity"), 1, 0)
        face_grid.addWidget(self.photo_fidelity, 2, 0)
        face_grid.addWidget(self.photo_skin, 0, 1)
        face_grid.addWidget(QLabel("Skin strength"), 1, 1)
        face_grid.addWidget(self.photo_skin_strength, 2, 1)
        face_grid.addWidget(self.photo_eye, 3, 0)
        face_grid.addWidget(self.photo_teeth, 3, 1)
        face_grid.setColumnStretch(0, 1)
        face_grid.setColumnStretch(1, 1)
        layout.addWidget(face_group)

        pose_group = QGroupBox("Pose & Alignment")
        pose_layout = QVBoxLayout(pose_group)
        self.photo_auto_rotate = QCheckBox("Auto-detect orientation")
        self.photo_auto_rotate.setChecked(True)
        self.photo_auto_rotate.toggled.connect(self._photo_controls_changed)
        self.photo_confirm_orientation = QCheckBox("Confirm before processing")
        self.photo_confirm_orientation.toggled.connect(self._photo_controls_changed)
        self.photo_shoulder_warp = QCheckBox("Shoulder warp")
        self.photo_shoulder_warp.toggled.connect(self._photo_controls_changed)
        pose_layout.addWidget(self.photo_auto_rotate)
        pose_layout.addWidget(self.photo_confirm_orientation)
        pose_layout.addWidget(self.photo_shoulder_warp)
        layout.addWidget(pose_group)

        post_group = QGroupBox("Background & Post-processing")
        post_grid = QGridLayout(post_group)
        post_grid.setHorizontalSpacing(14)
        post_grid.setVerticalSpacing(5)
        self.photo_remove_bg = QCheckBox("ReBG — Remove background")
        self.photo_remove_bg.toggled.connect(self._toggle_photo_bg_qt)
        self.photo_remove_bg.toggled.connect(self._photo_controls_changed)
        self.photo_upscale = QCheckBox("Upscale 2x")
        self.photo_upscale.toggled.connect(self._photo_controls_changed)
        self.photo_validate = QCheckBox("Validate standard")
        self.photo_validate.setChecked(True)
        self.photo_validate.toggled.connect(self._photo_controls_changed)
        self.photo_preview_enabled = QCheckBox("Preview")
        self.photo_preview_enabled.toggled.connect(self._photo_controls_changed)
        post_grid.addWidget(self.photo_remove_bg, 0, 0)
        post_grid.addWidget(self.photo_upscale, 0, 1)
        post_grid.addWidget(self.photo_validate, 1, 0)
        post_grid.addWidget(self.photo_preview_enabled, 1, 1)
        post_grid.setColumnStretch(0, 1)
        post_grid.setColumnStretch(1, 1)
        layout.addWidget(post_group)

        self.photo_bg_container = QWidget()
        bg_layout = QGridLayout(self.photo_bg_container)
        bg_layout.setHorizontalSpacing(14)
        self.photo_bg_mode = QComboBox()
        self.photo_bg_mode.addItems(["Xanh", "Trắng", "Đỏ", "Tùy chỉnh"])
        self.photo_bg_mode.currentTextChanged.connect(self._toggle_photo_custom_bg_qt)
        self.photo_bg_mode.currentTextChanged.connect(self._photo_controls_changed)
        self.photo_bg_hex = QLineEdit("2772D0")
        self.photo_bg_hex.editingFinished.connect(self._photo_controls_changed)
        bg_layout.addWidget(QLabel("Background"), 0, 0)
        bg_layout.addWidget(self.photo_bg_mode, 0, 1)
        bg_layout.addWidget(QLabel("Custom HEX"), 0, 2)
        bg_layout.addWidget(self.photo_bg_hex, 0, 3)
        bg_layout.setColumnStretch(1, 1)
        bg_layout.setColumnStretch(3, 1)
        self.photo_bg_container.setVisible(False)
        layout.addWidget(self.photo_bg_container)

        photo_actions = QHBoxLayout()
        self.photo_preview_button = QPushButton("Preview (F2)")
        self.photo_preview_button.clicked.connect(self._photo_preview_toggle_qt)
        self.photo_run_button = QPushButton("Run (Ctrl+R)")
        self.photo_run_button.clicked.connect(self._run_photo)
        self.photo_cancel_button = QPushButton("Cancel (Esc)")
        self.photo_cancel_button.setEnabled(False)
        self.photo_cancel_button.clicked.connect(self._cancel_photo_qt)
        photo_actions.addWidget(self.photo_preview_button)
        photo_actions.addWidget(self.photo_run_button)
        photo_actions.addWidget(self.photo_cancel_button)
        layout.insertLayout(1, photo_actions)
        self.photo_status = QLabel(
            "Photo dùng đúng NaChanceEngine của main. Runtime AI được tải/kiểm tra khi người dùng chạy, không tự tải khi mở Qt."
        )
        self.photo_status.setWordWrap(True)
        layout.addWidget(self.photo_status)
        layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(page)
        return scroll

    def _choose_photo_source(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Choose portrait(s)", "", "Images (*.png *.jpg *.jpeg *.bmp)")
        if paths:
            self._photo_source_paths = list(paths)
            self._photo_source_path = paths[0]
            self.photo_input_label.setText(paths[0] if len(paths) == 1 else f"{len(paths)} ảnh đã chọn — ảnh đầu: {Path(paths[0]).name}")
            if self._side_panel_windows.get("photo") is not None:
                self._request_photo_preview_qt()

    def _sync_photo_menu_checks(self) -> None:
        for name, action in self._photo_menu_actions.items():
            control = getattr(self, name, None)
            if control is not None:
                action.setChecked(control.isChecked())

    def _set_photo_option_from_menu(self, name: str, checked: bool) -> None:
        control = getattr(self, name, None)
        if control is not None:
            control.setChecked(checked)

    def _toggle_photo_bg_qt(self, enabled: bool) -> None:
        self.photo_bg_container.setVisible(bool(enabled))
        if enabled:
            self._toggle_photo_custom_bg_qt(self.photo_bg_mode.currentText())

    def _toggle_photo_custom_bg_qt(self, mode: str) -> None:
        self.photo_bg_hex.setVisible(mode == "Tùy chỉnh" and self.photo_remove_bg.isChecked())

    def _photo_options_qt(self) -> dict[str, Any]:
        return {
            "face_restore": self.photo_face_restore.isChecked(),
            "face_restore_fidelity": self.photo_fidelity.value() / 100.0,
            "upscale": self.photo_upscale.isChecked(),
            "skin_smooth": self.photo_skin.isChecked(),
            "skin_strength": self.photo_skin_strength.value() / 100.0,
            "eye_enhance": self.photo_eye.isChecked(),
            "eye_strength": 0.3,
            "teeth_whiten": self.photo_teeth.isChecked(),
            "teeth_strength": 0.3,
            "remove_bg": self.photo_remove_bg.isChecked(),
            "validate": self.photo_validate.isChecked(),
            "preview": self.photo_preview_enabled.isChecked(),
            "auto_rotate_detect": self.photo_auto_rotate.isChecked(),
            "confirm_orientation": self.photo_confirm_orientation.isChecked(),
            "shoulder_warp": self.photo_shoulder_warp.isChecked(),
        }

    def _photo_bg_color_qt(self) -> tuple[int, int, int]:
        colors = {"Trắng": (255, 255, 255), "Xanh": (39, 114, 208), "Đỏ": (200, 50, 50)}
        if self.photo_bg_mode.currentText() in colors:
            return colors[self.photo_bg_mode.currentText()]
        value = self.photo_bg_hex.text().strip().lstrip("#")
        try:
            return tuple(int(value[index:index + 2], 16) for index in (0, 2, 4))
        except (TypeError, ValueError):
            return colors["Xanh"]

    def _on_photo_panel_destroyed(self) -> None:
        self._side_panel_windows.pop("photo", None)
        owner = self._workshop_windows.get("photo")
        if owner is not None:
            owner.set_preview_panel(None)
        if hasattr(self, "photo_preview_button"):
            self.photo_preview_button.setText("Open Preview")

    def _photo_controls_changed(self, *_args: Any) -> None:
        panel = self._side_panel_windows.get("photo")
        if panel is None or not panel.isVisible() or not self._photo_source_path:
            return
        self._request_photo_preview_qt()

    def _request_photo_preview_qt(self) -> None:
        source = self._photo_source_path
        if not source or not Path(source).is_file():
            return
        try:
            from workshops.photo.spec import SPEC_PRESETS
            preset = self.photo_preset.currentData() or self.photo_preset.currentText()
            spec = SPEC_PRESETS[preset]
            engine = self._photo_engine
            if engine is None:
                from workshops.photo import NaChanceEngine
                engine = NaChanceEngine(weights_dir=str(PROJECT_ROOT / "weights"))
                self._photo_engine = engine
        except Exception as exc:
            self.photo_status.setText(f"Preview chưa sẵn sàng: {exc}")
            return
        options = self._photo_options_qt()
        bg_color = self._photo_bg_color_qt()
        state = {
            "source": str(Path(source).resolve()),
            "preset": preset,
            "options": options,
            "background": bg_color,
        }
        revision, fingerprint, _is_new_state = self._photo_revision_registry.resolve(state)
        if fingerprint == self._photo_current_state_fingerprint:
            self.photo_status.setText(f"Preview đã ở trạng thái revision {revision}")
            return
        self._photo_current_state_fingerprint = fingerprint
        self._photo_request_generation += 1
        request_generation = self._photo_request_generation
        thread = QThread(self)
        worker = _PhotoPreviewWorker(
            engine, source, spec, options, bg_color, revision, request_generation
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._photo_preview_finished_qt)
        worker.finished.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        self._photo_preview_thread = thread
        self._photo_preview_worker = worker
        panel = self._side_panel_windows.get("photo")
        message = f"Đang cập nhật theo tùy chọn mới… revision {revision}"
        self.photo_status.setText(message)
        if panel is not None and panel.isVisible():
            panel.set_status(message)
        thread.start()

    def _photo_preview_finished_qt(self, revision: int, request_generation: int, image: Any, error: str) -> None:
        if request_generation != getattr(self, "_photo_request_generation", 0):
            return
        if image is None:
            message = f"Preview lỗi: {error or 'không tạo được ảnh'}"
            self.photo_status.setText(message)
            panel = self._side_panel_windows.get("photo")
            if panel is not None and panel.isVisible():
                panel.set_status(message)
            return
        panel = self._side_panel_windows.get("photo")
        preset = self.photo_preset.currentData() or self.photo_preset.currentText()
        option_count = sum(1 for value in self._photo_options_qt().values() if value is True)
        if panel is not None and panel.isVisible():
            panel.set_pil_image(image)
            panel.setWindowTitle(f"NaChance — Photo Preview — {preset}")
            height, width = image.shape[:2] if hasattr(image, "shape") else (0, 0)
            panel.set_status(
                f"Đã cập nhật revision {revision} · {width} × {height} px · {option_count} tùy chọn bật"
            )
        self.photo_status.setText(f"Preview đã cập nhật — revision {revision} · preset {preset}")

    def _photo_preview_toggle_qt(self) -> None:
        panel = self._side_panel_windows.get("photo")
        if panel is not None and panel.isVisible():
            panel.close()
            self._side_panel_windows.pop("photo", None)
            self.photo_preview_button.setText("Open Preview")
            return
        if not self._photo_source_path:
            QMessageBox.warning(self, "Photo Preview", "Choose a portrait first.")
            return
        owner = self._workshop_windows.get("photo")
        if owner is None:
            return
        panel = QtSidePanelWindow("Photo Preview", owner)
        owner.set_preview_panel(panel)
        panel.apply_theme(self._stylesheet())
        panel.set_image(self._photo_source_path)
        self._side_panel_windows["photo"] = panel
        panel.destroyed.connect(self._on_photo_panel_destroyed)
        panel.show()
        panel.raise_()

        panel.activateWindow()
        self.photo_preview_button.setText("Close Preview")
        self._request_photo_preview_qt()

    def _start_photo_orientation_queue_qt(self, paths: list[str]) -> None:
        from PIL import Image
        from PIL.ImageQt import ImageQt
        if not paths:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Confirm Orientations")
        dialog.resize(560, 680)
        root = QVBoxLayout(dialog)
        title = QLabel()
        preview = QLabel()
        preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(title)
        root.addWidget(preview, 1)
        controls = QHBoxLayout()
        rotate_left = QPushButton("↶ 90°")
        rotate_right = QPushButton("↷ 90°")
        skip = QPushButton("Bỏ qua")
        cancel = QPushButton("Hủy")
        continue_button = QPushButton("Tiếp tục")
        for button in (rotate_left, rotate_right, skip, cancel, continue_button):
            controls.addWidget(button)
        root.addLayout(controls)
        state = {"index": 0, "angle": 0, "output": []}
        self._photo_orientation_queue = state

        def render() -> None:
            try:
                image = Image.open(paths[state["index"]]).convert("RGB")
                rotated = image.rotate(-state["angle"], expand=True)
                preview.setPixmap(QPixmap.fromImage(QImage(ImageQt(rotated))).scaled(500, 520, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
                title.setText(f"Ảnh {state['index'] + 1}/{len(paths)}: {Path(paths[state['index']]).name}")
            except (OSError, ValueError) as exc:
                title.setText(str(exc))

        def finish_current(save_current: bool) -> None:
            if save_current:
                image = Image.open(paths[state["index"]]).convert("RGB").rotate(-state["angle"], expand=True)
                output = str(Path(os.getenv("TEMP", "/tmp")) / f"nachance_oriented_{os.getpid()}_{state['index']}_{abs(hash(paths[state['index']]))}.jpg")
                image.save(output, quality=95)
                state["output"].append(output)
            state["index"] += 1
            state["angle"] = 0
            if state["index"] >= len(paths):
                self._photo_orientation_queue = None
                dialog.close()
                if state["output"]:
                    self._photo_source_paths = state["output"]
                    self._photo_source_path = state["output"][0]
                    self.photo_input_label.setText(state["output"][0] if len(state["output"]) == 1 else f"{len(state['output'])} ảnh đã định hướng")
                    self._run_photo()
                return
            render()

        rotate_left.clicked.connect(lambda: (state.__setitem__("angle", (state["angle"] - 90) % 360), render()))
        rotate_right.clicked.connect(lambda: (state.__setitem__("angle", (state["angle"] + 90) % 360), render()))
        skip.clicked.connect(lambda: finish_current(False))
        continue_button.clicked.connect(lambda: finish_current(True))
        cancel.clicked.connect(dialog.close)
        dialog.finished.connect(lambda _: setattr(self, "_photo_orientation_queue", None))
        render()
        dialog.show()

    def _confirm_photo_orientation_qt(self, source_path: str) -> str | None:
        from PIL import Image
        from PIL.ImageQt import ImageQt
        try:
            image = Image.open(source_path).convert("RGB")
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Orientation", str(exc))
            return None
        dialog = QDialog(self)
        dialog.setWindowTitle("Confirm Orientation")
        dialog.resize(520, 620)
        root = QVBoxLayout(dialog)
        preview = QLabel()
        preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(preview, 1)
        rotation = {"value": 0}
        def render() -> None:
            rotated = image.rotate(-rotation["value"], expand=True)
            preview.setPixmap(QPixmap.fromImage(QImage(ImageQt(rotated))).scaled(460, 460, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        render()
        rotate_row = QHBoxLayout()
        for degrees in (0, 90, 180, 270):
            button = QPushButton(f"{degrees}°")
            button.clicked.connect(lambda checked=False, value=degrees: (rotation.__setitem__("value", value), render()))
            rotate_row.addWidget(button)
        root.addLayout(rotate_row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        root.addWidget(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        rotated = image.rotate(-rotation["value"], expand=True)
        temp_path = str(Path(os.getenv("TEMP", "/tmp")) / f"nachance_oriented_{os.getpid()}_{abs(hash(source_path))}.jpg")
        rotated.save(temp_path, quality=95)
        return temp_path

    def _photo_business_output_path_qt(self, source_path: str) -> str:
        return str(BusinessOutputStore(self.save_dir).path_for(source_path))

    def _run_photo(self) -> None:
        if getattr(self, "_pipeline_run", None) or self._photo_busy_qt():
            return
        if not self._photo_source_path:
            QMessageBox.warning(self, "Photo", "Choose a portrait first.")
            return
        source_path = self._photo_source_path
        output_name_source = source_path
        selected_paths = list(self._photo_source_paths or [source_path])
        if self.photo_confirm_orientation.isChecked() and len(selected_paths) > 1:
            self._start_photo_orientation_queue_qt(selected_paths)
            return
        if self.photo_confirm_orientation.isChecked():
            source_path = self._confirm_photo_orientation_qt(source_path)
            if not source_path:
                return
        output = self._photo_business_output_path_qt(output_name_source)
        try:
            if self._photo_engine is None:
                from workshops.photo import NaChanceEngine
                self._photo_engine = NaChanceEngine(weights_dir=str(PROJECT_ROOT / "weights"))
            self.photo_run_button.setEnabled(False)
            self.photo_cancel_button.setEnabled(True)
            self.photo_status.setText("Photo is processing with the main engine…")
            self._photo_thread = QThread(self)
            self._photo_worker = _PhotoWorker(
                self._photo_engine,
                source_path,
                output,
                self.photo_preset.currentData(),
                self._photo_options_qt(),
                self._photo_bg_color_qt(),
            )
            self._photo_worker.moveToThread(self._photo_thread)
            self._photo_thread.started.connect(self._photo_worker.run)
            self._photo_worker.finished.connect(self._photo_finished)
            self._photo_worker.failed.connect(self._photo_failed)
            self._photo_worker.finished.connect(self._photo_thread.quit)
            self._photo_worker.failed.connect(self._photo_thread.quit)
            self._photo_thread.finished.connect(lambda: (self.photo_run_button.setEnabled(True), self.photo_cancel_button.setEnabled(False)))
            self._photo_thread.start()
        except Exception as exc:
            self.photo_run_button.setEnabled(True)
            self.photo_status.setText(f"Photo is not ready: {exc}")
            self.log.appendPlainText(traceback.format_exc())

    def _cancel_photo_qt(self) -> None:
        thread = getattr(self, "_photo_thread", None)
        if thread is not None and thread.isRunning():
            thread.requestInterruption()
            self.photo_cancel_button.setEnabled(False)
            self.photo_run_button.setEnabled(True)
            self.photo_status.setText("Photo cancellation requested.")

    def _photo_finished(self, output: str, verdict: str) -> None:
        self._latest_output_path = output
        self.photo_status.setText(f"Photo completed: {verdict} — {output}")
        self.log.appendPlainText(f"Photo output: {output}")
        panel = self._side_panel_windows.get("photo")
        if panel is not None and panel.isVisible():
            panel.setWindowTitle("NaChance — Photo Result")
            panel.set_image(output)

    def _photo_failed(self, trace: str) -> None:
        self.photo_status.setText("Photo is not ready; see log for details.")
        self.log.appendPlainText(trace)
