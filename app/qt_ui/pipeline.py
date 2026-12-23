from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLineEdit, QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout, QComboBox, QDialog, QDialogButtonBox

from app.workflow_builder import DraftWorkflowSession
from .windows import PROJECT_ROOT


class PipelineController:
    def _show_pipeline_builder_qt(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("Pipeline Builder")
        dialog.resize(760, 560)
        root = QVBoxLayout(dialog)
        name = QLineEdit("Pipeline mới")
        root.addWidget(QLabel("Tên Pipeline"))
        root.addWidget(name)
        input_row = QHBoxLayout()
        pipeline_input = QLineEdit(self._source_path)
        pipeline_input.setPlaceholderText("Input ban đầu do Core cung cấp")
        choose_input = QPushButton("Chọn input")
        choose_input.clicked.connect(lambda: self._choose_pipeline_input_qt(pipeline_input))
        input_row.addWidget(QLabel("Input Core"))
        input_row.addWidget(pipeline_input, 1)
        input_row.addWidget(choose_input)
        root.addLayout(input_row)
        row = QHBoxLayout()
        available = QComboBox()
        for item in self._discovered_workshops:
            if self._pipeline_workshop_acceptance(item.workshop_id)[0]:
                available.addItem(item.menu_label or item.workshop_name, item)
        add = QPushButton("＋ Thêm bước")
        remove = QPushButton("− Xóa bước")
        up = QPushButton("↑")
        down = QPushButton("↓")
        row.addWidget(available, 1)
        row.addWidget(add)
        row.addWidget(remove)
        row.addWidget(up)
        row.addWidget(down)
        root.addLayout(row)
        steps = QListWidget()
        root.addWidget(steps, 1)
        draft = DraftWorkflowSession(name.text())
        def add_step() -> None:
            item = available.currentData()
            if item is None:
                return
            accepted, reason = self._pipeline_workshop_acceptance(item.workshop_id)
            if not accepted:
                QMessageBox.warning(dialog, "Pipeline", f"Workshop chưa được chấp nhận: {item.workshop_id}\\n{reason}")
                return
            # Capture a value snapshot only; the builder must not open a live Workshop window.
            snapshot = self._capture_workshop_pipeline_state_qt(item.workshop_id)
            snapshot["pipeline_input"] = pipeline_input.text().strip()
            draft.add_step(item.workshop_id, item.menu_label or item.workshop_name, item.version, snapshot)
            entry = QListWidgetItem(item.menu_label or item.workshop_name)
            entry.setData(Qt.ItemDataRole.UserRole, len(draft.steps) - 1)
            steps.addItem(entry)
        def remove_step() -> None:
            row_index = steps.currentRow()
            if 0 <= row_index < len(draft.steps):
                draft.remove(row_index)
                steps.takeItem(row_index)
                for index in range(steps.count()):
                    steps.item(index).setData(Qt.ItemDataRole.UserRole, index)
        def move_step(delta: int) -> None:
            row_index = steps.currentRow()
            if not draft.move(row_index, delta):
                return
            item = steps.takeItem(row_index)
            target = row_index + delta
            steps.insertItem(target, item)
            steps.setCurrentRow(target)
            for index in range(steps.count()):
                steps.item(index).setData(Qt.ItemDataRole.UserRole, index)
        add.clicked.connect(add_step)
        remove.clicked.connect(remove_step)
        up.clicked.connect(lambda: move_step(-1))
        down.clicked.connect(lambda: move_step(1))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        run_saved = QPushButton("Lưu và chạy")
        buttons.addButton(run_saved, QDialogButtonBox.ButtonRole.ActionRole)
        def save_pipeline(run_after_save: bool = False) -> None:
            if steps.count() == 0:
                QMessageBox.warning(dialog, "Pipeline", "Pipeline phải có ít nhất một Workshop.")
                return
            pipeline_steps = draft.to_pipeline_steps()
            try:
                pipeline_id = self.pipeline_store.save(name.text(), pipeline_steps)
                self.log.appendPlainText(f"Pipeline saved: {name.text()} ({pipeline_id})")
                if run_after_save:
                    pipeline = self.pipeline_store.get(pipeline_id)
                    dialog.accept()
                    if pipeline:
                        self._run_pipeline_qt(pipeline)
                else:
                    dialog.accept()
            except Exception as exc:
                QMessageBox.critical(dialog, "Pipeline", str(exc))
        buttons.accepted.connect(lambda: save_pipeline(False))
        run_saved.clicked.connect(lambda: save_pipeline(True))
        buttons.rejected.connect(dialog.reject)
        root.addWidget(buttons)
        dialog.exec()

    def _choose_pipeline_input_qt(self, field: QLineEdit) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Chọn input ban đầu cho Pipeline", "", "Images (*.png *.jpg *.jpeg *.bmp)")
        if path:
            field.setText(path)

    def _capture_workshop_pipeline_state_qt(self, workshop_id: str) -> dict[str, Any]:
        payload = self._state_payload_qt()
        return dict(payload.get(workshop_id) or {})

    def _apply_pipeline_step_state_qt(self, workshop_id: str, state: dict[str, Any]) -> None:
        adapter = self._adapters.get(workshop_id)
        if adapter:
            getattr(self, adapter.restore)(state)

    def _pipeline_workshop_acceptance(self, workshop_id: str) -> tuple[bool, str]:
        from core.review.approval import snapshot_matches
        adapter = self._adapters.get(workshop_id)
        if not adapter or not adapter.pipeline:
            return False, "Workshop chưa hỗ trợ Pipeline hoặc không có trong phiên."
        root = PROJECT_ROOT / "workshops" / workshop_id
        if (root / ".nachance" / "approval.json").exists() and not snapshot_matches(root):
            return False, "Workshop đã thay đổi sau khi được duyệt."
        return True, ""

    def _run_pipeline_qt(self, pipeline: dict[str, Any]) -> None:
        if getattr(self, "_pipeline_run", None):
            self.status_bar.showMessage("Pipeline đang chạy.", 3000)
            return
        steps = list(pipeline.get("steps") or [])
        if not steps:
            QMessageBox.information(self, "Pipeline", "Pipeline không có bước để chạy.")
            return
        for step in steps:
            accepted, reason = self._pipeline_workshop_acceptance(str(step.get("workshop_id", "")))
            if not accepted:
                QMessageBox.warning(self, "Pipeline", f"Không thể chạy Workshop chưa được chấp nhận: {step.get('workshop_id')}\\n{reason}")
                return
            adapter = self._adapters[str(step["workshop_id"])]
            if adapter.busy and getattr(self, adapter.busy)():
                self.status_bar.showMessage(f"Workshop {step['workshop_id']} đang xử lý.", 4000)
                return
        initial_input = ((steps[0].get("state") or {}).get("pipeline_input") or self._source_path or "").strip()
        if not initial_input or not Path(initial_input).is_file():
            QMessageBox.warning(self, "Pipeline", "Hãy xác định input ban đầu của Core trước khi chạy Pipeline.")
            return
        try:
            output_dir = tempfile.mkdtemp(prefix="nachance-pipeline-")
        except OSError as exc:
            QMessageBox.warning(self, "Pipeline", f"Không tạo được thư mục kết quả: {exc}")
            return
        self._pipeline_run = {
            "pipeline": pipeline, "steps": steps, "index": 0, "failed": False,
            "current_input": initial_input, "outputs": [], "output_dir": output_dir,
        }
        self.status_bar.showMessage(f"Đang chạy Pipeline: {pipeline.get('name', '')}", 4000)
        self._run_next_pipeline_step_qt()

    def _run_next_pipeline_step_qt(self) -> None:
        run = getattr(self, "_pipeline_run", None)
        if not run or run.get("failed"):
            return
        if run["index"] >= len(run["steps"]):
            self.status_bar.showMessage("Pipeline hoàn tất", 5000)
            self.log.appendPlainText("Pipeline completed successfully")
            self._pipeline_run = None
            return
        step = run["steps"][run["index"]]
        workshop_id = step["workshop_id"]
        current_input = run.get("current_input")
        if not current_input or not Path(current_input).is_file():
            self._pipeline_step_failed_qt(f"Không có input hợp lệ cho bước {workshop_id}")
            return
        adapter = self._adapters[workshop_id]
        # Workers emit output before their QThread has finished its teardown.
        # Repeated steps must not replace that workshop's live worker/thread.
        if adapter.busy and getattr(self, adapter.busy)():
            QTimer.singleShot(25, self, lambda: self._continue_pipeline_qt(run))
            return
        try:
            self._open_workshop_window(workshop_id)
            self._apply_pipeline_step_state_qt(workshop_id, step.get("state") or {})
            self._receive_workshop_input_qt(workshop_id, current_input)
            run["index"] += 1
            run["awaiting_output"] = True
            getattr(self, adapter.pipeline)()
        except Exception as exc:
            self._pipeline_step_failed_qt(str(exc))

    def _pipeline_output_path_qt(self, workshop_id: str, index: int) -> str:
        return str(Path(self._pipeline_run["output_dir"]) / f"{index:03}_{workshop_id}.png")

    def _continue_pipeline_qt(self, expected_run: dict[str, Any]) -> None:
        if getattr(self, "_pipeline_run", None) is expected_run:
            self._run_next_pipeline_step_qt()

    def _pipeline_worker_finished_qt(self, output: str, detail: str) -> None:
        run = getattr(self, "_pipeline_run", None)
        if run is None or not run.get("awaiting_output", True):
            return
        if not output or not Path(output).is_file():
            self._pipeline_step_failed_qt("Workshop không trả về tệp kết quả hợp lệ.")
            return
        if "awaiting_output" in run:
            run["awaiting_output"] = False
        run["current_input"] = output
        run["outputs"].append(output)
        self._latest_output_path = output
        self.log.appendPlainText(f"Pipeline step output: {output} ({detail})")
        QTimer.singleShot(0, self, lambda: self._continue_pipeline_qt(run))

    def _pipeline_worker_failed_qt(self, trace: str) -> None:
        self._pipeline_step_failed_qt(trace.splitlines()[-1] if trace else "Unknown error")

    def _pipeline_step_failed_qt(self, message: str) -> None:
        run = getattr(self, "_pipeline_run", None)
        if run is not None:
            run["failed"] = True
        self.status_bar.showMessage("Pipeline dừng ở bước hiện tại", 6000)
        self.log.appendPlainText("Pipeline failed: " + message)
        QMessageBox.critical(self, "Pipeline", message)
        self._pipeline_run = None

    def _refresh_quick_pipelines_qt(self) -> None:
        if not hasattr(self, "quick_pipeline_list"):
            return
        self.quick_pipeline_list.clear()
        for row in self.pipeline_store.list()[:12]:
            item = QListWidgetItem(f"{row['name']}  ·  {row['updated_at']}")
            item.setData(Qt.ItemDataRole.UserRole, row["id"])
            self.quick_pipeline_list.addItem(item)
        if self.quick_pipeline_list.count() == 0:
            self.quick_pipeline_list.addItem("Chưa có Pipeline nhanh.")

    def _selected_pipeline_qt(self) -> dict[str, Any] | None:
        if not hasattr(self, "quick_pipeline_list"):
            return None
        item = self.quick_pipeline_list.currentItem()
        pipeline_id = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if pipeline_id is None:
            return None
        return self.pipeline_store.get(int(pipeline_id))

    def _load_selected_pipeline_qt(self) -> None:
        item = self.quick_pipeline_list.currentItem() if hasattr(self, "quick_pipeline_list") else None
        if item is not None:
            self._open_saved_pipeline_qt(item)

    def _run_selected_pipeline_qt(self) -> None:
        pipeline = self._selected_pipeline_qt()
        if pipeline is None:
            QMessageBox.information(self, "Pipeline", "Chọn một Pipeline trước.")
            return
        self._run_pipeline_qt(pipeline)

    def _open_saved_pipeline_qt(self, item: QListWidgetItem) -> None:
        pipeline_id = item.data(Qt.ItemDataRole.UserRole)
        if pipeline_id is None:
            return
        pipeline = self.pipeline_store.get(int(pipeline_id))
        if not pipeline:
            return
        missing = [step["workshop_id"] for step in pipeline["steps"] if step["workshop_id"] not in self._session_workshop_ids()]
        if missing:
            QMessageBox.warning(self, "Pipeline chưa khả dụng", "Workshop thiếu: " + ", ".join(missing))
            return
        for step in pipeline["steps"]:
            self._open_workshop_window(step["workshop_id"])
            self._apply_pipeline_step_state_qt(step["workshop_id"], step.get("state") or {})
        self.status_bar.showMessage(f"Đã nạp Pipeline: {pipeline['name']} (snapshot cấu hình được giữ nguyên).", 5000)
