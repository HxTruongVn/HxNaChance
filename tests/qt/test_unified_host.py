"""Exercise the Qt host without downloading models or starting external programs."""
import json
import os
import shutil
import time
import subprocess
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication
from app.qt_ui import QtNaChanceWindow


def test_empty_host_imports_no_workshop(tmp_path):
    subprocess.run([sys.executable, "-c", """
import sys
from pathlib import Path

class BlockWorkshops:
    def find_spec(self, fullname, *args):
        if fullname.split('.')[0] == 'workshops':
            raise AssertionError(fullname)

sys.meta_path.insert(0, BlockWorkshops())
from PySide6.QtWidgets import QApplication
import app.qt_ui.main_window as host
host.PROJECT_ROOT = Path(sys.argv[1])
(host.PROJECT_ROOT / 'workshops').mkdir()
app = QApplication([])
window = host.QtNaChanceWindow()
assert window._session_order == []
assert not window._adapters
assert not window._workshop_launcher_buttons
window._next_workshop_qt()
window._previous_workshop_qt()
assert window.close()
app.processEvents()
""", str(tmp_path)], check=True, timeout=45)


@pytest.fixture
def host():
    app = QApplication.instance() or QApplication([])
    window = QtNaChanceWindow()
    yield window
    window.close()
    app.processEvents()


def test_run_routes_to_active_shop(host, monkeypatch):
    calls = []
    monkeypatch.setattr(host, "_run_layout", lambda: calls.append("layout"))
    monkeypatch.setattr(host, "_run_photo", lambda: calls.append("photo"))
    for wid in ("layout", "photo"):
        host._open_workshop_window(wid)
        host._shortcut_run_qt()
    assert calls == ["layout", "photo"]


def test_pipeline_requires_discovered_runner(host):
    for wid in ("layout", "photo"):
        assert host._pipeline_workshop_acceptance(wid)[0]
    for wid in ("onboarding", "crop_print_lite", "missing"):
        assert not host._pipeline_workshop_acceptance(wid)[0]
    assert "crop_print_lite" in host._workshop_launcher_buttons


def test_two_step_pipeline_routes_exactly_once(host, tmp_path, monkeypatch):
    from PIL import Image
    source = tmp_path / "source.png"
    first = tmp_path / "first.png"
    last = tmp_path / "last.png"
    for image in (source, first, last):
        Image.new("RGB", (12, 16)).save(image)
    calls = []

    def layout():
        calls.append(host.layout_sources[0])
        host._pipeline_worker_finished_qt(str(first), "layout")

    def photo():
        calls.append(host._photo_source_paths[0])
        host._pipeline_worker_finished_qt(str(last), "photo")

    monkeypatch.setattr(host, "_run_layout_for_pipeline_qt", layout)
    monkeypatch.setattr(host, "_run_photo_for_pipeline_qt", photo)
    host._source_path = str(source)
    host._run_pipeline_qt({"steps": [{"workshop_id": "layout"}, {"workshop_id": "photo"}]})
    for _ in range(5):
        QApplication.processEvents()
    assert calls == [str(source), str(first)]
    assert host._pipeline_run is None
    assert host._latest_output_path == str(last)


def test_photo_pipeline_snapshot_restores_controls(host):
    host._open_workshop_window("photo")
    host.photo_fidelity.setValue(64)
    host.photo_skin.setChecked(True)
    saved = host._capture_workshop_pipeline_state_qt("photo")
    host.photo_fidelity.setValue(15)
    host.photo_skin.setChecked(False)
    host._apply_pipeline_step_state_qt("photo", saved)
    assert host.photo_fidelity.value() == 64
    assert host.photo_skin.isChecked()


def test_manifest_only_workshop_lifecycle(tmp_path, monkeypatch):
    """Run a real standalone child without importing it or installing models."""
    import app.qt_ui.main_window as host_module
    import app.qt_ui.process_manager as process_module

    root = tmp_path / "workspace"
    workshop = root / "workshops" / "arbitrary_folder"
    workshop.mkdir(parents=True)
    (workshop.parent / "__init__.py").touch()
    manifest = {
        "self_hosted": True,
        "launcher": {
            "module": "workshops.arbitrary_folder",
            "mode": "process",
            "control": "json-lines-v1",
        },
        "io": {"accepts": ["image"]},
    }
    (workshop / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (workshop / "__main__.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "data = sys.stdin.buffer.read()\n"
        "Path('received.jsonl').write_bytes(data)\n",
        encoding="utf-8",
    )
    # Neither a legacy Tk entry point nor a malformed process launcher
    # belongs in the Qt launcher's list, even if its Core manifest is valid.
    for name, other in {
        "legacy": {"ui": {"module": "does_not_exist"}},
        "bad_launcher": {"self_hosted": True, "launcher": {"module": "not a module", "mode": "process"}},
    }.items():
        folder = workshop.parent / name
        folder.mkdir()
        (folder / "manifest.json").write_text(json.dumps(other), encoding="utf-8")
    malformed = workshop.parent / "malformed"
    malformed.mkdir()
    (malformed / "manifest.json").write_text('{"capabilities": null}', encoding="utf-8")
    monkeypatch.setattr(host_module, "PROJECT_ROOT", root)
    monkeypatch.setattr(process_module, "PROJECT_ROOT", root)
    app = QApplication.instance() or QApplication([])
    window = host_module.QtNaChanceWindow()
    key = "arbitrary_folder"
    module_name = "workshops.arbitrary_folder"
    try:
        assert window._session_order == [key]
        assert module_name not in sys.modules
        window._open_workshop_window(key)
        launched = window._self_hosted_processes[key]
        window._open_workshop_window(key)
        assert window._self_hosted_processes[key] is launched
        source = tmp_path / "ảnh thử.png"
        source.touch()
        window._latest_output_path = str(source)
        assert window.exchange_target_combo.currentData() == key
        window._send_core_output_to_workshop_qt()
        window._close_workshop_by_id(key)
        for _ in range(200):
            app.processEvents()
            window._poll_workshop_processes()
            if key not in window._self_hosted_processes:
                break
            time.sleep(0.01)
        assert launched.poll() == 0
        assert window._workshop_launcher_buttons[key].text() == "OPEN"
        assert window._active_workshop_id is None
        assert module_name not in sys.modules
        received = [
            json.loads(line)
            for line in (root / "received.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        assert received == [
            {"action": "focus"}, {"action": "focus"},
            {"action": "open", "path": str(source.resolve())},
        ]
    finally:
        window.close()
        app.processEvents()

    shutil.rmtree(workshop)
    reopened = host_module.QtNaChanceWindow()
    try:
        assert not reopened._session_order
        assert key not in reopened._workshop_launcher_buttons
    finally:
        reopened.close()
        app.processEvents()


def test_pipeline_missing_output_does_not_advance(host, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    source = tmp_path / "input.png"
    from PIL import Image
    Image.new("RGB", (10, 10)).save(source)
    failures = []
    monkeypatch.setattr(QMessageBox, "critical", lambda _parent, _title, message: failures.append(message))
    monkeypatch.setattr(host, "_run_layout_for_pipeline_qt", lambda: host._pipeline_worker_finished_qt(str(tmp_path / "missing.png"), "test"))
    monkeypatch.setattr(host, "_run_photo_for_pipeline_qt", lambda: pytest.fail("Invalid output reached Photo"))
    host._source_path = str(source)
    host._run_pipeline_qt({"steps": [{"workshop_id": "layout"}, {"workshop_id": "photo"}]})
    QApplication.processEvents()
    assert len(failures) == 1
    assert host._pipeline_run is None
    assert host._source_path == str(source)
