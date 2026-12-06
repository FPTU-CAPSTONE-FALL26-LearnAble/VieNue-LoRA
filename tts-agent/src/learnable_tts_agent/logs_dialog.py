"""Log viewer for the tray app, styled like the settings dialog (see theme.py).

Shows the sanitized JSON-lines log newest first. It only reads files, so it may stay open
while the worker runs.
"""
from pathlib import Path
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QHeaderView, QLabel,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from .log_reader import log_files, read_entries
from .theme import DESTRUCTIVE, MUTED_FOREGROUND, STYLE, SUCCESS, WARNING

FILTERS = [("Tất cả", None), ("Cảnh báo và lỗi", {"WARNING", "ERROR", "CRITICAL"}), ("Chỉ lỗi", {"ERROR", "CRITICAL"})]


def _label(text, name):
    label = QLabel(text)
    label.setObjectName(name)
    label.setWordWrap(True)
    return label


class LogsDialog(QDialog):
    def __init__(self, folder, open_folder=None, parent=None, embedded=False):
        super().__init__(parent)
        if embedded:
            self.setWindowFlags(Qt.Widget)  # shown as a tab of the monitor window
        self.folder = Path(folder)
        self.entries = []
        self.setWindowTitle("LearnAble TTS Agent · Nhật ký")
        self.setMinimumSize(760, 520)
        self.resize(900, 620)
        self.setStyleSheet(STYLE)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(*((0, 16, 0, 0) if embedded else (28, 24, 28, 24)))
        layout.setSpacing(14)
        if not embedded:
            layout.addWidget(_label("LEARNABLE · TTS AGENT", "brand"))
            layout.addWidget(_label("Nhật ký hoạt động", "title"))
        layout.addWidget(_label("Sự kiện mới nhất ở trên cùng. Nhật ký không chứa token, nội dung lời đọc "
                                "hay địa chỉ máy chủ, nên có thể gửi cho bộ phận kỹ thuật.", "description"))

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.file_box = QComboBox()
        self.file_box.setAccessibleName("Chọn ngày nhật ký")
        self.file_box.currentIndexChanged.connect(self.refresh)
        self.level_box = QComboBox()
        self.level_box.setAccessibleName("Lọc theo mức")
        for text, _ in FILTERS:
            self.level_box.addItem(text)
        self.level_box.currentIndexChanged.connect(self.render)
        self.auto = QCheckBox("Tự động làm mới")
        self.auto.setChecked(True)
        refresh = QPushButton("Làm mới")
        refresh.clicked.connect(self.reload_files)
        toolbar.addWidget(self.file_box)
        toolbar.addWidget(self.level_box)
        toolbar.addWidget(self.auto)
        toolbar.addStretch()
        toolbar.addWidget(refresh)
        layout.addLayout(toolbar)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Thời gian", "Mức", "Sự kiện", "Job", "Chi tiết"])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        for column, mode in enumerate([QHeaderView.ResizeToContents, QHeaderView.ResizeToContents,
                                       QHeaderView.ResizeToContents, QHeaderView.Interactive, QHeaderView.Stretch]):
            header.setSectionResizeMode(column, mode)
        self.table.setColumnWidth(3, 120)
        layout.addWidget(self.table, 1)
        self.empty = _label("Chưa có sự kiện nào được ghi. Nhật ký xuất hiện khi agent kết nối, chạy job hoặc gặp lỗi.", "hint")
        self.empty.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.empty)
        self.status = _label("", "hint")
        layout.addWidget(self.status)

        if not embedded:
            divider = QFrame()
            divider.setObjectName("divider")
            divider.setFrameShape(QFrame.HLine)
            layout.addWidget(divider)
        footer = QHBoxLayout()
        copy = QPushButton("Sao chép nhật ký đang hiển thị")
        copy.clicked.connect(self.copy)
        footer.addWidget(copy)
        if open_folder:
            folder_button = QPushButton("Mở thư mục nhật ký")
            folder_button.clicked.connect(lambda: open_folder(self.folder))
            footer.addWidget(folder_button)
        footer.addStretch()
        if not embedded:
            close = QPushButton("Đóng")
            close.setObjectName("primary")
            close.clicked.connect(self.close)
            footer.addWidget(close)
        layout.addLayout(footer)

        self.timer = QTimer(self)
        # Only while shown: the monitor window is hidden, not destroyed, between uses.
        self.timer.timeout.connect(lambda: self.isVisible() and self.auto.isChecked()
                                   and self.file_box.currentIndex() == 0 and self.refresh())
        self.timer.start(3000)
        self.reload_files()

    def reload_files(self):
        selected = self.file_box.currentData()
        self.file_box.blockSignals(True)
        self.file_box.clear()
        for path in log_files(self.folder):
            suffix = path.name.removeprefix("agent.log").lstrip(".")
            self.file_box.addItem("Hôm nay" if not suffix else suffix, str(path))
        if not self.file_box.count():
            self.file_box.addItem("Hôm nay", str(self.folder / "agent.log"))
        index = self.file_box.findData(selected) if selected else 0
        self.file_box.setCurrentIndex(max(0, index))
        self.file_box.blockSignals(False)
        self.refresh()

    def refresh(self):
        path = self.file_box.currentData()
        try:
            self.entries = read_entries(path) if path else []
            self.error = ""
        except OSError:
            self.entries, self.error = [], "Không đọc được tệp nhật ký. Thử lại sau vài giây."
        self.render()

    def visible_entries(self):
        allowed = FILTERS[self.level_box.currentIndex()][1]
        return [e for e in self.entries if allowed is None or e["level"] in allowed]

    def render(self):
        rows = self.visible_entries()
        at_top = self.table.verticalScrollBar().value() == 0
        self.table.setRowCount(len(rows))
        tones = {"WARNING": WARNING, "ERROR": DESTRUCTIVE, "CRITICAL": DESTRUCTIVE}
        for row, entry in enumerate(rows):
            job = entry["jobId"]
            cells = [entry["time"][:19], entry["levelLabel"], entry["eventLabel"], job[:8] + "…" if job else "", entry["details"]]
            for column, text in enumerate(cells):
                # Item stylesheets would override per-cell badge colours, so pad the text instead.
                item = QTableWidgetItem(f"  {text}  " if text else "")
                if column == 3 and job:
                    item.setToolTip(job)
                if column == 1:
                    background, foreground = tones.get(entry["level"], (None, MUTED_FOREGROUND))
                    if entry["event"] == "JOB_COMPLETE":
                        background, foreground = SUCCESS
                    if background:
                        item.setBackground(QBrush(QColor(background)))
                    item.setForeground(QBrush(QColor(foreground)))
                self.table.setItem(row, column, item)
        if at_top:
            self.table.scrollToTop()
        self.table.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        warnings = sum(e["level"] in ("WARNING", "ERROR", "CRITICAL") for e in self.entries)
        self.status.setText(self.error or f"{len(rows)} / {len(self.entries)} sự kiện · {warnings} cảnh báo hoặc lỗi")

    def copy(self):
        QGuiApplication.clipboard().setText("\n".join(e["raw"] for e in reversed(self.visible_entries())))
        self.status.setText("Đã sao chép nhật ký đang hiển thị.")
