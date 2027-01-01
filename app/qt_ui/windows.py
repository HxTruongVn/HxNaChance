from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Signal, Qt
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QMainWindow, QWidget, QVBoxLayout


PROJECT_ROOT = Path(__file__).resolve().parents[2]
APP_ICON_PATH = PROJECT_ROOT / "assets" / "icons" / "logo (1).ico"
TITLE_LOGO_PATH = PROJECT_ROOT / "assets" / "icons" / "logo (3).ico"


def canonical_logo_icon() -> QIcon:
    """Return the canonical NaChance icon from the repository assets."""
    return QIcon(str(APP_ICON_PATH)) if APP_ICON_PATH.exists() else QIcon()


def canonical_title_logo() -> QIcon:
    """Return the title-bar logo used by the legacy main UI."""
    return QIcon(str(TITLE_LOGO_PATH)) if TITLE_LOGO_PATH.exists() else canonical_logo_icon()


def number_from_text(value: str, default: float = 0.0) -> float:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return default


class QtWorkshopWindow(QMainWindow):
    """Separate Qt window for one Workshop, mirroring main's CTkToplevel host."""

    closed = Signal(str)
    activated = Signal(str)

    def __init__(self, workshop_id: str, title: str, content: QWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.workshop_id = workshop_id
        self.current_document = object()
        self.setWindowTitle(f"NaChance — {title}")
        self.setWindowIcon(canonical_logo_icon())
        self.resize(980, 760)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        shell = QWidget(self)
        shell_layout = QVBoxLayout(shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        header = QFrame()
        header.setObjectName("workshopHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(14, 8, 10, 8)
        title_label = QLabel(title)
        title_label.setObjectName("workshopTitle")
        header_layout.addWidget(title_label)
        header_layout.addStretch(1)
        # QMainWindow already exposes the native close button. Do not add a
        # second, simulated close control inside the Workshop header.
        shell_layout.addWidget(header)
        shell_layout.addWidget(content, 1)
        status = QLabel("Sẵn sàng")
        status.setObjectName("workshopStatus")
        shell_layout.addWidget(status)
        self.setCentralWidget(shell)
        self._preview_panel: QtSidePanelWindow | None = None
        self.setStyleSheet("")

    def apply_theme(self, stylesheet: str) -> None:
        self.setStyleSheet(stylesheet)
        for widget in self.findChildren(QWidget):
            widget.setStyleSheet(stylesheet)

    def receive_input(self, source_path: str) -> None:
        if not Path(source_path).is_file():
            raise FileNotFoundError(source_path)
        host = self.parent()
        receiver = getattr(host, "_receive_workshop_input_qt", None)
        if not callable(receiver):
            raise RuntimeError(f"Workshop {self.workshop_id} chưa có receiver handler.")
        receiver(self.workshop_id, source_path)

    def set_preview_panel(self, panel: "QtSidePanelWindow | None") -> None:
        self._preview_panel = panel
        if panel is not None:
            panel.set_owner_window(self)

    def _sync_preview_panel(self) -> None:
        if self._preview_panel is not None and self._preview_panel.isVisible():
            self._preview_panel.sync_to_owner()

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        self._sync_preview_panel()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_preview_panel()

    def closeEvent(self, event) -> None:
        if self._preview_panel is not None:
            self._preview_panel.close()
            self._preview_panel = None
        self.closed.emit(self.workshop_id)
        super().closeEvent(event)

    def focusInEvent(self, event) -> None:
        self.activated.emit(self.workshop_id)
        super().focusInEvent(event)


class QtSidePanelWindow(QMainWindow):
    """Preview panel owned and positioned relative to its Workshop window."""
    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._owner_window: QtWorkshopWindow | None = None
        self._owner_side = "right"
        self.setWindowTitle(f"NaChance — {title}")
        self.setWindowIcon(canonical_logo_icon())
        self.resize(420, 680)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.preview = QLabel("Chưa có preview")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setObjectName("sidePreview")
        self.preview_status = QLabel("Chưa có preview")
        self.preview_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_status.setObjectName("sidePreviewStatus")
        self.action_row = QHBoxLayout()
        body = QWidget(self)
        layout = QVBoxLayout(body)
        layout.addWidget(self.preview, 1)
        layout.addWidget(self.preview_status)
        layout.addLayout(self.action_row)
        self.setCentralWidget(body)
        self.setStyleSheet("")

    def apply_theme(self, stylesheet: str) -> None:
        self.setStyleSheet(stylesheet)
        for widget in self.findChildren(QWidget):
            widget.setStyleSheet(stylesheet)

    def set_owner_window(self, owner: QtWorkshopWindow) -> None:
        self._owner_window = owner
        self.setWindowTitle(f"NaChance — {owner.workshop_id} Preview")
        self.sync_to_owner()

    def sync_to_owner(self) -> None:
        owner = self._owner_window
        if owner is None:
            return
        screen = owner.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        owner_rect = owner.frameGeometry()
        panel_width = self.frameGeometry().width() or self.width()
        panel_height = self.frameGeometry().height() or self.height()
        right_x = owner_rect.right() + 1
        left_x = owner_rect.left() - panel_width - 1
        if right_x + panel_width <= available.right() + 1:
            x = right_x
            self._owner_side = "right"
        else:
            x = left_x
            self._owner_side = "left"
        x = max(available.left(), min(x, available.right() - panel_width + 1))
        y = max(available.top(), min(owner_rect.top(), available.bottom() - panel_height + 1))
        self.move(x, y)

    def set_status(self, text: str) -> None:
        self.preview_status.setText(text)

    def set_image(self, image_path: str) -> None:
        image = QImage(image_path)
        self.preview.setPixmap(QPixmap.fromImage(image).scaled(
            380, 570, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        ))

    def set_pil_image(self, canvas: Any) -> None:
        from PIL.ImageQt import ImageQt
        self.preview.setPixmap(QPixmap.fromImage(QImage(ImageQt(canvas))).scaled(
            380, 570, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        ))
