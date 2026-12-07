"""Modern, studio-grade PyQt6 Windows Desktop GUI for HyperFetch DM."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QRectF, Qt, QThread, QTime, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPen
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QStyle,
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from bridge import BridgeServer
from engine import (
    DownloadEngine,
    DownloadTask,
    ProbeResult,
    compute_file_hashes,
    expand_batch_pattern,
    probe_url,
)
from torrent_engine import TorrentEngine, TorrentTask

STYLESHEET = """
QMainWindow, QDialog {
    background-color: #0b1120;
    color: #e2e8f0;
    font-family: "Segoe UI", sans-serif;
    font-size: 13px;
}
QFrame#headerBar {
    background-color: #111827;
    border-bottom: 1px solid #1e293b;
}
QFrame#toolbarBar {
    background-color: #0f172a;
    border-bottom: 1px solid #1e293b;
}
QFrame#sidebarCard {
    background-color: #111827;
    border: 1px solid #1e293b;
    border-radius: 10px;
}
QFrame#tableCard, QFrame#inspectorCard {
    background-color: #111827;
    border: 1px solid #1e293b;
    border-radius: 10px;
}
QLabel#sectionHeader {
    color: #64748b;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.8px;
    padding: 8px 12px 2px 12px;
}
QListWidget {
    background-color: transparent;
    border: none;
    padding: 4px 6px;
    outline: none;
}
QListWidget::item {
    padding: 6px 10px;
    margin: 1px 0px;
    border-radius: 6px;
    color: #94a3b8;
    font-weight: 500;
}
QListWidget::item:hover {
    background-color: rgba(148, 163, 184, 0.08);
    color: #e2e8f0;
}
QListWidget::item:selected {
    background-color: rgba(59, 130, 246, 0.18);
    color: #60a5fa;
    font-weight: 600;
    border-left: 3px solid #3b82f6;
}
QTableWidget {
    background-color: transparent;
    alternate-background-color: rgba(30, 41, 59, 0.35);
    border: none;
    gridline-color: #1e293b;
    selection-background-color: rgba(59, 130, 246, 0.22);
    selection-color: #f8fafc;
    color: #e2e8f0;
    outline: none;
}
QTableWidget::item {
    padding: 6px 10px;
    border-bottom: 1px solid #1e293b;
}
QHeaderView::section {
    background-color: #0f172a;
    color: #94a3b8;
    border: none;
    border-bottom: 1px solid #1e293b;
    padding: 10px 10px;
    font-size: 12px;
    font-weight: 600;
}
QLineEdit, QSpinBox, QComboBox, QPlainTextEdit {
    background-color: #0b1120;
    color: #f8fafc;
    border: 1px solid #334155;
    border-radius: 7px;
    padding: 7px 10px;
}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {
    border-color: #3b82f6;
}
QPushButton {
    background-color: #2563eb;
    color: #ffffff;
    border: none;
    border-radius: 7px;
    padding: 7px 14px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #3b82f6;
}
QPushButton:pressed {
    background-color: #1d4ed8;
}
QPushButton#toolBtn {
    background-color: #1e293b;
    color: #e2e8f0;
    border: 1px solid #334155;
    padding: 6px 12px;
    font-weight: 500;
}
QPushButton#toolBtn:hover {
    background-color: #334155;
    border-color: #475569;
}
QPushButton#toolBtn:checked {
    background-color: rgba(16, 185, 129, 0.2);
    border-color: #10b981;
    color: #34d399;
}
QPushButton#dangerBtn {
    background-color: #1e293b;
    color: #fca5a5;
    border: 1px solid #334155;
    padding: 6px 12px;
    font-weight: 500;
}
QPushButton#dangerBtn:hover {
    background-color: rgba(239, 68, 68, 0.2);
    border-color: #ef4444;
    color: #fecaca;
}
QPushButton#secondary {
    background-color: #1e293b;
    color: #e2e8f0;
    border: 1px solid #334155;
}
QPushButton#secondary:hover {
    background-color: #334155;
}
QProgressBar {
    background-color: #0b1120;
    border: 1px solid #334155;
    border-radius: 5px;
    text-align: center;
    color: #f8fafc;
    font-size: 11px;
    font-weight: 600;
}
QProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #2563eb, stop:1 #38bdf8);
    border-radius: 4px;
}
QMenu {
    background-color: #111827;
    color: #f1f5f9;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 4px;
}
QMenu::item {
    padding: 6px 18px;
    border-radius: 4px;
}
QMenu::item:selected {
    background-color: #2563eb;
}
QStatusBar {
    background-color: #111827;
    color: #94a3b8;
    border-top: 1px solid #1e293b;
    font-size: 12px;
}
QScrollBar:vertical {
    background: #0b1120;
    width: 8px;
    border-radius: 4px;
}
QScrollBar::handle:vertical {
    background: #334155;
    min-height: 24px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover {
    background: #475569;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
"""

EXT_CATEGORIES = {
    "Programs": {".exe", ".msi", ".msix", ".bat", ".cmd"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz", ".xz", ".iso"},
    "Video & Audio": {".mp4", ".mkv", ".avi", ".mov", ".webm", ".mp3", ".flac", ".wav"},
    "Documents": {".pdf", ".docx", ".xlsx", ".pptx", ".txt", ".csv", ".md"},
}

SPEED_PRESETS = [
    ("Unlimited", 0),
    ("512 KB/s", 512 * 1024),
    ("1 MB/s", 1024 * 1024),
    ("2 MB/s", 2 * 1024 * 1024),
    ("5 MB/s", 5 * 1024 * 1024),
    ("10 MB/s", 10 * 1024 * 1024),
]

SIDEBAR_ITEMS = [
    ("All Downloads", None),
    ("Downloading", None),
    ("Queued", None),
    ("Completed", None),
    ("Paused", None),
    ("Torrents", None),
    ("Seeding", None),
    ("Programs", None),
    ("Archives", None),
    ("Video & Audio", None),
    ("Documents", None),
]


def format_size(num_bytes: int) -> str:
    if num_bytes <= 0:
        return "Unknown"
    units = ["B", "KB", "MB", "GB", "TB"]
    val = float(num_bytes)
    for u in units:
        if val < 1024.0 or u == units[-1]:
            return f"{val:.2f} {u}" if u != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{num_bytes} B"


def format_speed(bps: float) -> str:
    if bps <= 0:
        return "—"
    return f"{format_size(int(bps))}/s"


def format_eta(seconds: Optional[float]) -> str:
    if seconds is None or seconds < 0:
        return "—"
    s = int(seconds)
    if s < 60:
        return f"{s}s"
    m, s = divmod(s, 60)
    if m < 60:
        return f"{m}m {s}s"
    h, m = divmod(m, 60)
    return f"{h}h {m}m"


class ProbeWorker(QThread):
    finished_probe = pyqtSignal(object)
    failed_probe = pyqtSignal(str)

    def __init__(self, url: str, headers: Optional[dict[str, str]] = None) -> None:
        super().__init__()
        self.url = url
        self.headers = headers

    def run(self) -> None:
        try:
            res = probe_url(self.url, custom_headers=self.headers)
            self.finished_probe.emit(res)
        except Exception as exc:
            self.failed_probe.emit(str(exc))


class SegmentVisualizer(QWidget):
    """IDM-style multi-segment progress bar & qBittorrent-style piece map strip."""

    def __init__(self) -> None:
        super().__init__()
        self.task: Optional[DownloadTask | TorrentTask] = None
        self.setMinimumHeight(40)
        self.setMaximumHeight(44)

    def set_task(self, task: Optional[DownloadTask | TorrentTask]) -> None:
        self.task = task
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)

        painter.setPen(QPen(QColor("#1e293b"), 1))
        painter.setBrush(QColor("#0b1120"))
        painter.drawRoundedRect(QRectF(rect), 7, 7)

        if isinstance(self.task, TorrentTask):
            pieces = self.task.pieces
            if not pieces:
                painter.setPen(QColor("#64748b"))
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "Waiting for torrent metadata / piece map...")
                return
            inner = rect.adjusted(4, 4, -4, -4)
            n = len(pieces)
            gap = 2
            pw = max(2.0, (inner.width() - gap * (n - 1)) / n)
            for i, have in enumerate(pieces):
                x = inner.left() + i * (pw + gap)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#10b981") if have else QColor("#1e293b"))
                painter.drawRoundedRect(QRectF(x, inner.top(), pw, inner.height()), 2, 2)
            return

        if not self.task or not self.task.segments:
            painter.setPen(QColor("#64748b"))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "Select a download to inspect live parallel segments")
            return

        segs = self.task.segments
        n = len(segs)
        inner = rect.adjusted(4, 4, -4, -4)
        gap = 4
        seg_w = max(5.0, (inner.width() - gap * (n - 1)) / n)

        for i, seg in enumerate(segs):
            x = inner.left() + i * (seg_w + gap)
            w = seg_w
            h = inner.height()
            y = inner.top()

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#1e293b"))
            painter.drawRoundedRect(QRectF(x, y, w, h), 4, 4)

            if self.task.status == "completed" or seg.status == "done":
                frac = 1.0
                color = QColor("#10b981")
            elif seg.total > 0:
                frac = min(1.0, seg.downloaded / seg.total)
                color = QColor("#ef4444") if seg.status == "error" else QColor("#3b82f6")
            else:
                frac = 0.5 if seg.status == "downloading" else 0.0
                color = QColor("#3b82f6")

            fill_w = w * frac
            if fill_w > 0:
                painter.setBrush(color)
                painter.drawRoundedRect(QRectF(x, y, fill_w, h), 4, 4)

            if seg_w >= 22:
                painter.setPen(QColor("#f8fafc"))
                painter.drawText(QRectF(x, y, w, h), Qt.AlignmentFlag.AlignCenter, f"S{i + 1}")


class AddDownloadDialog(QDialog):
    """Dialog to add, probe, and configure headers for a new URL."""

    def __init__(self, parent: QWidget, default_dir: str, default_conns: int, initial_url: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle("Add New Download")
        self.setMinimumWidth(560)
        self.probe_result: Optional[ProbeResult] = None
        self._worker: Optional[ProbeWorker] = None

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        form = QFormLayout()
        form.setSpacing(10)

        url_row = QHBoxLayout()
        self.url_edit = QLineEdit(initial_url)
        self.url_edit.setPlaceholderText("https://example.com/file.zip")
        self.probe_btn = QPushButton("Probe URL")
        self.probe_btn.setObjectName("secondary")
        self.probe_btn.clicked.connect(self.start_probe)
        url_row.addWidget(self.url_edit)
        url_row.addWidget(self.probe_btn)
        form.addRow("URL:", url_row)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Auto-detected from server")
        form.addRow("Save As:", self.name_edit)

        dir_row = QHBoxLayout()
        self.dir_edit = QLineEdit(default_dir)
        browse_btn = QPushButton("Browse...")
        browse_btn.setObjectName("secondary")
        browse_btn.clicked.connect(self.browse_dir)
        dir_row.addWidget(self.dir_edit)
        dir_row.addWidget(browse_btn)
        form.addRow("Save Folder:", dir_row)

        self.conns_spin = QSpinBox()
        self.conns_spin.setRange(1, 16)
        self.conns_spin.setValue(default_conns)
        form.addRow("Connections:", self.conns_spin)

        self.referer_edit = QLineEdit()
        self.referer_edit.setPlaceholderText("Optional Referer URL")
        form.addRow("Referer:", self.referer_edit)

        self.cookie_edit = QLineEdit()
        self.cookie_edit.setPlaceholderText("Optional Cookie header")
        form.addRow("Cookie:", self.cookie_edit)

        self.info_label = QLabel("Tip: Click 'Probe URL' to check file size and resume support.")
        self.info_label.setStyleSheet("color: #94a3b8;")
        layout.addLayout(form)
        layout.addWidget(self.info_label)

        self.start_now_chk = QCheckBox("Start download immediately")
        self.start_now_chk.setChecked(True)
        layout.addWidget(self.start_now_chk)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        if initial_url:
            self.start_probe()

    def custom_headers(self) -> dict[str, str]:
        hdrs: dict[str, str] = {}
        if ref := self.referer_edit.text().strip():
            hdrs["Referer"] = ref
        if c := self.cookie_edit.text().strip():
            hdrs["Cookie"] = c
        return hdrs

    def browse_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Select Download Folder", self.dir_edit.text())
        if chosen:
            self.dir_edit.setText(chosen)

    def start_probe(self) -> None:
        url = self.url_edit.text().strip()
        if not url.startswith(("http://", "https://")):
            self.info_label.setText("Enter a valid http:// or https:// URL.")
            return
        self.probe_btn.setEnabled(False)
        self.info_label.setText("Probing server headers...")
        self._worker = ProbeWorker(url, self.custom_headers())
        self._worker.finished_probe.connect(self._on_probe_ok)
        self._worker.failed_probe.connect(self._on_probe_err)
        self._worker.start()

    def _on_probe_ok(self, res: ProbeResult) -> None:
        self.probe_btn.setEnabled(True)
        self.probe_result = res
        if not self.name_edit.text().strip():
            self.name_edit.setText(res.filename)
        resume_txt = "Yes (Multi-Segment + Work-Stealing)" if res.supports_range else "No (Single Stream)"
        self.info_label.setText(f"Size: {format_size(res.total_size)}  |  Resume: {resume_txt}")

    def _on_probe_err(self, err: str) -> None:
        self.probe_btn.setEnabled(True)
        self.info_label.setText(f"Probe warning: {err}")


class BatchDownloadDialog(QDialog):
    """IDM-style Batch URL & wildcard range importer."""

    def __init__(self, parent: QWidget, default_dir: str, default_conns: int) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Batch Downloads")
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        hint = QLabel(
            "Paste multiple URLs (one per line) or use numeric ranges like:\n"
            "https://example.com/archive.part[01-10].rar"
        )
        hint.setStyleSheet("color: #94a3b8;")
        layout.addWidget(hint)

        self.urls_edit = QPlainTextEdit()
        self.urls_edit.setMinimumHeight(160)
        self.urls_edit.textChanged.connect(self._update_count)
        layout.addWidget(self.urls_edit)

        self.count_label = QLabel("0 valid URL(s) detected")
        self.count_label.setStyleSheet("color: #60a5fa; font-weight: 600;")
        layout.addWidget(self.count_label)

        form = QFormLayout()
        dir_row = QHBoxLayout()
        self.dir_edit = QLineEdit(default_dir)
        browse_btn = QPushButton("Browse...")
        browse_btn.setObjectName("secondary")
        browse_btn.clicked.connect(self._browse)
        dir_row.addWidget(self.dir_edit)
        dir_row.addWidget(browse_btn)
        form.addRow("Save Folder:", dir_row)

        self.conns_spin = QSpinBox()
        self.conns_spin.setRange(1, 16)
        self.conns_spin.setValue(default_conns)
        form.addRow("Connections:", self.conns_spin)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _browse(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Select Folder", self.dir_edit.text())
        if chosen:
            self.dir_edit.setText(chosen)

    def _update_count(self) -> None:
        urls = self.expanded_urls()
        self.count_label.setText(f"{len(urls)} valid URL(s) detected")

    def expanded_urls(self) -> list[str]:
        return expand_batch_pattern(self.urls_edit.toPlainText())


class ChecksumDialog(QDialog):
    """Verify MD5 / SHA-256 integrity of a completed download."""

    def __init__(self, parent: QWidget, task: DownloadTask) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Verify Checksum — {task.filename}")
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)

        md5_hex, sha_hex = compute_file_hashes(task.dest_path)
        self.actual_hashes = {md5_hex.lower(), sha_hex.lower()}

        form = QFormLayout()
        sha_box = QLineEdit(sha_hex)
        sha_box.setReadOnly(True)
        md5_box = QLineEdit(md5_hex)
        md5_box.setReadOnly(True)
        self.expected_edit = QLineEdit()
        self.expected_edit.setPlaceholderText("Paste expected SHA-256 or MD5 hash to compare...")
        self.expected_edit.textChanged.connect(self._compare)

        form.addRow("SHA-256:", sha_box)
        form.addRow("MD5:", md5_box)
        form.addRow("Expected:", self.expected_edit)
        layout.addLayout(form)

        self.match_label = QLabel("Paste a hash above to verify integrity.")
        self.match_label.setStyleSheet("color: #94a3b8; font-weight: 600;")
        layout.addWidget(self.match_label)

        close_btn = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close_btn.rejected.connect(self.reject)
        layout.addWidget(close_btn)

    def _compare(self, txt: str) -> None:
        clean = txt.strip().lower()
        if not clean:
            self.match_label.setText("Paste a hash above to verify integrity.")
            self.match_label.setStyleSheet("color: #94a3b8; font-weight: 600;")
        elif clean in self.actual_hashes:
            self.match_label.setText("MATCH — File integrity verified.")
            self.match_label.setStyleSheet("color: #34d399; font-weight: 700;")
        else:
            self.match_label.setText("MISMATCH — Hash does not match.")
            self.match_label.setStyleSheet("color: #f87171; font-weight: 700;")


class SchedulerDialog(QDialog):
    """Time-of-day queue scheduler & post-completion power actions."""

    def __init__(
        self,
        parent: QWidget,
        start_enabled: bool,
        start_time: QTime,
        stop_enabled: bool,
        stop_time: QTime,
        on_complete_action: str,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Download Scheduler")
        self.setMinimumWidth(400)
        layout = QFormLayout(self)
        layout.setSpacing(10)

        self.start_chk = QCheckBox("Start queued downloads at:")
        self.start_chk.setChecked(start_enabled)
        self.start_time = QTimeEdit(start_time)
        self.start_time.setDisplayFormat("HH:mm")
        layout.addRow(self.start_chk, self.start_time)

        self.stop_chk = QCheckBox("Pause all downloads at:")
        self.stop_chk.setChecked(stop_enabled)
        self.stop_time = QTimeEdit(stop_time)
        self.stop_time.setDisplayFormat("HH:mm")
        layout.addRow(self.stop_chk, self.stop_time)

        self.action_combo = QComboBox()
        self.action_combo.addItems(
            ["Do Nothing", "Exit HyperFetch DM", "Sleep Windows", "Shutdown Windows (60s)"]
        )
        idx = self.action_combo.findText(on_complete_action)
        if idx >= 0:
            self.action_combo.setCurrentIndex(idx)
        layout.addRow("When all finish:", self.action_combo)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)


class MagnetMetadataWorker(QThread):
    """Background worker to fetch magnet file list in upload_mode."""

    loaded = pyqtSignal(str, int, list)  # name, total_raw_files, [(idx, path, size)]
    failed = pyqtSignal(str)

    def __init__(self, torrent_engine: TorrentEngine, magnet_uri: str) -> None:
        super().__init__()
        self.torrent_engine = torrent_engine
        self.magnet_uri = magnet_uri
        self.cancel_ev = __import__("threading").Event()

    def run(self) -> None:
        try:
            name, raw_count, rows = self.torrent_engine.fetch_magnet_metadata(
                self.magnet_uri, timeout=25.0, cancel_ev=self.cancel_ev
            )
            if not self.cancel_ev.is_set():
                self.loaded.emit(name, raw_count, rows)
        except Exception as exc:
            if not self.cancel_ev.is_set():
                self.failed.emit(str(exc))


class AddTorrentDialog(QDialog):
    """Dialog to add a Magnet URI or .torrent file with qBittorrent-style file picker."""

    def __init__(
        self,
        parent: QWidget,
        default_dir: str,
        initial_source: str = "",
        torrent_engine: Optional[TorrentEngine] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Torrent / Magnet")
        self.resize(680, 540)
        self.torrent_engine = torrent_engine
        self._meta_worker: Optional[MagnetMetadataWorker] = None
        self._total_files_in_torrent = 0
        self._file_rows: list[tuple[int, int, QCheckBox]] = []  # (raw_index, size, checkbox)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        form = QFormLayout()
        form.setSpacing(10)

        src_row = QHBoxLayout()
        self.src_edit = QLineEdit(initial_source)
        self.src_edit.setPlaceholderText("magnet:?xt=urn:btih:... or path to .torrent file")
        self.src_edit.textChanged.connect(self._load_torrent_preview)
        browse_t = QPushButton("Browse .torrent")
        browse_t.setObjectName("secondary")
        browse_t.clicked.connect(self._browse_torrent)
        src_row.addWidget(self.src_edit)
        src_row.addWidget(browse_t)
        form.addRow("Magnet / File:", src_row)

        dir_row = QHBoxLayout()
        self.dir_edit = QLineEdit(default_dir)
        browse_d = QPushButton("Browse...")
        browse_d.setObjectName("secondary")
        browse_d.clicked.connect(self._browse_dir)
        dir_row.addWidget(self.dir_edit)
        dir_row.addWidget(browse_d)
        form.addRow("Save Folder:", dir_row)
        layout.addLayout(form)

        # File selection section
        hdr_row = QHBoxLayout()
        self.files_lbl = QLabel("Files (select a .torrent file to pick files, or right-click magnet after adding):")
        self.files_lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")
        self.btn_all = QPushButton("Select All")
        self.btn_all.setObjectName("secondary")
        self.btn_all.clicked.connect(lambda: self._set_all_checked(True))
        self.btn_none = QPushButton("Deselect All")
        self.btn_none.setObjectName("secondary")
        self.btn_none.clicked.connect(lambda: self._set_all_checked(False))
        hdr_row.addWidget(self.files_lbl, 1)
        hdr_row.addWidget(self.btn_all)
        hdr_row.addWidget(self.btn_none)
        layout.addLayout(hdr_row)

        self.files_table = QTableWidget(0, 3)
        self.files_table.setHorizontalHeaderLabels(["Get", "File Name", "Size"])
        self.files_table.verticalHeader().setVisible(False)
        self.files_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.files_table.setWordWrap(False)
        fhdr = self.files_table.horizontalHeader()
        fhdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        fhdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        fhdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.files_table.setColumnWidth(0, 44)
        self.files_table.setColumnWidth(2, 95)
        layout.addWidget(self.files_table, 1)

        self.seq_chk = QCheckBox("Sequential download (stream while downloading)")
        self.flp_chk = QCheckBox("Download first and last pieces first")
        self.paused_chk = QCheckBox("Add in paused state")
        layout.addWidget(self.seq_chk)
        layout.addWidget(self.flp_chk)
        layout.addWidget(self.paused_chk)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        if initial_source:
            self._load_torrent_preview()

    def _browse_torrent(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self, "Select Torrent File", "", "Torrent Files (*.torrent);;All Files (*)"
        )
        if chosen:
            self.src_edit.setText(chosen)

    def _browse_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Select Download Folder", self.dir_edit.text())
        if chosen:
            self.dir_edit.setText(chosen)

    def _set_all_checked(self, state: bool) -> None:
        for _, _, chk in self._file_rows:
            chk.setChecked(state)
        self._update_selected_summary()

    def _update_selected_summary(self) -> None:
        if not self._file_rows:
            return
        sel_bytes = sum(sz for _, sz, chk in self._file_rows if chk.isChecked())
        tot_bytes = sum(sz for _, sz, _ in self._file_rows)
        sel_cnt = sum(1 for _, _, chk in self._file_rows if chk.isChecked())
        self.files_lbl.setText(
            f"Selected {sel_cnt}/{len(self._file_rows)} file(s)  —  {format_size(sel_bytes)} / {format_size(tot_bytes)}"
        )

    def _populate_file_rows(self, total_raw_files: int, rows: list[tuple[int, str, int]]) -> None:
        self.files_table.setRowCount(0)
        self._file_rows.clear()
        self._total_files_in_torrent = total_raw_files
        for idx, path, fsize in rows:
            r = self.files_table.rowCount()
            self.files_table.insertRow(r)
            chk = QCheckBox()
            chk.setChecked(True)
            chk.stateChanged.connect(lambda _: self._update_selected_summary())
            wrap = QWidget()
            wl = QHBoxLayout(wrap)
            wl.setContentsMargins(0, 0, 0, 0)
            wl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            wl.addWidget(chk)
            self.files_table.setCellWidget(r, 0, wrap)
            self.files_table.setItem(r, 1, QTableWidgetItem(path))
            self.files_table.setItem(r, 2, QTableWidgetItem(format_size(fsize)))
            self._file_rows.append((idx, fsize, chk))
        self._update_selected_summary()

    def _stop_meta_worker(self) -> None:
        if self._meta_worker is not None:
            self._meta_worker.cancel_ev.set()
            self._meta_worker = None

    def _load_torrent_preview(self) -> None:
        self._stop_meta_worker()
        src = self.src_edit.text().strip()
        self.files_table.setRowCount(0)
        self._file_rows.clear()
        self._total_files_in_torrent = 0
        if not src:
            self.files_lbl.setText("Paste a magnet:? link or select a .torrent file to list files.")
            return
        if src.lower().startswith("magnet:?"):
            if self.torrent_engine is None:
                self.files_lbl.setText("Magnet link ready.")
                return
            self.files_lbl.setText("Fetching magnet metadata from DHT / trackers (like qBittorrent)...")
            w = MagnetMetadataWorker(self.torrent_engine, src)
            w.loaded.connect(lambda _name, raw_cnt, rows: self._populate_file_rows(raw_cnt, rows))
            w.failed.connect(lambda err: self.files_lbl.setText(f"Metadata pending ({err}) — you can still click OK."))
            self._meta_worker = w
            w.start()
            return
        tp = Path(src)
        if not (tp.exists() and tp.is_file()):
            return
        try:
            import libtorrent as lt

            ti = lt.torrent_info(str(tp))
            fs = ti.files()
            rows = [
                (i, fs.file_path(i), fs.file_size(i))
                for i in range(fs.num_files())
                if not (fs.file_flags(i) & lt.file_storage.flag_pad_file)
            ]
            self._populate_file_rows(fs.num_files(), rows)
        except Exception as exc:
            self.files_lbl.setText(f"Could not read .torrent metadata: {exc}")

    def closeEvent(self, event) -> None:  # noqa: N802
        self._stop_meta_worker()
        super().closeEvent(event)

    def reject(self) -> None:
        self._stop_meta_worker()
        super().reject()

    def accept(self) -> None:
        self._stop_meta_worker()
        super().accept()

    def file_priorities(self) -> Optional[list[int]]:
        if not self._file_rows or self._total_files_in_torrent <= 0:
            return None
        prios = [4] * self._total_files_in_torrent
        for raw_idx, _, chk in self._file_rows:
            prios[raw_idx] = 4 if chk.isChecked() else 0
        return prios


class TorrentFilesDialog(QDialog):
    """Select which files inside a torrent to download and set their priority."""

    PRIO_MAP = [("Skip (Do not download)", 0), ("Normal", 4), ("High", 7)]

    def __init__(self, parent: QWidget, engine: TorrentEngine, task: TorrentTask) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Torrent Files — {task.name}")
        self.resize(680, 420)
        self.engine = engine
        self.task = task

        layout = QVBoxLayout(self)
        self.table = QTableWidget(len(task.files), 4)
        self.table.setHorizontalHeaderLabels(["File", "Size", "Progress", "Priority"])
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col, w in [(1, 95), (2, 85), (3, 180)]:
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(col, w)

        for r, f in enumerate(task.files):
            self.table.setItem(r, 0, QTableWidgetItem(f.path))
            self.table.setItem(r, 1, QTableWidgetItem(format_size(f.size)))
            self.table.setItem(r, 2, QTableWidgetItem(f"{f.progress:.1f}%"))
            combo = QComboBox()
            for label, _ in self.PRIO_MAP:
                combo.addItem(label)
            cur_idx = 0 if f.priority == 0 else (2 if f.priority >= 7 else 1)
            combo.setCurrentIndex(cur_idx)
            combo.currentIndexChanged.connect(
                lambda idx, file_idx=f.index: self.engine.set_file_priority(
                    self.task.id, file_idx, self.PRIO_MAP[idx][1]
                )
            )
            self.table.setCellWidget(r, 3, combo)

        layout.addWidget(self.table)
        close_btn = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close_btn.rejected.connect(self.reject)
        layout.addWidget(close_btn)


class SettingsDialog(QDialog):
    """Application settings dialog."""

    def __init__(self, parent: QWidget, default_dir: str, default_conns: int, max_active: int) -> None:
        super().__init__(parent)
        self.setWindowTitle("HyperFetch DM Settings")
        self.setMinimumWidth(460)
        layout = QFormLayout(self)
        layout.setSpacing(10)

        dir_row = QHBoxLayout()
        self.dir_edit = QLineEdit(default_dir)
        browse_btn = QPushButton("Browse...")
        browse_btn.setObjectName("secondary")
        browse_btn.clicked.connect(self._browse)
        dir_row.addWidget(self.dir_edit)
        dir_row.addWidget(browse_btn)
        layout.addRow("Default Folder:", dir_row)

        self.conns_spin = QSpinBox()
        self.conns_spin.setRange(1, 16)
        self.conns_spin.setValue(default_conns)
        layout.addRow("Default Connections:", self.conns_spin)

        self.queue_spin = QSpinBox()
        self.queue_spin.setRange(1, 10)
        self.queue_spin.setValue(max_active)
        layout.addRow("Max Concurrent Downloads:", self.queue_spin)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def _browse(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Default Download Folder", self.dir_edit.text())
        if chosen:
            self.dir_edit.setText(chosen)


class MainWindow(QMainWindow):
    """Main HyperFetch DM window."""

    task_updated_signal = pyqtSignal(str)
    torrent_updated_signal = pyqtSignal(str)
    bridge_download_signal = pyqtSignal(dict)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("HyperFetch DM — Powerhouse Download Manager")
        self.resize(1220, 740)
        icon_file = Path(__file__).resolve().parent / "assets" / "hyperfetch.ico"
        if icon_file.exists():
            self.setWindowIcon(QIcon(str(icon_file)))

        self.default_dir = str(Path.home() / "Downloads")
        self.default_conns = 8
        self._last_clipboard = ""
        self._row_by_id: dict[str, int] = {}
        self._notified_done: set[str] = set()
        self._current_category = "All Downloads"

        # Scheduler state
        self._sched_start_enabled = False
        self._sched_start_time = QTime(2, 0)
        self._sched_stop_enabled = False
        self._sched_stop_time = QTime(7, 0)
        self._sched_complete_action = "Do Nothing"
        self._sched_last_tick_min = ""
        self._had_active_downloads = False

        self.engine = DownloadEngine(on_update=self._on_engine_update, max_active_downloads=3)
        self.torrent_engine = TorrentEngine(on_update=self._on_torrent_update)
        self.task_updated_signal.connect(self._refresh_task_or_table)
        self.torrent_updated_signal.connect(self._refresh_torrent_or_table)
        self.bridge_download_signal.connect(self._handle_bridge_download)

        self._build_ui()
        self._setup_tray()
        self._reload_table()

        self.bridge: Optional[BridgeServer] = BridgeServer(
            on_download=lambda payload: self.bridge_download_signal.emit(payload)
        )
        try:
            self.bridge.start()
        except OSError:
            self.bridge = None

        self._clip_timer = QTimer(self)
        self._clip_timer.setInterval(1200)
        self._clip_timer.timeout.connect(self._check_clipboard)

        self._sched_timer = QTimer(self)
        self._sched_timer.setInterval(5000)
        self._sched_timer.timeout.connect(self._check_scheduler)
        self._sched_timer.start()

    def _on_engine_update(self, task: DownloadTask) -> None:
        self.task_updated_signal.emit(task.id)

    def _on_torrent_update(self, task: TorrentTask) -> None:
        self.torrent_updated_signal.emit(task.id)

    def _setup_tray(self) -> None:
        self.tray: Optional[QSystemTrayIcon] = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        icon_file = Path(__file__).resolve().parent / "assets" / "hyperfetch.ico"
        icon = QIcon(str(icon_file)) if icon_file.exists() else self.style().standardIcon(QStyle.StandardPixmap.SP_ArrowDown)
        self.tray = QSystemTrayIcon(icon, self)
        menu = QMenu(self)
        act_show = menu.addAction("Show HyperFetch DM")
        act_show.triggered.connect(self.showNormal)
        act_pause = menu.addAction("Pause All")
        act_pause.triggered.connect(self.engine.pause_all)
        act_quit = menu.addAction("Exit")
        act_quit.triggered.connect(QApplication.quit)
        self.tray.setContextMenu(menu)
        self.tray.show()

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # 1. Top Header with Quick URL Bar
        header = QFrame()
        header.setObjectName("headerBar")
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(14, 10, 14, 10)
        h_layout.setSpacing(10)

        brand = QLabel("HyperFetch DM")
        brand.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
        brand.setStyleSheet("color: #f8fafc; padding-right: 6px;")
        h_layout.addWidget(brand)

        self.quick_url = QLineEdit()
        self.quick_url.setPlaceholderText("Paste a download URL here and press Enter for instant multi-segment download...")
        self.quick_url.returnPressed.connect(self._quick_download)
        h_layout.addWidget(self.quick_url, 1)

        btn_quick = QPushButton("Download")
        btn_quick.clicked.connect(self._quick_download)
        h_layout.addWidget(btn_quick)

        btn_add_adv = QPushButton("+ Add URL")
        btn_add_adv.setObjectName("toolBtn")
        btn_add_adv.clicked.connect(lambda: self.open_add_dialog())
        h_layout.addWidget(btn_add_adv)

        btn_batch = QPushButton("+ Batch")
        btn_batch.setObjectName("toolBtn")
        btn_batch.clicked.connect(self.open_batch_dialog)
        h_layout.addWidget(btn_batch)

        btn_torrent = QPushButton("+ Torrent")
        btn_torrent.setObjectName("toolBtn")
        btn_torrent.clicked.connect(lambda: self.open_torrent_dialog())
        h_layout.addWidget(btn_torrent)

        outer.addWidget(header)

        # 2. Action Toolbar
        toolbar = QFrame()
        toolbar.setObjectName("toolbarBar")
        t_layout = QHBoxLayout(toolbar)
        t_layout.setContentsMargins(14, 8, 14, 8)
        t_layout.setSpacing(8)

        for label, obj_name, handler in [
            ("Resume", "toolBtn", self.resume_selected),
            ("Pause", "toolBtn", self.pause_selected),
            ("Pause All", "toolBtn", self._pause_all),
            ("Files", "toolBtn", self.open_selected_files),
            ("Open Folder", "toolBtn", self.open_selected_folder),
            ("Remove", "dangerBtn", self.remove_selected),
        ]:
            b = QPushButton(label)
            b.setObjectName(obj_name)
            b.clicked.connect(handler)
            t_layout.addWidget(b)

        t_layout.addStretch(1)

        cap_lbl = QLabel("Speed Cap:")
        cap_lbl.setStyleSheet("color: #94a3b8; font-weight: 500;")
        t_layout.addWidget(cap_lbl)

        self.speed_combo = QComboBox()
        for name, _ in SPEED_PRESETS:
            self.speed_combo.addItem(name)
        self.speed_combo.currentIndexChanged.connect(self._on_speed_cap_changed)
        t_layout.addWidget(self.speed_combo)

        self.btn_clip = QPushButton("Clipboard Watch")
        self.btn_clip.setObjectName("toolBtn")
        self.btn_clip.setCheckable(True)
        self.btn_clip.toggled.connect(self._toggle_clipboard_watch)
        t_layout.addWidget(self.btn_clip)

        btn_sched = QPushButton("Scheduler")
        btn_sched.setObjectName("toolBtn")
        btn_sched.clicked.connect(self.open_scheduler)
        t_layout.addWidget(btn_sched)

        btn_settings = QPushButton("Settings")
        btn_settings.setObjectName("toolBtn")
        btn_settings.clicked.connect(self.open_settings)
        t_layout.addWidget(btn_settings)

        outer.addWidget(toolbar)

        # 3. Main Content Area (Sidebar + Table/Empty + Inspector)
        body = QWidget()
        b_layout = QVBoxLayout(body)
        b_layout.setContentsMargins(12, 12, 12, 12)
        b_layout.setSpacing(10)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        sidebar_card = QFrame()
        sidebar_card.setObjectName("sidebarCard")
        sidebar_card.setMinimumWidth(220)
        sidebar_card.setMaximumWidth(250)
        sb_layout = QVBoxLayout(sidebar_card)
        sb_layout.setContentsMargins(6, 8, 6, 8)
        sb_layout.setSpacing(2)

        lbl_status = QLabel("STATUS")
        lbl_status.setObjectName("sectionHeader")
        sb_layout.addWidget(lbl_status)

        self.sidebar = QListWidget()
        self.sidebar.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sidebar.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for name, _ in SIDEBAR_ITEMS[:7]:
            it = QListWidgetItem(name)
            it.setData(Qt.ItemDataRole.UserRole, name)
            self.sidebar.addItem(it)
        self.sidebar.setFixedHeight(7 * 33 + 12)

        lbl_types = QLabel("CATEGORIES")
        lbl_types.setObjectName("sectionHeader")
        sb_layout.addWidget(self.sidebar)
        sb_layout.addWidget(lbl_types)

        self.cat_list = QListWidget()
        self.cat_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.cat_list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for name, _ in SIDEBAR_ITEMS[7:]:
            it = QListWidgetItem(name)
            it.setData(Qt.ItemDataRole.UserRole, name)
            self.cat_list.addItem(it)
        sb_layout.addWidget(self.cat_list, 1)

        self.sidebar.setCurrentRow(0)
        self.sidebar.itemClicked.connect(self._on_status_clicked)
        self.cat_list.itemClicked.connect(self._on_cat_clicked)
        splitter.addWidget(sidebar_card)

        # Table Card with Stacked Empty State
        table_card = QFrame()
        table_card.setObjectName("tableCard")
        tc_layout = QVBoxLayout(table_card)
        tc_layout.setContentsMargins(2, 2, 2, 2)

        self.table_stack = QStackedWidget()

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["File Name", "Size", "Status", "Progress", "Speed", "ETA", "Conns"]
        )
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(42)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_context_menu)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col, w in [(1, 100), (2, 122), (3, 170), (4, 110), (5, 85), (6, 70)]:
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(col, w)
        self.table.itemSelectionChanged.connect(self._update_details_panel)

        empty_widget = QWidget()
        ew_layout = QVBoxLayout(empty_widget)
        ew_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ew_layout.setSpacing(10)
        ew_title = QLabel("No downloads in this view")
        ew_title.setFont(QFont("Segoe UI", 14, QFont.Weight.DemiBold))
        ew_title.setStyleSheet("color: #e2e8f0;")
        ew_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ew_sub = QLabel("Paste a URL in the bar above, or click '+ Add URL' / '+ Batch' to start.")
        ew_sub.setStyleSheet("color: #64748b;")
        ew_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ew_btn = QPushButton("+ Add New Download")
        ew_btn.setStyleSheet("padding: 10px 22px;")
        ew_btn.clicked.connect(lambda: self.open_add_dialog())
        ew_layout.addWidget(ew_title)
        ew_layout.addWidget(ew_sub)
        ew_layout.addWidget(ew_btn, alignment=Qt.AlignmentFlag.AlignCenter)

        self.table_stack.addWidget(self.table)
        self.table_stack.addWidget(empty_widget)
        tc_layout.addWidget(self.table_stack)
        splitter.addWidget(table_card)
        splitter.setSizes([215, 980])
        b_layout.addWidget(splitter, 1)

        # 4. Bottom Inspector Card
        inspector = QFrame()
        inspector.setObjectName("inspectorCard")
        ins_layout = QVBoxLayout(inspector)
        ins_layout.setContentsMargins(12, 10, 12, 10)
        ins_layout.setSpacing(8)
        self.detail_label = QLabel("Ready — Select a download to inspect live parallel segments.")
        self.detail_label.setStyleSheet("color: #94a3b8; font-size: 12px;")
        self.seg_viz = SegmentVisualizer()
        ins_layout.addWidget(self.detail_label)
        ins_layout.addWidget(self.seg_viz)
        b_layout.addWidget(inspector)

        outer.addWidget(body, 1)

        # 5. Status Bar
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_lbl = QLabel()
        self.status_bar.addPermanentWidget(self.status_lbl)

    def _on_status_clicked(self, item: QListWidgetItem) -> None:
        self.cat_list.clearSelection()
        self._current_category = item.data(Qt.ItemDataRole.UserRole)
        self._reload_table()

    def _on_cat_clicked(self, item: QListWidgetItem) -> None:
        self.sidebar.clearSelection()
        self._current_category = item.data(Qt.ItemDataRole.UserRole)
        self._reload_table()

    def _quick_download(self) -> None:
        url = self.quick_url.text().strip()
        if not url:
            self.open_add_dialog()
            return
        if url.lower().startswith("magnet:?"):
            self.quick_url.clear()
            self.open_torrent_dialog(initial_source=url)
            return
        if not url.startswith(("http://", "https://")):
            QMessageBox.warning(self, "Invalid URL", "Please enter a valid http://, https://, or magnet:? link.")
            return
        self.quick_url.clear()
        self.open_add_dialog(initial_url=url)

    def _on_speed_cap_changed(self, idx: int) -> None:
        if 0 <= idx < len(SPEED_PRESETS):
            bps = SPEED_PRESETS[idx][1]
            self.engine.set_speed_limit(bps)
            self.torrent_engine.set_download_limit(bps)
            self._update_status_bar()

    def _show_context_menu(self, pos) -> None:
        sel = self._selected_item_ref()
        if not sel:
            return
        kind, tid = sel
        menu = QMenu(self)
        if kind == "torrent":
            t = self.torrent_engine.get_task(tid)
            if not t:
                return
            menu.addAction("Resume", self.resume_selected)
            menu.addAction("Pause", self.pause_selected)
            menu.addSeparator()
            if t.files:
                menu.addAction("Select Files & Priorities...", lambda: TorrentFilesDialog(self, self.torrent_engine, t).exec())
            seq_act = menu.addAction("Sequential Download")
            seq_act.setCheckable(True)
            seq_act.setChecked(t.sequential)
            seq_act.triggered.connect(lambda chk: self.torrent_engine.set_sequential(tid, chk))
            menu.addAction("Force Reannounce (Trackers / DHT)", lambda: self.torrent_engine.force_reannounce(tid))
            menu.addAction("Force Recheck Pieces", lambda: self.torrent_engine.force_recheck(tid))
            menu.addSeparator()
            menu.addAction("Open Folder", self.open_selected_folder)
            menu.addAction("Remove (Keep Files)", lambda: self._remove_torrent(tid, False))
            menu.addAction("Remove & Delete Files", lambda: self._remove_torrent(tid, True))
        else:
            task = self.engine.get_task(tid)
            if not task:
                return
            menu.addAction("Resume", self.resume_selected)
            menu.addAction("Force Start (Bypass Queue)", lambda: self.engine.start_download(tid, force=True))
            menu.addAction("Pause", self.pause_selected)
            menu.addSeparator()
            if task.status == "completed" and task.dest_path.exists():
                menu.addAction("Open File", lambda: os.startfile(str(task.dest_path)) if sys.platform == "win32" else None)
                menu.addAction("Verify SHA-256 / MD5", lambda: ChecksumDialog(self, task).exec())
            menu.addAction("Open Folder", self.open_selected_folder)
            menu.addAction("Copy URL", lambda: QApplication.clipboard().setText(task.url))
            menu.addSeparator()
            menu.addAction("Remove", self.remove_selected)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _matches_category(self, task: DownloadTask | TorrentTask, cat: Optional[str] = None) -> bool:
        cat = cat or self._current_category
        is_tor = isinstance(task, TorrentTask)
        if cat == "All Downloads":
            return True
        if cat == "Torrents":
            return is_tor
        if cat == "Seeding":
            return is_tor and task.status == "seeding"
        if cat == "Downloading":
            return task.status in ("downloading", "metadata", "checking")
        if cat == "Queued":
            return task.status == "queued"
        if cat == "Completed":
            return task.status in ("completed", "seeding")
        if cat == "Paused":
            return task.status in ("paused", "error")
        name = task.name if is_tor else task.filename
        ext = Path(name).suffix.lower()
        return ext in EXT_CATEGORIES.get(cat, set())

    def _all_tasks(self) -> list[DownloadTask | TorrentTask]:
        return list(self.engine.list_tasks()) + list(self.torrent_engine.list_tasks())

    def _update_sidebar_counts(self) -> None:
        all_tasks = self._all_tasks()
        for lw in (self.sidebar, self.cat_list):
            for i in range(lw.count()):
                it = lw.item(i)
                name = it.data(Qt.ItemDataRole.UserRole)
                cnt = sum(1 for t in all_tasks if self._matches_category(t, name))
                it.setText(f"{name}  ({cnt})")

    def _update_status_bar(self) -> None:
        tasks = self._all_tasks()
        active = sum(1 for t in tasks if t.status in ("downloading", "metadata"))
        done = sum(1 for t in tasks if t.status in ("completed", "seeding"))
        total_bps = sum(t.speed_bps for t in tasks if t.status == "downloading")
        cap = self.speed_combo.currentText()
        self.status_lbl.setText(
            f"Active: {active}   •   Total Speed: {format_speed(total_bps)}   •   "
            f"Completed: {done}   •   Queue Limit: {self.engine.max_active_downloads}   •   Cap: {cap}"
        )

    def _reload_table(self) -> None:
        selected_ref = self._selected_item_ref()
        tasks = [t for t in self._all_tasks() if self._matches_category(t)]
        tasks.sort(key=lambda t: t.created_at, reverse=True)

        self.table.setRowCount(0)
        self._row_by_id.clear()
        for row, task in enumerate(tasks):
            self.table.insertRow(row)
            key = ("torrent" if isinstance(task, TorrentTask) else "http", task.id)
            self._row_by_id[f"{key[0]}:{key[1]}"] = row
            self._populate_row(row, task)
            if key == selected_ref:
                self.table.selectRow(row)

        self.table_stack.setCurrentIndex(0 if tasks else 1)
        if not self._selected_item_ref() and self.table.rowCount() > 0:
            self.table.selectRow(0)
        self._update_sidebar_counts()
        self._update_status_bar()
        self._update_details_panel()

    def _populate_row(self, row: int, task: DownloadTask | TorrentTask) -> None:
        is_tor = isinstance(task, TorrentTask)
        key = ("torrent" if is_tor else "http", task.id)
        display_name = f"[Torrent] {task.name}" if is_tor else task.filename
        name_item = QTableWidgetItem(display_name)
        name_item.setData(Qt.ItemDataRole.UserRole, key)
        self.table.setItem(row, 0, name_item)
        self.table.setItem(row, 1, QTableWidgetItem(format_size(task.total_size)))

        status_txt = task.status.capitalize()
        badge_styles = {
            "completed": ("#34d399", "rgba(16, 185, 129, 0.16)", "rgba(16, 185, 129, 0.4)"),
            "seeding": ("#2dd4bf", "rgba(20, 184, 166, 0.16)", "rgba(20, 184, 166, 0.4)"),
            "downloading": ("#60a5fa", "rgba(59, 130, 246, 0.18)", "rgba(59, 130, 246, 0.45)"),
            "metadata": ("#c084fc", "rgba(168, 85, 247, 0.16)", "rgba(168, 85, 247, 0.4)"),
            "checking": ("#fbbf24", "rgba(245, 158, 11, 0.16)", "rgba(245, 158, 11, 0.4)"),
            "queued": ("#a78bfa", "rgba(139, 92, 246, 0.16)", "rgba(139, 92, 246, 0.4)"),
            "paused": ("#fbbf24", "rgba(245, 158, 11, 0.16)", "rgba(245, 158, 11, 0.4)"),
            "error": ("#f87171", "rgba(239, 68, 68, 0.16)", "rgba(239, 68, 68, 0.45)"),
        }
        fg, bg, bd = badge_styles.get(task.status, ("#94a3b8", "rgba(148, 163, 184, 0.12)", "#334155"))
        badge_wrap = self.table.cellWidget(row, 2)
        if not isinstance(badge_wrap, QWidget):
            badge_wrap = QWidget()
            bl = QHBoxLayout(badge_wrap)
            bl.setContentsMargins(4, 6, 4, 6)
            bl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl = QLabel()
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            bl.addWidget(lbl)
            self.table.setCellWidget(row, 2, badge_wrap)
        lbl = badge_wrap.findChild(QLabel)
        if lbl:
            lbl.setText(f"● {status_txt}")
            lbl.setStyleSheet(
                f"color: {fg}; background-color: {bg}; border: 1px solid {bd}; "
                "border-radius: 10px; padding: 2px 9px; font-size: 11px; font-weight: 600;"
            )

        bar = self.table.cellWidget(row, 3)
        if not isinstance(bar, QProgressBar):
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setFixedHeight(20)
            self.table.setCellWidget(row, 3, bar)
        bar.setValue(int(task.progress_pct))
        bar.setFormat(f"{task.progress_pct:.1f}%")
        if task.status in ("completed", "seeding"):
            bar.setStyleSheet("QProgressBar::chunk { background: #10b981; border-radius: 4px; }")
        elif task.status == "paused":
            bar.setStyleSheet("QProgressBar::chunk { background: #f59e0b; border-radius: 4px; }")
        elif task.status == "error":
            bar.setStyleSheet("QProgressBar::chunk { background: #ef4444; border-radius: 4px; }")
        else:
            bar.setStyleSheet("")

        self.table.setItem(row, 4, QTableWidgetItem(format_speed(task.speed_bps)))
        self.table.setItem(row, 5, QTableWidgetItem(format_eta(task.eta_seconds)))
        if is_tor:
            conns_txt = f"{task.num_seeds}s/{task.num_peers}p"
        else:
            conns_txt = (
                f"{task.active_connections}/{task.num_connections}"
                if task.status == "downloading"
                else str(task.num_connections)
            )
        self.table.setItem(row, 6, QTableWidgetItem(conns_txt))

    def _refresh_task_or_table(self, task_id: str) -> None:
        task = self.engine.get_task(task_id)
        if not task:
            self._reload_table()
            return
        if task.status == "completed" and task_id not in self._notified_done:
            self._notified_done.add(task_id)
            if self.tray:
                self.tray.showMessage(
                    "Download Complete",
                    f"{task.filename} ({format_size(task.total_size)})",
                    QSystemTrayIcon.MessageIcon.Information,
                    3000,
                )
        row = self._row_by_id.get(f"http:{task_id}")
        if row is None or not self._matches_category(task):
            self._reload_table()
            return
        self._populate_row(row, task)
        self._update_sidebar_counts()
        self._update_status_bar()
        if self._selected_item_ref() == ("http", task_id):
            self._update_details_panel()

    def _refresh_torrent_or_table(self, task_id: str) -> None:
        task = self.torrent_engine.get_task(task_id)
        if not task:
            self._reload_table()
            return
        if task.status == "seeding" and task_id not in self._notified_done:
            self._notified_done.add(task_id)
            if self.tray:
                self.tray.showMessage(
                    "Torrent Complete",
                    f"{task.name} ({format_size(task.total_size)})",
                    QSystemTrayIcon.MessageIcon.Information,
                    3000,
                )
        row = self._row_by_id.get(f"torrent:{task_id}")
        if row is None or not self._matches_category(task):
            self._reload_table()
            return
        self._populate_row(row, task)
        self._update_sidebar_counts()
        self._update_status_bar()
        if self._selected_item_ref() == ("torrent", task_id):
            self._update_details_panel()

    def _selected_item_ref(self) -> Optional[tuple[str, str]]:
        rows = self.table.selectionModel().selectedRows()
        if rows:
            item = self.table.item(rows[0].row(), 0)
            return item.data(Qt.ItemDataRole.UserRole) if item else None
        if self.table.rowCount() > 0:
            item = self.table.item(0, 0)
            return item.data(Qt.ItemDataRole.UserRole) if item else None
        return None

    def _update_details_panel(self) -> None:
        sel = self._selected_item_ref()
        if not sel:
            self.seg_viz.set_task(None)
            self.detail_label.setText("Ready — Select a download to inspect live parallel segments or torrent pieces.")
            return
        kind, tid = sel
        if kind == "torrent":
            t = self.torrent_engine.get_task(tid)
            self.seg_viz.set_task(t)
            if not t:
                return
            err = f"  |  Error: {t.error_msg}" if t.status == "error" and t.error_msg else ""
            self.detail_label.setText(
                f"{t.name}  —  {format_size(t.downloaded_bytes)} / {format_size(t.total_size)}  "
                f"|  Seeds: {t.num_seeds}  Peers: {t.num_peers}  |  Up: {format_speed(t.upload_bps)}  "
                f"|  Ratio: {t.ratio:.2f}  |  Sequential: {'On' if t.sequential else 'Off'}{err}"
            )
            return

        task = self.engine.get_task(tid)
        self.seg_viz.set_task(task)
        if not task:
            self.detail_label.setText("Ready — Select a download to inspect live parallel segments or torrent pieces.")
            return
        resume = "Yes" if task.supports_range else "No"
        extra = ""
        if task.steal_count:
            extra += f"  |  Work-steals: {task.steal_count}"
        if task.sha256:
            extra += f"  |  SHA-256: {task.sha256[:16]}..."
        if task.status == "error" and task.error_msg:
            extra += f"  |  Error: {task.error_msg}"
        self.detail_label.setText(
            f"{task.filename}  —  {format_size(task.downloaded_bytes)} / {format_size(task.total_size)}  "
            f"|  Resume: {resume}  |  Segments: {len(task.segments)}{extra}"
        )

    def open_add_dialog(self, initial_url: str = "") -> None:
        dlg = AddDownloadDialog(self, self.default_dir, self.default_conns, initial_url)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        url = dlg.url_edit.text().strip()
        if not url.startswith(("http://", "https://")):
            QMessageBox.warning(self, "Invalid URL", "Please enter a valid http:// or https:// URL.")
            return
        try:
            self.engine.add_download(
                url=url,
                save_dir=dlg.dir_edit.text().strip() or self.default_dir,
                filename=dlg.name_edit.text().strip() or None,
                num_connections=dlg.conns_spin.value(),
                probe=dlg.probe_result,
                custom_headers=dlg.custom_headers(),
                auto_start=dlg.start_now_chk.isChecked(),
            )
            self._reload_table()
        except Exception as exc:
            QMessageBox.critical(self, "Download Error", str(exc))

    def open_batch_dialog(self) -> None:
        dlg = BatchDownloadDialog(self, self.default_dir, self.default_conns)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        urls = dlg.expanded_urls()
        if not urls:
            return
        save_dir = dlg.dir_edit.text().strip() or self.default_dir
        conns = dlg.conns_spin.value()
        for u in urls:
            try:
                self.engine.add_download(url=u, save_dir=save_dir, num_connections=conns, auto_start=True)
            except Exception:
                pass
        self._reload_table()

    def open_torrent_dialog(self, initial_source: str = "") -> None:
        dlg = AddTorrentDialog(self, self.default_dir, initial_source, torrent_engine=self.torrent_engine)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        src = dlg.src_edit.text().strip()
        save_dir = dlg.dir_edit.text().strip() or self.default_dir
        seq = dlg.seq_chk.isChecked()
        flp = dlg.flp_chk.isChecked()
        paused = dlg.paused_chk.isChecked()
        try:
            if src.lower().startswith("magnet:?"):
                self.torrent_engine.add_magnet(
                    src,
                    save_dir,
                    sequential=seq,
                    first_last_prio=flp,
                    paused=paused,
                    file_priorities=dlg.file_priorities(),
                )
            elif Path(src).exists():
                self.torrent_engine.add_torrent_file(
                    src,
                    save_dir,
                    sequential=seq,
                    first_last_prio=flp,
                    paused=paused,
                    file_priorities=dlg.file_priorities(),
                )
            else:
                QMessageBox.warning(self, "Invalid Torrent", "Enter a magnet:? link or select an existing .torrent file.")
                return
            self._reload_table()
        except Exception as exc:
            QMessageBox.critical(self, "Torrent Error", str(exc))

    def _remove_torrent(self, tid: str, delete_files: bool) -> None:
        self.torrent_engine.remove(tid, delete_files=delete_files)
        self._reload_table()

    def resume_selected(self) -> None:
        sel = self._selected_item_ref()
        if not sel:
            return
        kind, tid = sel
        if kind == "torrent":
            self.torrent_engine.resume(tid)
        else:
            self.engine.start_download(tid)

    def pause_selected(self) -> None:
        sel = self._selected_item_ref()
        if not sel:
            return
        kind, tid = sel
        if kind == "torrent":
            self.torrent_engine.pause(tid)
        else:
            self.engine.pause_download(tid)

    def _pause_all(self) -> None:
        self.engine.pause_all()
        self.torrent_engine.pause_all()

    def remove_selected(self) -> None:
        sel = self._selected_item_ref()
        if not sel:
            return
        kind, tid = sel
        if kind == "torrent":
            self.torrent_engine.remove(tid, delete_files=False)
            self._reload_table()
            return
        task = self.engine.get_task(tid)
        if not task:
            return
        delete_part = task.status != "completed"
        self.engine.remove_download(tid, delete_files=delete_part)
        self._reload_table()

    def open_selected_files(self) -> None:
        sel = self._selected_item_ref()
        if not sel or sel[0] != "torrent":
            QMessageBox.information(self, "Torrent Files", "Select a torrent in the list to choose which files to download.")
            return
        t = self.torrent_engine.get_task(sel[1])
        if not t or not t.files:
            QMessageBox.information(self, "Torrent Files", "Metadata is still loading—try again in a moment.")
            return
        TorrentFilesDialog(self, self.torrent_engine, t).exec()

    def open_selected_folder(self) -> None:
        sel = self._selected_item_ref()
        task = None
        if sel:
            kind, tid = sel
            task = self.torrent_engine.get_task(tid) if kind == "torrent" else self.engine.get_task(tid)
        folder = task.save_dir if task else self.default_dir
        if sys.platform == "win32" and os.path.isdir(folder):
            if task and task.dest_path.exists():
                subprocess.Popen(["explorer", "/select,", str(task.dest_path)])
            else:
                os.startfile(folder)

    def open_settings(self) -> None:
        dlg = SettingsDialog(
            self, self.default_dir, self.default_conns, self.engine.max_active_downloads
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.default_dir = dlg.dir_edit.text().strip() or self.default_dir
            self.default_conns = dlg.conns_spin.value()
            self.engine.set_max_active(dlg.queue_spin.value())
            self._update_status_bar()

    def _toggle_clipboard_watch(self, enabled: bool) -> None:
        if enabled:
            self._last_clipboard = QApplication.clipboard().text().strip()
            self._clip_timer.start()
        else:
            self._clip_timer.stop()

    def _check_clipboard(self) -> None:
        txt = QApplication.clipboard().text().strip()
        if txt == self._last_clipboard:
            return
        self._last_clipboard = txt
        if txt.lower().startswith("magnet:?") and " " not in txt:
            self.open_torrent_dialog(initial_source=txt)
        elif txt.startswith(("http://", "https://")) and " " not in txt:
            self.open_add_dialog(initial_url=txt)

    def _handle_bridge_download(self, payload: dict) -> None:
        url = str(payload.get("url", "")).strip()
        if not url.startswith(("http://", "https://")):
            return
        headers = {}
        if ref := str(payload.get("referer", "")).strip():
            headers["Referer"] = ref
        if ck := str(payload.get("cookie", "")).strip():
            headers["Cookie"] = ck
        filename = str(payload.get("filename", "")).strip() or None
        auto_start = bool(payload.get("auto_start", True))
        try:
            self.engine.add_download(
                url=url,
                save_dir=self.default_dir,
                filename=filename,
                num_connections=self.default_conns,
                custom_headers=headers or None,
                auto_start=auto_start,
            )
            self._reload_table()
        except Exception as exc:
            QMessageBox.warning(self, "Browser Extension Download Error", str(exc))

    def open_scheduler(self) -> None:
        dlg = SchedulerDialog(
            self,
            self._sched_start_enabled,
            self._sched_start_time,
            self._sched_stop_enabled,
            self._sched_stop_time,
            self._sched_complete_action,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._sched_start_enabled = dlg.start_chk.isChecked()
            self._sched_start_time = dlg.start_time.time()
            self._sched_stop_enabled = dlg.stop_chk.isChecked()
            self._sched_stop_time = dlg.stop_time.time()
            self._sched_complete_action = dlg.action_combo.currentText()

    def _check_scheduler(self) -> None:
        now_hm = QTime.currentTime().toString("HH:mm")
        if now_hm != self._sched_last_tick_min:
            self._sched_last_tick_min = now_hm
            if self._sched_start_enabled and now_hm == self._sched_start_time.toString("HH:mm"):
                for t in self.engine.list_tasks():
                    if t.status in ("paused", "queued"):
                        self.engine.start_download(t.id)
            if self._sched_stop_enabled and now_hm == self._sched_stop_time.toString("HH:mm"):
                self.engine.pause_all()

        tasks = self.engine.list_tasks()
        any_active = any(t.status in ("downloading", "queued") for t in tasks)
        if any_active:
            self._had_active_downloads = True
        elif self._had_active_downloads and self._sched_complete_action != "Do Nothing":
            self._had_active_downloads = False
            act = self._sched_complete_action
            if act == "Exit HyperFetch DM":
                QApplication.quit()
            elif act == "Sleep Windows" and sys.platform == "win32":
                subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
            elif act == "Shutdown Windows (60s)" and sys.platform == "win32":
                subprocess.Popen(["shutdown", "/s", "/t", "60"])

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.bridge:
            self.bridge.stop()
        self.torrent_engine.shutdown()
        super().closeEvent(event)
