"""Compare the Git index with the upstream snapshot, independent of core.autocrlf."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest


def test_crop_print_snapshot():
    root = Path(__file__).resolve().parents[2]
    if not (root / ".git").exists() or not shutil.which("git"):
        pytest.skip("Snapshot check requires a Git checkout")
    shop = root / "workshops" / "crop_print_lite"
    lock = json.loads((shop / "source-lock.json").read_text(encoding="utf-8"))
    output = subprocess.check_output(
        ["git", "ls-files", "-z", "--stage", "--", "source/"], cwd=shop
    ).decode("utf-8")
    files = {}
    for item in output.split("\0"):
        if item:
            info, path = item.split("\t", 1)
            files[path.removeprefix("source/")] = info.split()[1]
    assert files == lock["git_blobs"], f"Check source against {lock['commit']}"
