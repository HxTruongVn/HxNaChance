"""Prepare a private Python environment without importing either Qt binding."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import subprocess
import sys
import traceback

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "source"
WINDOWS = os.name == "nt"


def runtime(home: Path, log) -> Path:
    base = SOURCE / "requirements.txt"
    req = SOURCE / "requirements-windows.txt" if WINDOWS else base
    # Match the standalone Windows bootstrap so its venv can be reused.
    key = "".join(hashlib.sha256(p.read_bytes()).hexdigest() for p in (req, base))
    suffix = hashlib.sha256(key.encode()).hexdigest()[:12]
    env = home / (".venv-" + suffix)
    py = env / ("Scripts/python.exe" if WINDOWS else "bin/python")
    probe = "import sys; assert sys.prefix != sys.base_prefix; import cv2,numpy,PIL,PyQt6.QtWidgets"
    if WINDOWS:
        probe += ",win32print"
    kwargs = dict(stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    if py.is_file() and subprocess.call([py, "-I", "-c", probe], **kwargs) == 0:
        return py
    if not (3, 10) <= sys.version_info[:2] <= (3, 12):
        raise RuntimeError("Cần Python 3.10–3.12 để tạo môi trường Crop_print_Lite.")
    lock = home / "setup.lock"
    with lock.open("a+b") as handle:
        if WINDOWS:
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not py.exists():
            subprocess.run([sys.executable, "-I", "-m", "venv", env], check=True, **kwargs)
        subprocess.run([py, "-I", "-m", "pip", "--isolated", "install",
                        "--only-binary=:all:", "-r", req], check=True, **kwargs)
        subprocess.run([py, "-I", "-c", probe], check=True, **kwargs)
    return py


def main() -> int:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    home = Path(os.environ.get("CROP_PRINT_HOME") or base / "HxTruong" / "Crop_print").resolve()
    home.mkdir(parents=True, exist_ok=True)
    log_path = home / "nachance.log"
    with log_path.open("w", encoding="utf-8") as log:
        try:
            env = dict(os.environ, CROP_PRINT_HOME=str(home))
            for key in ("QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH", "PYTHONPATH", "PYTHONHOME"):
                env.pop(key, None)
                os.environ.pop(key, None)
            py = runtime(home, log)
            return subprocess.call([py, "-I", HERE / "window.py", *sys.argv[1:]],
                                   env=env, cwd=SOURCE, stdout=log, stderr=subprocess.STDOUT)
        except Exception:
            traceback.print_exc(file=log)
            log.flush()
            if WINDOWS:
                import ctypes
                ctypes.windll.user32.MessageBoxW(0, f"Không thể mở Crop_print_Lite. Xem {log_path}", "NaChance", 16)
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
