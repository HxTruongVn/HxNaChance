from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Any


from .windows import PROJECT_ROOT


class ProcessManager:
    def _poll_workshop_processes(self) -> None:
        for name, process in list(self._self_hosted_processes.items()):
            code = process.poll()
            if code is None:
                continue
            if process.stdin is not None:
                process.stdin.close()
            del self._self_hosted_processes[name]
            self._on_workshop_closed(name)
            if code:
                self.log.appendPlainText(f"{name} đã thoát với mã {code}. Kiểm tra nhật ký Workshop.")
        if not self._self_hosted_processes:
            self._process_timer.stop()

    def _send_process_command(self, process, action: str, **kwargs) -> bool:
        if process.stdin is None or process.stdin.closed:
            return False
        try:
            line = json.dumps({"action": action, **kwargs}) + "\n"
            process.stdin.write(line.encode("utf-8"))
            process.stdin.flush()
            return True
        except (OSError, ValueError):
            return False

    def _launch_self_hosted_workshop(self, workshop_id: str, manifest: dict[str, Any]) -> None:
        """Launch an approved Workshop in its own process, without importing its UI."""
        process = self._self_hosted_processes.get(workshop_id)
        if process is not None:
            if process.poll() is None:
                if process.stdin is not None and process.stdin.closed:
                    self.status_bar.showMessage(f"Workshop {workshop_id} đang đóng.", 3000)
                    return
                self._send_process_command(process, "focus")
                self._on_workshop_activated(workshop_id)
                self.status_bar.showMessage(f"Workshop {workshop_id} đang chạy độc lập", 3000)
                return
            # The process may exit after the last timer tick. Reap it before
            # registering the replacement so its pipes and state are released.
            self._poll_workshop_processes()
        launcher = manifest.get("launcher") or {}
        module = launcher.get("module")
        if not module or launcher.get("mode") != "process":
            raise ValueError(f"Launcher self-hosted không hợp lệ cho Workshop '{workshop_id}'")
        env = os.environ.copy()
        env["NACHANCE_CORE_ROOT"] = str(PROJECT_ROOT)
        env.pop("NACHANCE_CONTROL", None)
        controlled = launcher.get("control") == "json-lines-v1"
        if controlled:
            env["NACHANCE_CONTROL"] = "json-lines-v1"
        try:
            process = subprocess.Popen(
                [sys.executable, "-m", str(module)], cwd=str(PROJECT_ROOT), env=env,
                stdin=subprocess.PIPE if controlled else None, bufsize=0,
            )
        except OSError as exc:
            raise RuntimeError(f"Không thể khởi chạy Workshop '{workshop_id}': {exc}") from exc
        self._self_hosted_processes[workshop_id] = process
        self._process_timer.start()
        self._on_workshop_activated(workshop_id)
        self.status_bar.showMessage(f"Đang mở {workshop_id}. Lần đầu có thể cần cài thư viện.", 8000)
