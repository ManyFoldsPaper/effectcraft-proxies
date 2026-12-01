"""PyQt6 window for EffectCraft Proxies."""

from __future__ import annotations

import os
from pathlib import Path

from PyQt6.QtCore import QSettings, QThread, Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import core
from .platform_utils import effectcraft_running, open_folder

WIDTH_CHOICES = (
    ("480 px wide — fastest", 480),
    ("640 px wide — balanced", 640),
    ("960 px wide — sharpest", 960),
)


class Worker(QThread):
    log_line = pyqtSignal(str)
    prog = pyqtSignal(int, str)
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, project: str, width: int, parent=None):
        super().__init__(parent)
        self.project = project
        self.width = width
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        try:
            result = core.make_proxies(
                self.project,
                self.width,
                log=lambda s: self.log_line.emit(s),
                progress=lambda p, t: self.prog.emit(p, t),
                should_stop=lambda: self._stop,
            )
            self.done.emit(result)
        except core.ProxyError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # noqa: BLE001 - show it to the user
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class RemoveWorker(QThread):
    log_line = pyqtSignal(str)
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, project: str, delete_files: bool, detach: bool, parent=None):
        super().__init__(parent)
        self.project = project
        self.delete_files = delete_files
        self.detach = detach

    def run(self) -> None:
        try:
            result = core.remove_proxies(
                self.project,
                delete_files=self.delete_files,
                detach=self.detach,
                log=lambda s: self.log_line.emit(s),
            )
            self.done.emit(result)
        except core.ProxyError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # noqa: BLE001 - show it to the user
            self.failed.emit(f"{type(exc).__name__}: {exc}")


def human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{value:.1f} GB"


class Window(QWidget):
    def __init__(self, start_path: str | None = None):
        super().__init__()
        self.worker: Worker | RemoveWorker | None = None
        self.settings = QSettings("effectcraft-proxies", "effectcraft-proxies")
        self.setWindowTitle("EffectCraft Proxies")
        self.setAcceptDrops(True)
        self._build()

        saved_width = self.settings.value("width", 480, type=int)
        index = self.size.findData(saved_width)
        if index >= 0:
            self.size.setCurrentIndex(index)

        last = start_path or self.settings.value("last_project", "", type=str)
        if last:
            self.path.setText(last)
        self._update_summary()

        self.path.textChanged.connect(self._update_summary)

    # ------------------------------------------------------------------ ui

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 18, 18, 14)
        outer.setSpacing(10)

        title = QLabel("Preview proxies for an EffectCraft project")
        title_font = QFont()
        title_font.setPointSize(15)
        title_font.setBold(True)
        title.setFont(title_font)
        outer.addWidget(title)

        hint = QLabel("Pick a .ecproj (or drop it here). Existing proxies are reused.")
        hint.setStyleSheet("color: palette(mid);")
        outer.addWidget(hint)

        row = QHBoxLayout()
        self.path = QLineEdit()
        self.path.setPlaceholderText("Select your project.ecproj")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self.browse)
        row.addWidget(self.path, 1)
        row.addWidget(browse)
        outer.addLayout(row)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Proxy size:"))
        self.size = QComboBox()
        for label, width in WIDTH_CHOICES:
            self.size.addItem(label, width)
        row2.addWidget(self.size)
        row2.addStretch(1)
        self.go = QPushButton("Make proxies && enable")
        self.go.setDefault(True)
        self.go.clicked.connect(self.start)
        self.remove_btn = QPushButton("Remove proxies…")
        self.remove_btn.setToolTip("Turn proxies off, or delete them once the edit is finished.")
        self.remove_btn.clicked.connect(self.start_removal)
        self.cancel = QPushButton("Cancel")
        self.cancel.setEnabled(False)
        self.cancel.clicked.connect(self._cancel)
        row2.addWidget(self.remove_btn)
        row2.addWidget(self.cancel)
        row2.addWidget(self.go)
        outer.addLayout(row2)

        self.summary = QLabel("No project selected.")
        self.summary.setStyleSheet("color: palette(mid);")
        outer.addWidget(self.summary)

        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        outer.addWidget(self.bar)

        self.status = QLabel("Ready.")
        outer.addWidget(self.status)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(500)
        self.log.setMinimumHeight(160)
        outer.addWidget(self.log, 1)

        bottom = QHBoxLayout()
        self.open_folder_btn = QPushButton("Open proxies folder")
        self.open_folder_btn.setEnabled(False)
        self.open_folder_btn.clicked.connect(self._open_folder)
        note = QLabel("Before exporting: Render Settings → Proxy Use → Use No Proxies.")
        note.setStyleSheet("color: palette(mid);")
        bottom.addWidget(self.open_folder_btn)
        bottom.addStretch(1)
        bottom.addWidget(note)
        outer.addLayout(bottom)

        self.resize(700, 560)

    # --------------------------------------------------------------- actions

    def browse(self) -> None:
        start = str(Path.home() / "Desktop")
        current = self.path.text().strip()
        if current:
            start = str(Path(current).parent)
        chosen, _ = QFileDialog.getOpenFileName(
            self, "Choose an EffectCraft project", start,
            "EffectCraft project (*.ecproj);;All files (*)",
        )
        if chosen:
            self.path.setText(chosen)

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt naming
        for url in event.mimeData().urls():
            local = url.toLocalFile()
            if local.lower().endswith(".ecproj"):
                self.path.setText(local)
                break

    def _update_summary(self) -> None:
        path = self.path.text().strip()
        self.open_folder_btn.setEnabled(False)
        if not path or not os.path.exists(path):
            self.summary.setText("No project selected." if not path else "That file does not exist.")
            return
        try:
            project = core.read_project(Path(path))
            clips = core.footage_clips(project)
            enabled = core.count_enabled(project)
            linked = core.has_proxies(project)
            if linked > enabled:
                detail = f"{enabled} of {linked} proxy link(s) enabled"
            else:
                detail = f"{linked} with a proxy"
            self.summary.setText(
                f"{len(clips)} clip(s) · {detail} · proxies go to "
                f"{core.proxy_dir_for(Path(path))}"
            )
        except core.ProxyError as exc:
            self.summary.setText(str(exc))

    def _cancel(self) -> None:
        if self.worker:
            self.worker.stop()
            self.status.setText("Stopping after the current clip…")

    def _open_folder(self) -> None:
        path = self.path.text().strip()
        if path:
            open_folder(core.proxy_dir_for(Path(path)))

    def append(self, text: str) -> None:
        self.log.appendPlainText(text)
        bar = self.log.verticalScrollBar()
        bar.setValue(bar.maximum())

    def start(self) -> None:
        project = self._ready()
        if not project:
            return

        self.settings.setValue("last_project", project)
        self.settings.setValue("width", self.size.currentData())

        self.log.clear()
        self.append(f"Project: {project}")
        self._busy(True)
        self.bar.setValue(0)
        self.status.setText("Starting…")

        self.worker = Worker(project, int(self.size.currentData()), self)
        self.worker.log_line.connect(self.append)
        self.worker.prog.connect(self._on_progress)
        self.worker.done.connect(self._on_done)
        self.worker.failed.connect(self._on_failed)
        self.worker.finished.connect(self._on_finished)
        self.worker.start()

    def start_removal(self) -> None:
        project = self._ready()
        if not project:
            return
        try:
            linked = core.has_proxies(core.read_project(Path(project)))
        except core.ProxyError as exc:
            QMessageBox.critical(self, "EffectCraft Proxies", str(exc))
            return
        if linked == 0:
            QMessageBox.information(
                self, "EffectCraft Proxies",
                "This project has no proxies to remove.",
            )
            return

        box = QMessageBox(self)
        box.setWindowTitle("Remove proxies")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(
            f"This project has {linked} proxy link(s).\n\n"
            "What should happen before you finish editing?"
        )
        off_btn = box.addButton("Turn off (keep files)", QMessageBox.ButtonRole.AcceptRole)
        delete_btn = box.addButton("Turn off + delete files", QMessageBox.ButtonRole.DestructiveRole)
        detach_btn = box.addButton("Remove links entirely", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(off_btn)
        box.exec()
        clicked = box.clickedButton()

        if clicked is off_btn:
            delete_files, detach = False, False
        elif clicked is delete_btn:
            delete_files, detach = True, False
        elif clicked is detach_btn:
            delete_files, detach = True, True
        else:
            return

        if delete_files:
            answer = QMessageBox.warning(
                self, "Delete proxy files?",
                "The proxy files will be deleted from the proxies folder.\n\n"
                "Your original footage is never touched, and you can rebuild "
                "the proxies later with one click.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Yes,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return

        self.settings.setValue("last_project", project)
        self.log.clear()
        self.append(f"Project: {project}")
        self._busy(True)
        self.bar.setRange(0, 0)
        self.status.setText("Removing proxies…")

        self.worker = RemoveWorker(project, delete_files, detach, self)
        self.worker.log_line.connect(self.append)
        self.worker.done.connect(self._on_done)
        self.worker.failed.connect(self._on_failed)
        self.worker.finished.connect(self._on_finished)
        self.worker.start()

    def _ready(self) -> str | None:
        """Validate the selected project; ask before writing while the app is open."""
        project = self.path.text().strip()
        if not project:
            QMessageBox.information(self, "EffectCraft Proxies", "Choose a project file first.")
            return None
        if not os.path.exists(project):
            QMessageBox.warning(self, "EffectCraft Proxies", "That file does not exist.")
            return None

        if effectcraft_running():
            answer = QMessageBox.warning(
                self,
                "EffectCraft looks open",
                "EffectCraft is running.\n\n"
                "The project file is edited directly, so an open editor could "
                "overwrite the change when it saves.\n\n"
                "Close EffectCraft first. Continue anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return None
        return project

    def _busy(self, busy: bool) -> None:
        self.go.setEnabled(not busy)
        self.remove_btn.setEnabled(not busy)
        self.cancel.setEnabled(busy)
        if not busy:
            self.bar.setRange(0, 100)

    def _on_progress(self, pct: int, text: str) -> None:
        self.bar.setValue(pct)
        self.status.setText(text)

    def _on_done(self, result) -> None:
        self.bar.setRange(0, 100)
        self.bar.setValue(100)
        self.open_folder_btn.setEnabled(True)
        if isinstance(result, core.RemovalResult):
            if result.files_deleted:
                line = (f"Proxies turned off for {result.clips} clip(s); "
                        f"deleted {result.files_deleted} file(s) "
                        f"({human_size(result.bytes_freed)} freed).")
            else:
                line = f"Proxies turned off for {result.clips} clip(s)."
            self.status.setText("Done — " + line)
            self.append("Done.")
            QMessageBox.information(
                self, "EffectCraft Proxies",
                line + "\n\n"
                "The project now plays from the original footage. Remember to "
                "export at full resolution.",
            )
            self._update_summary()
            return

        parts = [f"{result.enabled} clip(s) proxied"]
        if result.reused:
            parts.append(f"{result.reused} already up to date")
        if result.missing_sources:
            parts.append(f"{len(result.missing_sources)} source file(s) missing")
        if result.missing_proxies:
            parts.append(f"{len(result.missing_proxies)} without a proxy")
        self.status.setText("Done — " + ", ".join(parts) + ".")
        self.append("Done.")
        QMessageBox.information(
            self, "EffectCraft Proxies",
            f"Proxies are enabled for {result.enabled} clip(s).\n\n"
            "Open the project in EffectCraft and press Space.",
        )
        self._update_summary()

    def _on_failed(self, message: str) -> None:
        self.bar.setRange(0, 100)
        self.status.setText("Failed.")
        self.append("ERROR: " + message)
        QMessageBox.critical(self, "EffectCraft Proxies", message[:2000])

    def _on_finished(self) -> None:
        self._busy(False)
        self.worker = None


def run_gui(start_path: str | None = None) -> int:
    app = QApplication.instance() or QApplication([])
    app.setApplicationName("EffectCraft Proxies")
    app.setOrganizationName("effectcraft-proxies")
    window = Window(start_path)
    window.show()
    return app.exec()
