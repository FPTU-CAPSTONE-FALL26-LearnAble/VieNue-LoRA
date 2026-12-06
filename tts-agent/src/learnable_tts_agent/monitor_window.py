"""Monitor window: live job progress, server queue, recent jobs and the log, styled like the web app.

It polls a thread-safe Monitor snapshot on a QTimer, so worker threads never touch widgets, and it
only reads state, so it may stay open while jobs run.
"""
import time
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QProgressBar, QPushButton,
    QScrollArea, QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from . import monitor_model as model
from .logs_dialog import LogsDialog
from .theme import DESTRUCTIVE, INFO, MUTED, MUTED_FOREGROUND, PRIMARY, STYLE, SUCCESS, WARNING, logo_header

TONES = {"success": SUCCESS, "warning": WARNING, "destructive": DESTRUCTIVE, "info": INFO,
         "muted": (MUTED, MUTED_FOREGROUND)}

EXTRA_STYLE = f"""
QWidget#window {{ background: white; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; color: {MUTED_FOREGROUND}; padding: 8px 16px; margin-right: 4px;
    border: none; border-bottom: 2px solid transparent; font-weight: 600; }}
QTabBar::tab:selected {{ color: {PRIMARY}; border-bottom: 2px solid {PRIMARY}; }}
QTabBar::tab:hover {{ color: {PRIMARY}; }}
QLabel#pill {{ border-radius: 10px; padding: 3px 10px; font-weight: 600; }}
QLabel#value {{ font-weight: 600; }}
QLabel#jobTitle {{ font-size: 12pt; font-weight: 700; }}
QLabel#step {{ border-radius: 10px; padding: 3px 10px; font-weight: 600; }}
QProgressBar {{ background: {MUTED}; border: none; border-radius: 5px; height: 10px; max-height: 10px; }}
QProgressBar::chunk {{ background: {PRIMARY}; border-radius: 5px; }}
QScrollArea {{ border: none; background: white; }}
"""


def _label(text, name="", wrap=True):
    label = QLabel(text)
    if name:
        label.setObjectName(name)
    label.setWordWrap(wrap)
    return label


def _tone(label, tone):
    background, foreground = TONES.get(tone, TONES["muted"])
    label.setStyleSheet(f"background: {background}; color: {foreground};")


def _card(title):
    frame = QFrame()
    frame.setObjectName("card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(20, 16, 20, 18)
    layout.setSpacing(10)
    layout.addWidget(_label(title, "cardTitle"))
    return frame, layout


def _table(headers):
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().hide()
    table.verticalHeader().setDefaultSectionSize(32)
    table.setShowGrid(False)
    table.setAlternatingRowColors(True)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setSelectionMode(QAbstractItemView.NoSelection)
    table.setFocusPolicy(Qt.NoFocus)
    header = table.horizontalHeader()
    header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    header.setHighlightSections(False)
    for column in range(len(headers)):
        header.setSectionResizeMode(column, QHeaderView.Stretch if column == len(headers) - 1 else QHeaderView.ResizeToContents)
    return table


def _fill(table, rows, tones=None, max_visible=8):
    table.setRowCount(len(rows))
    for row, cells in enumerate(rows):
        for column, text in enumerate(cells):
            item = QTableWidgetItem(f"  {text}  " if text else "")
            if tones and tones[row] and column == tones[row][0]:
                background, foreground = TONES[tones[row][1]]
                item.setBackground(QBrush(QColor(background)))
                item.setForeground(QBrush(QColor(foreground)))
            table.setItem(row, column, item)
    visible = min(max(len(rows), 1), max_visible)
    table.setFixedHeight(table.horizontalHeader().height() + visible * 32 + 4)


class MonitorWindow(QWidget):
    def __init__(self, monitor, log_folder, status_info, open_folder=None, open_settings=None, open_pair=None):
        super().__init__(None, Qt.Window)
        self.monitor, self.status_info = monitor, status_info
        self.setObjectName("window")
        self.setWindowTitle("LearnAble TTS Agent · Bảng điều khiển")
        self.setMinimumSize(820, 640)
        self.resize(940, 760)
        self.setStyleSheet(STYLE + EXTRA_STYLE)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 22, 28, 18)
        outer.setSpacing(8)
        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(4)
        titles.addLayout(logo_header(44, tag=False))  # the header buttons sit on the right
        titles.addWidget(_label("Bảng điều khiển Local TTS", "title"))
        header.addLayout(titles, 1)
        for text, callback in (("Pair Device…", open_pair), ("Cài đặt…", open_settings)):
            if callback:
                button = QPushButton(text)
                button.clicked.connect(callback)
                header.addWidget(button, 0, Qt.AlignBottom)
        outer.addLayout(header)

        self.tabs = QTabWidget()
        outer.addWidget(self.tabs, 1)
        self.tabs.addTab(self._monitor_tab(), "Theo dõi")
        self.logs = LogsDialog(log_folder, open_folder, embedded=True)
        self.tabs.addTab(self.logs, "Nhật ký")

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(500)
        self.refresh()

    # ----- layout -----
    def _monitor_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget()
        page.setStyleSheet("background: white;")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 16, 6, 8)
        layout.setSpacing(16)

        status, status_layout = _card("Trạng thái agent")
        row = QHBoxLayout()
        self.state_pill = _label("", "pill", wrap=False)
        self.state_detail = _label("", "hint")
        row.addWidget(self.state_pill)
        row.addWidget(self.state_detail, 1)
        status_layout.addLayout(row)
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(6)
        self.facts = {}
        for index, (key, title) in enumerate([("device", "Máy"), ("model", "Model"), ("contact", "Liên lạc máy chủ"),
                                              ("expiry", "Token thiết bị"), ("problem", "Lỗi gần nhất")]):
            grid.addWidget(_label(title, "hint", wrap=False), index, 0)
            value = _label("", "value")
            grid.addWidget(value, index, 1)
            self.facts[key] = value
        grid.setColumnStretch(1, 1)
        status_layout.addLayout(grid)
        layout.addWidget(status)

        job, job_layout = _card("Job đang chạy")
        self.job_empty = _label("Không có job nào đang chạy. Khi giảng viên tạo audio, agent nhận job trong vài giây.", "hint")
        job_layout.addWidget(self.job_empty)
        self.job_box = QWidget()
        box = QVBoxLayout(self.job_box)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(10)
        self.job_title = _label("", "jobTitle")
        self.job_id = _label("", "hint")
        box.addWidget(self.job_title)
        box.addWidget(self.job_id)
        steps = QHBoxLayout()
        steps.setSpacing(6)
        self.steps = []
        for index, (_, text) in enumerate(model.PHASES):
            if index:
                arrow = _label("→", "hint", wrap=False)
                steps.addWidget(arrow)
            step = _label(f"{index + 1}. {text}", "step", wrap=False)
            steps.addWidget(step)
            self.steps.append(step)
        steps.addStretch()
        box.addLayout(steps)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        box.addWidget(self.bar)
        line = QHBoxLayout()
        self.job_step = _label("", "hint")
        self.job_time = _label("", "value", wrap=False)
        line.addWidget(self.job_step, 1)
        line.addWidget(self.job_time)
        box.addLayout(line)
        job_layout.addWidget(self.job_box)
        layout.addWidget(job)

        queue, queue_layout = _card("Hàng đợi Local TTS trên máy chủ")
        queue_layout.addWidget(_label("Gồm audio trang tài liệu, câu hỏi và bối cảnh đề thi của tài khoản đã đăng ký máy này. "
                                      "Bối cảnh đề thi chỉ hiện khi máy chủ đã cập nhật.", "hint"))
        self.queue_summary = _label("", "pill")
        queue_layout.addWidget(self.queue_summary)
        self.queue_table = _table(["Loại", "Trạng thái", "Phiên bản model", "Số job", "Máy này nhận được"])
        queue_layout.addWidget(self.queue_table)
        layout.addWidget(queue)

        history, history_layout = _card("Job gần đây (phiên này)")
        self.history_empty = _label("Chưa có job nào hoàn tất từ lúc mở ứng dụng.", "hint")
        history_layout.addWidget(self.history_empty)
        self.history_table = _table(["Xong lúc", "Loại", "Ký tự", "Kết quả", "Audio", "Thời gian xử lý"])
        history_layout.addWidget(self.history_table)
        layout.addWidget(history)
        layout.addStretch()
        scroll.setWidget(page)
        return scroll

    # ----- behaviour -----
    def show_tab(self, index):
        self.tabs.setCurrentIndex(index)
        if index == 1:
            self.logs.reload_files()
        self.show()
        self.refresh()
        self.raise_()
        self.activateWindow()

    def refresh(self):
        if not self.isVisible():
            return
        now = time.time()
        snap = self.monitor.snapshot()
        info = self.status_info() if self.status_info else {}
        label, explanation, tone = model.state_text(info.get("state", ""), info.get("code", ""))
        if info.get("paused") and info.get("state") not in ("PAUSED", "PAUSING"):
            explanation = (explanation + " · " if explanation else "") + "hàng đợi đang tạm dừng"
        self.state_pill.setText(label)
        _tone(self.state_pill, tone)
        self.state_detail.setText(explanation)
        self.facts["device"].setText(info.get("device") or "Chưa đặt tên")
        self.facts["model"].setText(info.get("model") or "Chưa chọn")
        self.facts["contact"].setText(model.ago(snap["contact"], now))
        expiry, expiry_tone = model.expiry_text(snap["credentialExpires"])
        self.facts["expiry"].setText(expiry)
        self.facts["expiry"].setStyleSheet("" if expiry_tone == "muted" else f"color: {TONES[expiry_tone][1]};")
        self.facts["problem"].setText(model.problem_text(snap["problem"], now))

        job = model.job_view(snap["job"], now)
        self.job_empty.setVisible(job is None)
        self.job_box.setVisible(job is not None)
        if job:
            self.job_title.setText(job["title"])
            self.job_id.setText("Job " + job["jobId"])
            for index, step in enumerate(self.steps):
                tone = "success" if index < job["phaseIndex"] else "info" if index == job["phaseIndex"] else "muted"
                _tone(step, tone)
            if job["bar"] is None:
                self.bar.setRange(0, 0)  # busy indicator: progress unknown
            else:
                self.bar.setRange(0, job["bar"][1])
                self.bar.setValue(job["bar"][0])
            self.job_step.setText(job["step"])
            self.job_time.setText(f"Bước này {job['phaseElapsed']} · tổng {job['elapsed']}")

        summary, queue_tone, rows = model.queue_view(snap["queue"])
        self.queue_summary.setText(summary)
        _tone(self.queue_summary, queue_tone)
        self.queue_table.setVisible(bool(rows))
        _fill(self.queue_table, rows)

        history = model.history_rows(snap["history"])
        self.history_empty.setVisible(not history)
        self.history_table.setVisible(bool(history))
        _fill(self.history_table, [h["cells"] for h in history],
              [(3, "success" if h["ok"] else "destructive") for h in history])
