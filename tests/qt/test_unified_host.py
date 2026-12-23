"""Exercise the Qt host without downloading models or starting external programs."""
import os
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
