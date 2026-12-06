"""Desktop settings view, styled after the LearnAble lecturer web app (see theme.py).

Runtime and dashboard settings stay behind the advanced section.
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget,
)

from .theme import STYLE, logo_header


def _label(text, name, wrap=True):
    label = QLabel(text)
    label.setObjectName(name)
    label.setWordWrap(wrap)
    return label


class SettingsDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self._settings = dict(settings)
        self.setWindowTitle("LearnAble TTS Agent · Cài đặt")
        self.setMinimumWidth(600)
        self.resize(640, 640)
        self.setStyleSheet(STYLE)
        self.fields = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(16)

        header = QVBoxLayout()
        header.setSpacing(6)
        header.addLayout(logo_header())
        header.addSpacing(6)
        header.addWidget(_label("Cài đặt Local TTS trên máy của bạn", "title"))
        header.addWidget(_label("Kết nối ứng dụng với LearnAble và chọn gói model đã xác minh "
                                "trước khi đăng ký thiết bị.", "description"))
        layout.addLayout(header)

        card = QFrame()
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(24, 20, 24, 22)
        card_layout.setSpacing(14)
        card_layout.addWidget(_label("Thiết bị & model", "cardTitle"))
        card_layout.addLayout(self._field("deviceLabel", "Tên máy", "Ví dụ: Laptop giảng viên"))
        card_layout.addLayout(self._field("apiUrl", "API URL", "https://api.learnable.site/api/v1",
                                          "Ứng dụng và trang web phải dùng cùng một Backend."))
        card_layout.addLayout(self._field("modelDir", "Thư mục model đã xác minh", "Chọn gói model đã cài đặt",
                                          "Chọn thư mục model có manifest.json và manifest.sha256.",
                                          browse=("Chọn thư mục…", self.browse_model)))
        layout.addWidget(card)

        panel = QFrame()
        panel.setObjectName("panel")
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(16, 14, 16, 14)
        panel_layout.setSpacing(4)
        panel_layout.addWidget(_label("Sau khi lưu", "panelTitle"))
        panel_layout.addWidget(_label("Mở menu ở khay hệ thống (dấu ^ cạnh đồng hồ), chọn Pair Device và dán "
                                      "Agent ID, token, hạn dùng từ trang Đăng ký máy trên web.", "hint"))
        layout.addWidget(panel)

        self.toggle = QPushButton("›  Cài đặt nâng cao")
        self.toggle.setObjectName("advancedToggle")
        self.toggle.setCheckable(True)
        self.toggle.setCursor(Qt.PointingHandCursor)
        self.toggle.setAccessibleName("Hiện hoặc ẩn cài đặt nâng cao")
        layout.addWidget(self.toggle)

        self.advanced = QWidget()
        advanced_layout = QVBoxLayout(self.advanced)
        advanced_layout.setContentsMargins(0, 0, 0, 0)
        advanced_layout.setSpacing(14)
        advanced_layout.addLayout(self._field("dashboardUrl", "Web dashboard URL", "https://www.learnable.site",
                                              "Có thể để trống khi thử trên localhost."))
        self.runtime = QLineEdit((settings.get("runtimeCommand") or [""])[0])
        advanced_layout.addLayout(self._field(None, "Runtime", "Tự động dùng runtime đi kèm ứng dụng",
                                              browse=("Chọn file…", self.browse_runtime), widget=self.runtime))
        self.advanced.hide()
        self.toggle.toggled.connect(self.show_advanced)
        layout.addWidget(self.advanced)
        layout.addStretch()

        divider = QFrame()
        divider.setObjectName("divider")
        divider.setFrameShape(QFrame.HLine)
        layout.addWidget(divider)
        footer = QHBoxLayout()
        footer.addStretch()
        cancel = QPushButton("Hủy")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Lưu cài đặt")
        save.setObjectName("primary")
        save.setDefault(True)
        save.clicked.connect(self.accept)
        footer.addWidget(cancel)
        footer.addWidget(save)
        layout.addLayout(footer)

    def _field(self, key, label, placeholder, hint=None, browse=None, widget=None):
        field = widget if widget is not None else QLineEdit(self._settings.get(key, ""))
        field.setAccessibleName(label)
        field.setPlaceholderText(placeholder)
        if key:
            self.fields[key] = field
        column = QVBoxLayout()
        column.setSpacing(6)
        title = _label(label, "fieldLabel", wrap=False)
        title.setBuddy(field)
        column.addWidget(title)
        if browse:
            row = QHBoxLayout()
            row.setSpacing(8)
            row.addWidget(field, 1)
            button = QPushButton(browse[0])
            button.clicked.connect(browse[1])
            row.addWidget(button)
            column.addLayout(row)
        else:
            column.addWidget(field)
        if hint:
            column.addWidget(_label(hint, "hint"))
        return column

    def show_advanced(self, visible):
        self.advanced.setVisible(visible)
        self.toggle.setText(("⌄" if visible else "›") + "  Cài đặt nâng cao")
        self.adjustSize()

    def browse_model(self):
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục model", self.fields["modelDir"].text())
        if folder:
            self.fields["modelDir"].setText(folder)

    def browse_runtime(self):
        path, _ = QFileDialog.getOpenFileName(self, "Chọn runtime tin cậy", self.runtime.text(), "Ứng dụng (*.exe)")
        if path:
            self.runtime.setText(path)

    def values(self):
        value = dict(self._settings)
        value.update({key: field.text().strip() for key, field in self.fields.items()})
        runtime = self.runtime.text().strip()
        previous = self._settings.get("runtimeCommand") or []
        if runtime:
            value["runtimeCommand"] = previous if previous and runtime == previous[0] else [runtime]
        else:
            value.pop("runtimeCommand", None)
        return value
