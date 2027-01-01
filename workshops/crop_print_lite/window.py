"""PySide6 process. The original studio package stays independent of NaChance."""
import json
import os
from pathlib import Path
from queue import SimpleQueue, Empty
import sys
from threading import Thread


def read_commands(queue):
    try:
        for line in os.fdopen(os.dup(sys.stdin.fileno()), "rb"):
            queue.put(json.loads(line))
    finally:
        queue.put({"action": "close"})


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parent / "source"))
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from studio.ui.main_window import HxTruongMainWindow
    from studio.ui.widgets import ComboWheelGuard

    app = QApplication([sys.argv[0]])
    app.setApplicationName("Crop Print")
    app.setStyle("Fusion")
    guard = ComboWheelGuard(app)
    app.installEventFilter(guard)
    window = HxTruongMainWindow()
    screen = window.screen().availableGeometry()
    window.resize(min(window.width(), screen.width()), min(window.height(), screen.height() - 48))
    if len(sys.argv) > 1:
        window.crop_tab.load_path(sys.argv[1], reset_output=True)
    commands = SimpleQueue()

    def dispatch():
        try:
            command = commands.get_nowait()
        except Empty:
            return
        if command["action"] == "close":
            window.close()
            return
        if command["action"] == "open":
            window.tabs.setCurrentWidget(window.crop_tab)
            window.crop_tab.load_path(command["path"], reset_output=True)
        if window.isMinimized():
            window.showNormal()
        window.raise_()
        window.activateWindow()

    timer = QTimer(window)
    if os.environ.get("NACHANCE_CONTROL") == "json-lines-v1":
        Thread(target=read_commands, args=(commands,), daemon=True).start()
        timer.timeout.connect(dispatch)
        timer.start(100)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
