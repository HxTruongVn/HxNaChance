from __future__ import annotations

import traceback
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QThread, Signal, Qt
from PySide6.QtGui import QImage, QPixmap, QPainter
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import QFileDialog, QCheckBox, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLineEdit, QLabel, QMessageBox, QPushButton, QSpinBox, QScrollArea, QWidget, QVBoxLayout, QComboBox, QDialog

from ui.qt_components import QtWidgetFactory
from .windows import QtSidePanelWindow, number_from_text


class _LayoutWorker(QObject):
    finished = Signal(str, str)
    failed = Signal(str)

    def __init__(self, sources: list[str], output: str, config: dict[str, Any], append: bool = False, existing: str | None = None) -> None:
        super().__init__()
        self.sources = sources
        self.output = output
        self.config = config
        self.append = append
        self.existing = existing

    def run(self) -> None:
        try:
            if QThread.currentThread().isInterruptionRequested():
                self.failed.emit("Đã hủy tác vụ")
                return
            from workshops.layout.print_layout import build_layout_canvas, save_layout
            canvas, payload = build_layout_canvas(
                self.sources if len(self.sources) > 1 else self.sources[0],
                self.config,
                self.append,
                self.existing,
            )
            save_layout(canvas, payload, self.output)
            if QThread.currentThread().isInterruptionRequested():
                self.failed.emit("Đã hủy tác vụ")
                return
            self.finished.emit(self.output, str(canvas.size))
        except Exception:
            self.failed.emit(traceback.format_exc())


class LayoutAdapter:
    def _layout_menu(self, workshop_menu):
        workshop_menu.addAction("Choose Source Image…", self._shop_action("layout", self._choose_layout_source))
        workshop_menu.addAction("Add Source Image…", self._shop_action("layout", self._add_layout_source))
        workshop_menu.addAction("Preview (mở/đóng)", self._shop_action("layout", self._toggle_active_preview_qt))
        workshop_menu.addAction("Run Layout", self._shop_action("layout", self._run_active_workshop_qt))
        workshop_menu.addAction("Save Layout…", self._shop_action("layout", self._save_layout_preview_qt))
        workshop_menu.addAction("Print Layout…", self._shop_action("layout", self._print_layout_preview_qt))

    def _receive_layout(self, source_path):
        self._source_path = source_path
        self.layout_sources = [source_path]
        if hasattr(self, "layout_source_label"):
            self.layout_source_label.setText(source_path)
        self._layout_live_preview_qt()

    def _layout_busy_qt(self) -> bool:
        return self._layout_thread is not None and self._layout_thread.isRunning()

    def _snapshot_layout_qt(self):
        if not hasattr(self, "layout_preset_vars"):
            return None
        state = self._layout_config_qt()
        state["advanced_expanded"] = self.layout_advanced_body.isVisible()
        return state

    def _restore_layout_state_qt(self, payload: dict[str, Any]) -> None:
        if not hasattr(self, "layout_cfg_vars"):
            return
        if hasattr(self, "layout_advanced_body"):
            self._toggle_layout_advanced_qt(bool(payload.get("advanced_expanded", True)))
        for key, value in payload.items():
            field = self.layout_cfg_vars.get(key)
            if field is not None and key not in {"presets", "advanced_expanded"}:
                field.setText(str(value))
        if "cafMode" in payload:
            self.caf_mode.setCurrentIndex(int(payload["cafMode"]))
        if "chkStroke" in payload:
            self.chk_layout_stroke.setChecked(bool(payload["chkStroke"]))
        if "strokeW" in payload:
            self.entry_stroke_w.setText(str(payload["strokeW"]))
        if "strokeColor" in payload:
            self.entry_stroke_color.setText(str(payload["strokeColor"]))
        for key, preset in (payload.get("presets") or {}).items():
            if key == "custom" and "formula" in preset:
                self.entry_custom_formula.setText(preset["formula"])
            controls = self.layout_preset_vars.get(key)
            if controls is None:
                continue
            count = int(preset.get("count", 0))
            controls["count"].setValue(max(0, count))
            controls["chk"].setChecked(count > 0)
        self._layout_controls_changed()

    def _run_layout_for_pipeline_qt(self) -> None:
        sources = [p for p in getattr(self, "layout_sources", []) if Path(p).is_file()]
        run = self._pipeline_run
        if not sources or run is None:
            self._pipeline_step_failed_qt("Layout không có input hợp lệ")
            return
        output = self._pipeline_output_path_qt("layout", run["index"] - 1)
        self.layout_run_button.setEnabled(False)
        self.layout_cancel_button.setEnabled(True)
        self._layout_thread = QThread(self)
        self._layout_worker = _LayoutWorker(sources, output, self._layout_config_qt(), False, None)
        self._layout_worker.moveToThread(self._layout_thread)
        self._layout_thread.started.connect(self._layout_worker.run)
        self._layout_worker.finished.connect(self._pipeline_worker_finished_qt)
        self._layout_worker.failed.connect(self._pipeline_worker_failed_qt)
        self._layout_worker.finished.connect(self._layout_thread.quit)
        self._layout_worker.failed.connect(self._layout_thread.quit)
        self._layout_thread.finished.connect(lambda: (self.layout_run_button.setEnabled(True), self.layout_cancel_button.setEnabled(False)))
        self._layout_thread.start()

    def _build_layout_tab(self) -> QWidget:
        from workshops.layout.print_layout import LAYOUT_PRESETS
        outer = QWidget()
        outer_layout = QVBoxLayout(outer)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(18, 14, 18, 18)

        source_box, source_form = QtWidgetFactory.group_box("📷 ẢNH NGUỒN")
        self.layout_sources: list[str] = []
        self.layout_append_existing: str | None = None
        self.layout_source_label = QLabel("(Chưa chọn - dùng ảnh đã xử lý)")
        self.layout_source_label.setWordWrap(True)
        choose = QPushButton("Chọn ảnh")
        choose.clicked.connect(self._choose_layout_source)
        add = QPushButton("Thêm ảnh")
        add.clicked.connect(self._add_layout_source)
        change = QPushButton("Đổi ảnh")
        change.clicked.connect(self._choose_layout_source)
        source_actions = QWidget()
        source_row = QHBoxLayout(source_actions)
        source_row.setContentsMargins(0, 0, 0, 0)
        source_row.addWidget(self.layout_source_label, 1)
        source_row.addWidget(choose)
        source_row.addWidget(add)
        source_row.addWidget(change)
        source_form.addRow("Nguồn", source_actions)
        layout.addWidget(source_box)

        preset_box = QGroupBox("📐 BỐ CỤC — chọn một hoặc nhiều bố cục")
        preset_grid = QGridLayout(preset_box)
        self.layout_preset_vars: dict[str, dict[str, QWidget]] = {}
        for idx, (key, preset) in enumerate(LAYOUT_PRESETS.items()):
            tile = QFrame()
            tile.setObjectName("presetTile")
            tile_layout = QHBoxLayout(tile)
            tile_layout.setContentsMargins(8, 6, 8, 6)
            check = QtWidgetFactory.check_box(str(preset.get("label", key)))
            check.setProperty("presetKey", key)
            count = QtWidgetFactory.quantity_spin(
                value=1 if idx == 0 else 0,
                tooltip="Số lượng preset đang chọn",
            )
            count.setObjectName("quantitySpin")
            check.clicked.connect(lambda _checked=False, s=count, preset_key=key: self._select_layout_preset_qt(preset_key, s))
            check.toggled.connect(lambda checked, s=count: s.setValue(max(1, s.value()) if checked else 0))
            check.toggled.connect(self._layout_controls_changed)
            count.valueChanged.connect(lambda _=0: self._layout_controls_changed())
            quantity = QWidget()
            quantity_layout = QHBoxLayout(quantity)
            quantity_layout.setContentsMargins(0, 0, 0, 0)
            quantity_layout.setSpacing(3)
            minus = QPushButton("−")
            plus = QPushButton("+")
            minus.setObjectName("quantityMinus")
            plus.setObjectName("quantityPlus")
            for button in (minus, plus):
                button.setFixedSize(30, 30)
                button.setToolTip("Giảm/tăng số lượng preset")
            minus.clicked.connect(lambda _=False, s=count, c=check: self._adjust_layout_count(s, c, -1))
            plus.clicked.connect(lambda _=False, s=count, c=check: self._adjust_layout_count(s, c, 1))
            quantity_layout.addWidget(minus)
            quantity_layout.addWidget(count)
            quantity_layout.addWidget(plus)
            tile_layout.addWidget(check, 1)
            tile_layout.addWidget(quantity)
            row, col = divmod(idx, 2)
            preset_grid.addWidget(tile, row, col)
            self.layout_preset_vars[key] = {"chk": check, "count": count}
        custom_formula = QLineEdit()
        custom_formula.setPlaceholderText("Công thức bố cục nâng cao, nếu dùng custom")
        self.entry_custom_formula = custom_formula
        preset_grid.addWidget(QLabel("Công thức custom"), len(LAYOUT_PRESETS) // 2 + 1, 0)
        preset_grid.addWidget(custom_formula, len(LAYOUT_PRESETS) // 2 + 1, 1)
        custom_formula.editingFinished.connect(self._layout_controls_changed)
        layout.addWidget(preset_box)

        advanced = QGroupBox("🔧 CẤU HÌNH KỸ THUẬT NÂNG CAO")
        advanced_layout = QVBoxLayout(advanced)
        self.layout_advanced_body = QWidget()
        advanced_body_layout = QVBoxLayout(self.layout_advanced_body)
        advanced_body_layout.setContentsMargins(0, 0, 0, 0)
        adjust = QGroupBox("Điều chỉnh")
        adjust.setObjectName("layoutAdjustment")
        adjust_row = QHBoxLayout(adjust)
        adjust_row.setContentsMargins(8, 8, 8, 8)
        adjust_row.setSpacing(10)

        placement_part = QGroupBox("Cách đặt ảnh")
        placement_layout = QVBoxLayout(placement_part)
        placement_layout.setContentsMargins(8, 8, 8, 8)
        self.caf_mode = QComboBox()
        self.caf_mode.addItems(["Fit", "Square", "Hybrid", "Extract"])
        self.caf_mode.currentTextChanged.connect(self._layout_controls_changed)
        placement_layout.addWidget(self.caf_mode)

        stroke_part = QGroupBox("Viền ảnh")
        stroke_part_layout = QHBoxLayout(stroke_part)
        stroke_part_layout.setContentsMargins(8, 8, 8, 8)
        self.chk_layout_stroke = QCheckBox("Bật")
        self.chk_layout_stroke.setChecked(True)
        self.chk_layout_stroke.toggled.connect(self._layout_controls_changed)
        self.entry_stroke_w = QLineEdit("0.85")
        self.entry_stroke_w.editingFinished.connect(self._layout_controls_changed)
        self.entry_stroke_w.setFixedWidth(64)
        stroke_part_layout.addWidget(self.chk_layout_stroke)
        stroke_part_layout.addWidget(QLabel("%"))
        stroke_part_layout.addWidget(self.entry_stroke_w)

        color_part = QGroupBox("Màu viền")
        color_part_layout = QHBoxLayout(color_part)
        color_part_layout.setContentsMargins(8, 8, 8, 8)
        self.entry_stroke_color = QLineEdit("686868")
        self.entry_stroke_color.setFixedWidth(82)
        self.entry_stroke_color.editingFinished.connect(self._layout_controls_changed)
        color_part_layout.addWidget(QLabel("HEX"))
        color_part_layout.addWidget(self.entry_stroke_color)

        adjust_row.addWidget(placement_part, 1)
        adjust_row.addWidget(stroke_part, 1)
        adjust_row.addWidget(color_part, 1)
        advanced_body_layout.addWidget(adjust)

        region = QGroupBox("📏 VÙNG IN")
        region_grid = QGridLayout(region)
        self.layout_cfg_vars: dict[str, QLineEdit] = {}
        fields = [
            ("vungInW", "Rộng vùng in", "12.4"), ("vungInH", "Cao vùng in", "30.5"), ("valF", "Chiều cao Fix", "30.5"),
            ("marginLeft", "Lề trái", "0"), ("marginRight", "Lề phải", "0"), ("marginTop", "Lề trên", "0"),
            ("marginBottom", "Lề dưới", "0"), ("gapY", "Khoảng cách", "0.1974"), ("res", "DPI", "300"),
        ]
        for idx, (key, label, default) in enumerate(fields):
            row, col = divmod(idx, 3)
            cell = QWidget()
            cell_layout = QHBoxLayout(cell)
            cell_layout.setContentsMargins(0, 0, 0, 0)
            cell_layout.addWidget(QLabel(label))
            entry = QLineEdit(default)
            entry.setFixedWidth(78)
            cell_layout.addWidget(entry)
            region_grid.addWidget(cell, row, col)
            self.layout_cfg_vars[key] = entry
            entry.editingFinished.connect(self._layout_controls_changed)
        advanced_body_layout.addWidget(region)
        self.chk_append = QCheckBox("Xếp tiếp vào file có sẵn")
        self.chk_append.toggled.connect(self._layout_controls_changed)
        advanced_body_layout.addWidget(self.chk_append)
        advanced_layout.addWidget(self.layout_advanced_body)
        self.layout_advanced_toggle = QPushButton("Thu gọn cấu hình nâng cao")
        self.layout_advanced_toggle.setCheckable(True)
        self.layout_advanced_toggle.setChecked(True)
        self.layout_advanced_toggle.clicked.connect(self._toggle_layout_advanced_qt)
        advanced_layout.insertWidget(0, self.layout_advanced_toggle)
        layout.addWidget(advanced)

        preview_actions = QHBoxLayout()
        self.layout_preview_button = QPushButton("MỞ XEM TRƯỚC (F2)")
        self.layout_preview_button.clicked.connect(self._layout_preview_toggle_qt)
        self.layout_run_button = QPushButton("LƯU / CHẠY LAYOUT (Ctrl+R)")
        self.layout_run_button.clicked.connect(self._run_layout)
        self.layout_cancel_button = QPushButton("HỦY (Esc)")
        self.layout_cancel_button.setEnabled(False)
        self.layout_cancel_button.clicked.connect(self._cancel_layout_qt)
        preview_actions.addWidget(self.layout_preview_button)
        preview_actions.addWidget(self.layout_run_button)
        preview_actions.addWidget(self.layout_cancel_button)
        layout.addLayout(preview_actions)
        self.layout_preview = QLabel("Preview sẽ hiển thị ở đây")
        self.layout_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.layout_preview.setMinimumHeight(260)
        self.layout_preview.setObjectName("layoutPreview")
        self.layout_preview.setVisible(False)
        layout.addStretch(1)
        scroll.setWidget(body)
        outer_layout.addWidget(scroll)
        return outer

    def _select_layout_preset_qt(self, preset_key: str, spin: QSpinBox) -> None:
        self._selected_layout_preset = preset_key
        spin.setFocus(Qt.FocusReason.OtherFocusReason)
        spin.selectAll()
        self.status_bar.showMessage(f"Preset đang chọn: {preset_key}. Dùng phím mũi tên để tăng/giảm số lượng.", 2500)

    def _adjust_layout_count(self, spin: QSpinBox, check: QCheckBox, delta: int) -> None:
        value = max(0, spin.value() + delta)
        spin.setValue(value)
        check.setChecked(value > 0)
        self._layout_controls_changed()

    def _layout_controls_changed(self, *_args: Any) -> None:
        if not hasattr(self, "layout_preview"):
            return
        self._layout_live_preview_qt()
        panel = self._side_panel_windows.get("layout")
        if panel is None or not panel.isVisible():
            return
        canvas = getattr(self, "_layout_canvas", None)
        if canvas is None:
            panel.preview.clear()
            panel.preview.setText("Chọn ảnh và ít nhất một preset để xem preview")
            panel.set_status("Preview chưa có dữ liệu hợp lệ")
            return
        panel.set_pil_image(canvas)
        panel.set_status(
            f"Đã cập nhật theo tùy chọn mới · {canvas.width} × {canvas.height} px"
        )

    def _choose_layout_source(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Chọn ảnh nguồn", "", "Ảnh (*.png *.jpg *.jpeg *.bmp)")
        if path:
            self.layout_sources = [path]
            self._source_path = path
            self.layout_source_label.setText(Path(path).name)
            self._layout_live_preview_qt()

    def _add_layout_source(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Thêm ảnh để xếp tiếp", "", "Ảnh (*.png *.jpg *.jpeg *.bmp)")
        if path and path not in self.layout_sources:
            self.layout_sources.append(path)
            self._source_path = self.layout_sources[0]
            self.layout_source_label.setText("  +  ".join(Path(p).name for p in self.layout_sources))
            self._layout_live_preview_qt()

    def _layout_config_qt(self) -> dict[str, Any]:
        from workshops.layout.print_layout import LAYOUT_PRESETS
        def number(key: str, default: float = 0.0) -> float:
            try:
                return float(self.layout_cfg_vars[key].text().strip())
            except (KeyError, ValueError):
                return default

        presets: dict[str, dict[str, Any]] = {}
        for key, controls in self.layout_preset_vars.items():
            count = controls["count"].value()
            formula = self.entry_custom_formula.text().strip() if key == "custom" else LAYOUT_PRESETS[key].get("formula", "")
            presets[key] = {"count": count if controls["chk"].isChecked() else 0, "formula": formula}
        caf_map = {"Fit": 0, "Square": 1, "Hybrid": 2, "Extract": 3}
        return {
            "vungInW": number("vungInW", 12.4), "vungInH": number("vungInH", 30.5),
            "valF": number("valF", 30.5), "marginLeft": number("marginLeft"),
            "marginRight": number("marginRight"), "marginTop": number("marginTop"),
            "marginBottom": number("marginBottom"), "gapY": number("gapY", 0.1974),
            "res": int(number("res", 300)), "cafMode": caf_map.get(self.caf_mode.currentText(), 0),
            "chkStroke": self.chk_layout_stroke.isChecked(), "strokeW": number_from_text(self.entry_stroke_w.text(), 0.85),
            "strokeColor": self.entry_stroke_color.text().strip() or "686868", "presets": presets,
        }

    def _toggle_layout_advanced_qt(self, checked: bool) -> None:
        self.layout_advanced_body.setVisible(bool(checked))
        self.layout_advanced_toggle.setText("Thu gọn cấu hình nâng cao" if checked else "Mở cấu hình kỹ thuật nâng cao")

    def _save_layout_preview_qt(self) -> None:
        from workshops.layout.print_layout import save_layout
        canvas = getattr(self, "_layout_canvas", None)
        if canvas is None:
            self._layout_live_preview_qt()
            canvas = getattr(self, "_layout_canvas", None)
        if canvas is None:
            QMessageBox.warning(self, "Layout Preview", "Chưa có preview để lưu.")
            return
        output, _ = QFileDialog.getSaveFileName(self, "Lưu preview Layout", "layout_preview.jpg", "JPEG (*.jpg *.jpeg);;PNG (*.png)")
        if output:
            payload = getattr(self, "_layout_payload", None) or {}
            save_layout(canvas, payload, output)
            self._latest_output_path = output
            self.status_bar.showMessage(f"Đã lưu preview: {output}", 3000)

    def _print_layout_preview_qt(self) -> None:
        canvas = getattr(self, "_layout_canvas", None)
        if canvas is None:
            self._layout_live_preview_qt()
            canvas = getattr(self, "_layout_canvas", None)
        if canvas is None:
            QMessageBox.warning(self, "Layout Preview", "Chưa có preview để in.")
            return
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        dialog = QPrintDialog(printer, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            from PIL.ImageQt import ImageQt
            image = QImage(ImageQt(canvas))
            painter = QPainter(printer)
            painter.drawImage(printer.pageRect(QPrinter.Unit.DevicePixel).toRect(), image)
            painter.end()

    def _layout_live_preview_qt(self) -> None:
        sources = [p for p in self.layout_sources if Path(p).is_file()]
        active = any(v["chk"].isChecked() and v["count"].value() > 0 for v in self.layout_preset_vars.values())
        if not sources or not active:
            self._layout_canvas = None
            self._layout_payload = None
            self.layout_preview.clear()
            self.layout_preview.setText("Chọn ảnh và ít nhất một preset để xem preview")
            panel = self._side_panel_windows.get("layout")
            if panel is not None and panel.isVisible():
                panel.preview.clear()
                panel.preview.setText("Chọn ảnh và ít nhất một preset để xem preview")
                panel.set_status("Preview chưa có dữ liệu hợp lệ")
            return
        try:
            from workshops.layout.print_layout import build_layout_canvas
            canvas, payload = build_layout_canvas(sources if len(sources) > 1 else sources[0], self._layout_config_qt(), False, None)
            self._layout_canvas = canvas
            self._layout_payload = payload
            self._set_layout_preview(canvas)
            panel = self._side_panel_windows.get("layout")
            if panel is not None and panel.isVisible():
                panel.set_pil_image(canvas)
                panel.set_status(f"Đã cập nhật theo tùy chọn mới · {canvas.width} × {canvas.height} px")
        except Exception as exc:
            self.layout_preview.setText(f"Preview chưa sẵn sàng: {exc}")

    def _set_layout_preview(self, canvas: Any) -> None:
        from PIL.ImageQt import ImageQt
        pixmap = QPixmap.fromImage(QImage(ImageQt(canvas)))
        self.layout_preview.setPixmap(pixmap.scaled(760, 420, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

    def _layout_preview_toggle_qt(self) -> None:
        self._layout_live_preview_qt()
        panel = self._side_panel_windows.get("layout")
        if panel is not None:
            panel.close()
            self._side_panel_windows.pop("layout", None)
            self.layout_preview_button.setText("MỞ XEM TRƯỚC")
            return
        owner = self._workshop_windows.get("layout")
        if owner is None:
            return
        panel = QtSidePanelWindow("Layout Preview", owner)
        owner.set_preview_panel(panel)
        panel.apply_theme(self._stylesheet())
        self._side_panel_windows["layout"] = panel
        panel.destroyed.connect(self._on_layout_panel_destroyed)
        canvas = getattr(self, "_layout_canvas", None)
        if canvas is not None:
            panel.set_pil_image(canvas)
        save = QPushButton("Lưu")
        save.setShortcut("Ctrl+Shift+S")
        save.clicked.connect(self._save_layout_preview_qt)
        print_button = QPushButton("In")
        print_button.setShortcut("Ctrl+P")
        print_button.clicked.connect(self._print_layout_preview_qt)
        panel.action_row.addWidget(print_button)
        panel.action_row.addWidget(save)
        panel.show()
        self.layout_preview_button.setText("ĐÓNG XEM TRƯỚC")

    def _run_layout(self) -> None:
        if getattr(self, "_pipeline_run", None) or self._layout_busy_qt():
            return
        sources = [p for p in self.layout_sources if Path(p).is_file()]
        if not sources:
            QMessageBox.warning(self, "Layout", "Chưa chọn ảnh nguồn.")
            return
        output, _ = QFileDialog.getSaveFileName(self, "Lưu bản in", str(Path(self.save_dir) / "layout_result.jpg"), "JPEG (*.jpg *.jpeg);;PNG (*.png)")
        if not output:
            return
        existing = None
        if self.chk_append.isChecked():
            existing, _ = QFileDialog.getOpenFileName(self, "Chọn file đã xếp để xếp tiếp", "", "Ảnh (*.jpg *.jpeg *.png)")
            if not existing:
                return
        self.layout_run_button.setEnabled(False)
        self.layout_cancel_button.setEnabled(True)
        self._layout_thread = QThread(self)
        self._layout_worker = _LayoutWorker(sources, output, self._layout_config_qt(), self.chk_append.isChecked(), existing)
        self._layout_worker.moveToThread(self._layout_thread)
        self._layout_thread.started.connect(self._layout_worker.run)
        self._layout_worker.finished.connect(self._layout_finished)
        self._layout_worker.failed.connect(self._layout_failed)
        self._layout_worker.finished.connect(self._layout_thread.quit)
        self._layout_worker.failed.connect(self._layout_thread.quit)
        self._layout_thread.finished.connect(lambda: (self.layout_run_button.setEnabled(True), self.layout_cancel_button.setEnabled(False)))
        self._layout_thread.start()

    def _cancel_layout_qt(self) -> None:
        thread = getattr(self, "_layout_thread", None)
        if thread is not None and thread.isRunning():
            thread.requestInterruption()
            self.layout_cancel_button.setEnabled(False)
            self.layout_run_button.setEnabled(True)
            self.log.appendPlainText("Layout cancellation requested.")

    def _layout_finished(self, output: str, size: str) -> None:
        self._latest_output_path = output
        self.log.appendPlainText(f"Layout output: {output} ({size})")
        image = QImage(output)
        panel = self._side_panel_windows.get("layout")
        if panel is not None and panel.isVisible():
            panel.set_image(output)
        self.layout_preview.setPixmap(QPixmap.fromImage(image).scaled(
            self.layout_preview.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        ))

    def _layout_failed(self, trace: str) -> None:
        self.log.appendPlainText(trace)
        QMessageBox.critical(self, "Layout failed", trace.splitlines()[-1] if trace else "Unknown error")

    def _on_layout_panel_destroyed(self) -> None:
        self._side_panel_windows.pop("layout", None)
        owner = self._workshop_windows.get("layout")
        if owner is not None:
            owner.set_preview_panel(None)
        if hasattr(self, "layout_preview_button"):
            self.layout_preview_button.setText("MỞ XEM TRƯỚC")
