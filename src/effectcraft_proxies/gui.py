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


class Window(QWidget):
    def __init__(self, start_path: str | None = None):
        super().__init__()
        self.worker: Worker | None = None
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
        self.cancel = QPushButton("Cancel")
        self.cancel.setEnabled(False)
        self.cancel.clicked.connect(self._cancel)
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
            self.summary.setText(
                f"{len(clips)} clip(s) · {enabled} with a proxy · proxies go to "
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
        project = self.path.text().strip()
        if not project:
            QMessageBox.information(self, "EffectCraft Proxies", "Choose a project file first.")
            return
        if not os.path.exists(project):
            QMessageBox.warning(self, "EffectCraft Proxies", "That file does not exist.")
            return

        if effectcraft_running():
            answer = QMessageBox.warning(
                self,
                "EffectCraft looks open",
                "EffectCraft is running.\n\n"
                "The proxies are written into the project file, so an open editor "
                "could overwrite them when it saves.\n\n"
                "Close EffectCraft first. Continue anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return

        self.settings.setValue("last_project", project)
        self.settings.setValue("width", self.size.currentData())

        self.log.clear()
        self.append(f"Project: {project}")
        self.go.setEnabled(False)
        self.cancel.setEnabled(True)
        self.bar.setValue(0)
        self.status.setText("Starting…")

        self.worker = Worker(project, int(self.size.currentData()), self)
        self.worker.log_line.connect(self.append)
        self.worker.prog.connect(self._on_progress)
        self.worker.done.connect(self._on_done)
        self.worker.failed.connect(self._on_failed)
        self.worker.finished.connect(self._on_finished)
        self.worker.start()

    def _on_progress(self, pct: int, text: str) -> None:
        self.bar.setValue(pct)
        self.status.setText(text)

    def _on_done(self, result: core.Result) -> None:
        self.bar.setValue(100)
        self.open_folder_btn.setEnabled(True)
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

    def _on_failed(self, message: str) -> None:
        self.status.setText("Failed.")
        self.append("ERROR: " + message)
        QMessageBox.critical(self, "EffectCraft Proxies", message[:2000])

    def _on_finished(self) -> None:
        self.go.setEnabled(True)
        self.cancel.setEnabled(False)
        self.worker = None


def run_gui(start_path: str | None = None) -> int:
    app = QApplication.instance() or QApplication([])
    app.setApplicationName("EffectCraft Proxies")
    app.setOrganizationName("effectcraft-proxies")
    window = Window(start_path)
    window.show()
    return app.exec()
