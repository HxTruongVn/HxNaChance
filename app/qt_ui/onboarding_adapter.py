from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLineEdit, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QWidget, QVBoxLayout, QComboBox

from .windows import PROJECT_ROOT


class OnboardingAdapter:
    def _onboarding_menu(self, workshop_menu):
        workshop_menu.addAction("Open Onboarding", lambda: self._open_workshop_window("onboarding"))
        workshop_menu.addAction("Import Workshop ZIP…", self._open_onboarding_import)

    def _snapshot_repo_qt(self):
        if not hasattr(self, "repo_source"):
            return None
        plan = self.repo_plan.currentData()
        return {
            "source": self.repo_source.text(),
            "profile": {key: field.text() for key, field in self.repo_profile_fields.items()},
            "plan": getattr(plan, "value", plan),
        }

    def _restore_repo_state_qt(self, payload: dict[str, Any]) -> None:
        if hasattr(self, "repo_source"):
            self.repo_source.setText(str(payload.get("source", "")))
        for key, value in (payload.get("profile") or {}).items():
            field = getattr(self, "repo_profile_fields", {}).get(key)
            if field is not None:
                field.setText(str(value))
        plan = payload.get("plan")
        if hasattr(self, "repo_plan") and plan is not None:
            index = self.repo_plan.findData(plan)
            if index >= 0:
                self.repo_plan.setCurrentIndex(index)

    def _build_workshop_onboarding_tab(self) -> QWidget:
        from core.review.workflow import ReviewWorkflow
        from core.review.models import IntegrationMode
        self._workshop_onboarding_workflow = ReviewWorkflow(
            PROJECT_ROOT / ".nachance" / "quarantine",
            warehouse_root=PROJECT_ROOT / ".nachance" / "warehouse",
            scaffold_root=PROJECT_ROOT / "workshops",
        )
        self._workshop_onboarding_case = None
        page = QWidget()
        outer = QVBoxLayout(page)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        layout = QVBoxLayout(body)
        title = QLabel("Workshop Onboarding")
        title.setObjectName("panelTitle")
        layout.addWidget(title)
        description = QLabel("Chọn Workshop ZIP hoặc thư mục, kiểm tra manifest và SHA-256, sau đó tiếp nhận vào Core để mở Workshop.")
        description.setWordWrap(True)
        layout.addWidget(description)

        source_row = QHBoxLayout()
        self.repo_source = QLineEdit()
        self.repo_source.setPlaceholderText("Chọn Workshop ZIP hoặc thư mục Workshop")
        choose_folder = QPushButton("Folder")
        choose_folder.clicked.connect(self._repo_choose_folder)
        choose_zip = QPushButton("Import Workshop ZIP…")
        choose_zip.clicked.connect(self._repo_choose_zip)
        submit = QPushButton("Verify và Tiếp nhận")
        submit.clicked.connect(self._repo_submit)
        source_row.addWidget(self.repo_source, 1)
        source_row.addWidget(choose_folder)
        source_row.addWidget(choose_zip)
        source_row.addWidget(submit)
        layout.addLayout(source_row)
        self.repo_status = QLabel("Chưa có hồ sơ")
        layout.addWidget(self.repo_status)

        profile = QGroupBox("Hồ sơ Workshop")
        profile_form = QFormLayout(profile)
        self.repo_profile_fields: dict[str, QLineEdit] = {}
        for key, label_text in (("workshop_id", "ID"), ("name", "Tên"), ("version", "Version"), ("description", "Mô tả"), ("author", "Tác giả"), ("license", "License"), ("source_url", "Source URL"), ("source_revision", "Commit / Tag"), ("entrypoint", "Entrypoint"), ("runtime", "Runtime JSON"), ("capabilities_required", "Capabilities bắt buộc CSV"), ("capabilities_optional", "Capabilities tùy chọn CSV"), ("io", "Input/Output JSON"), ("network", "Network"), ("offline", "Offline"), ("timeout_seconds", "Timeout giây"), ("cancel_supported", "Cancel"), ("notes", "Ghi chú")):
            field = QLineEdit()
            self.repo_profile_fields[key] = field
            profile_form.addRow(label_text, field)
        save_profile = QPushButton("Cấp / lưu hồ sơ")
        save_profile.clicked.connect(self._repo_save_profile)
        profile_form.addRow(save_profile)
        layout.addWidget(profile)

        plan_row = QHBoxLayout()
        self.repo_plan = QComboBox()
        for mode in IntegrationMode:
            self.repo_plan.addItem(mode.value, mode)
        plan_row.addWidget(QLabel("Integration plan"))
        plan_row.addWidget(self.repo_plan)
        for label_text, callback in (("Lưu phương án", self._repo_select_plan), ("Register Resources", self._repo_register_resources), ("Build Scaffold", self._repo_build_scaffold), ("Contract Test", self._repo_contract_test), ("Approve", self._repo_approve)):
            button = QPushButton(label_text)
            button.clicked.connect(callback)
            plan_row.addWidget(button)
        layout.addLayout(plan_row)
        self.repo_report = QPlainTextEdit()
        self.repo_report.setReadOnly(True)
        self.repo_report.setPlainText("Chưa có intake report.")
        layout.addWidget(self.repo_report, 1)
        layout.addStretch(1)
        scroll.setWidget(body)
        outer.addWidget(scroll)
        return page

    def _open_onboarding_import(self) -> None:
        self._open_workshop_window("onboarding")
        QTimer.singleShot(0, lambda: self.repo_source.setFocus() if hasattr(self, "repo_source") else None)

    def _repo_choose_folder(self) -> None:
        selected = QFileDialog.getExistingDirectory(self, "Chọn repository cần tiếp nhận")
        if selected:
            self.repo_source.setText(selected)

    def _repo_choose_zip(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(self, "Import Workshop ZIP", "", "Workshop packages (*.zip);;ZIP (*.zip);;All files (*.*)")
        if selected:
            self.repo_source.setText(selected)

    def _repo_submit(self) -> None:
        source = self.repo_source.text().strip()
        if not source:
            QMessageBox.warning(self, "Workshop Onboarding", "Hãy chọn thư mục hoặc ZIP trước.")
            return
        try:
            self._workshop_onboarding_case = self._workshop_onboarding_workflow.submit(source, source_label=source)
            self._repo_load_profile(self._workshop_onboarding_case.profile)
            self._repo_refresh()
        except Exception as exc:
            QMessageBox.critical(self, "Không thể tiếp nhận repo", str(exc))

    def _repo_load_profile(self, profile: Any) -> None:
        if profile is None:
            return
        for key, field in self.repo_profile_fields.items():
            value = getattr(profile, key, "")
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)
            field.setText("" if value is None else str(value))

    def _repo_profile_values(self) -> dict[str, Any]:
        values = {key: field.text().strip() for key, field in self.repo_profile_fields.items()}
        for key in ("runtime", "io"):
            if values[key]:
                values[key] = json.loads(values[key])
        for key in ("capabilities_required", "capabilities_optional"):
            values[key] = [item.strip() for item in values[key].split(",") if item.strip()]
        values["timeout_seconds"] = int(values["timeout_seconds"]) if values["timeout_seconds"] else None
        return values

    def _repo_save_profile(self) -> None:
        if self._workshop_onboarding_case is None:
            QMessageBox.warning(self, "Workshop Onboarding", "Hãy tiếp nhận repo trước.")
            return
        try:
            profile = self._workshop_onboarding_workflow.complete_profile(self._workshop_onboarding_case, self._repo_profile_values())
            self._repo_load_profile(profile)
            self._repo_refresh()
        except Exception as exc:
            QMessageBox.critical(self, "Hồ sơ chưa hợp lệ", str(exc))

    def _repo_select_plan(self) -> None:
        if self._workshop_onboarding_case is None:
            QMessageBox.warning(self, "Workshop Onboarding", "Hãy tiếp nhận repo trước.")
            return
        try:
            from core.review.models import IntegrationMode
            self._workshop_onboarding_workflow.select_plan(self._workshop_onboarding_case, IntegrationMode(self.repo_plan.currentData().value if hasattr(self.repo_plan.currentData(), "value") else self.repo_plan.currentData()))
            self._repo_refresh()
        except Exception as exc:
            QMessageBox.critical(self, "Không thể chọn phương án", str(exc))

    def _repo_register_resources(self) -> None:
        try:
            self._workshop_onboarding_workflow.register_resources(self._workshop_onboarding_case)
            self._repo_refresh()
        except Exception as exc:
            QMessageBox.critical(self, "Resource intake thất bại", str(exc))

    def _repo_build_scaffold(self) -> None:
        try:
            self._workshop_onboarding_workflow.build_scaffold(self._workshop_onboarding_case)
            self._repo_refresh()
        except Exception as exc:
            QMessageBox.critical(self, "Không tạo được scaffold", str(exc))

    def _repo_contract_test(self) -> None:
        try:
            self._workshop_onboarding_workflow.contract_test(self._workshop_onboarding_case)
            self._repo_refresh()
        except Exception as exc:
            QMessageBox.critical(self, "Contract test thất bại", str(exc))

    def _repo_approve(self) -> None:
        if self._workshop_onboarding_case is None:
            return
        answer = QMessageBox.question(self, "Phê duyệt", "Phê duyệt hồ sơ này sau khi contract test đã đạt?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self._workshop_onboarding_workflow.approve(self._workshop_onboarding_case, approver="desktop-user")
            self._repo_refresh()
        except Exception as exc:
            QMessageBox.critical(self, "Không thể phê duyệt", str(exc))

    def _repo_refresh(self) -> None:
        case = self._workshop_onboarding_case
        if case is None:
            return
        self.repo_status.setText(f"{case.state.value.upper()} • {case.case_id}")
        payload: dict[str, Any] = {"case_id": case.case_id, "state": case.state.value, "quarantine_path": case.quarantine_path, "integration_mode": case.integration_mode.value if case.integration_mode else None, "contract_results": case.contract_results, "events": case.events}
        if case.report:
            from core.review.inspector import report_to_dict
            payload["intake_report"] = report_to_dict(case.report)
        if case.profile:
            payload["profile"] = case.profile.to_dict()
        if case.resource_registry_path:
            payload["resource_registry"] = case.resource_registry_path
        if case.adapter_path:
            payload["adapter_path"] = case.adapter_path
        self.repo_report.setPlainText(json.dumps(payload, ensure_ascii=False, indent=2, default=str))

    def _inspect_workshop_onboarding(self) -> None:
        self._repo_submit()


