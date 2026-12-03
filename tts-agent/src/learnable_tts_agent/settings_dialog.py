"""Desktop settings view; public connection settings stay behind advanced options."""
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget,
)


class SettingsDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self._settings = dict(settings)
        self.setWindowTitle("LearnAble · Cài đặt")
        self.setMinimumWidth(580)
        self.resize(640, 620)
        self.setStyleSheet("""
            QDialog { background: #f4f7fc; color: #172b4d; }
            QWidget { font-family: 'Segoe UI'; font-size: 10pt; }
            QLabel { color: #172b4d; background: transparent; }
            QLabel#brand { color: #4361db; font-size: 11pt; font-weight: 700; }
            QLabel#title { font-size: 23pt; font-weight: 700; }
            QLabel#subtitle, QLabel#hint { color: #607089; }
            QLabel#sectionTitle { font-size: 12pt; font-weight: 600; }
            QFrame#card { background: white; border: 1px solid #dfe6f1; border-radius: 14px; }
            QLineEdit { background: #fbfcff; border: 1px solid #cbd5e5;
                border-radius: 7px; padding: 9px 11px; color: #172b4d;
                selection-background-color: #4361db; min-height: 20px; }
            QLineEdit:focus { border: 2px solid #4361db; padding: 8px 10px; }
            QPushButton { background: white; border: 1px solid #cbd5e5;
                border-radius: 7px; padding: 9px 16px; color: #304568; }
            QPushButton:hover { background: #edf2ff; border-color: #4361db; }
            QPushButton:pressed { background: #dfe7ff; }
            QPushButton:focus { border: 2px solid #4361db; }
            QPushButton#primary { background: #4361db; color: white; border-color: #4361db; font-weight: 600; }
            QPushButton#primary:hover { background: #344ec0; }
            QPushButton#advancedToggle { border: none; text-align: left; color: #4361db; padding-left: 0; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(12)
        for text, name in [("LEARNABLE / TTS AGENT", "brand"), ("Không gian giọng đọc", "title"),
                           ("Thiết lập máy và model để sẵn sàng tạo audio học liệu.", "subtitle")]:
            label = QLabel(text)
            label.setObjectName(name)
            label.setWordWrap(True)
            layout.addWidget(label)

        card = QFrame()
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(20, 18, 20, 18)
        card_layout.setSpacing(12)
        heading = QLabel("Thiết bị & model")
        heading.setObjectName("sectionTitle")
        card_layout.addWidget(heading)
        form = QFormLayout()
        form.setSpacing(12)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.fields = {}
        for key, label, placeholder in [
            ("deviceLabel", "Tên máy", "Ví dụ: Máy giảng viên"),
            ("modelDir", "Thư mục model", "Chọn gói model đã xác minh"),
        ]:
            field = QLineEdit(settings.get(key, ""))
            field.setAccessibleName(label)
            field.setPlaceholderText(placeholder)
            self.fields[key] = field
            if key == "modelDir":
                row = QHBoxLayout()
                row.addWidget(field, 1)
                browse = QPushButton("Chọn thư mục…")
                browse.clicked.connect(self.browse_model)
                row.addWidget(browse)
                form.addRow(label, row)
            else:
                form.addRow(label, field)
        card_layout.addLayout(form)
        hint = QLabel("Model chạy trên máy của bạn. Chọn thư mục chứa gói model đã cài đặt.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        card_layout.addWidget(hint)
        layout.addWidget(card)

        self.toggle = QPushButton("›  Cài đặt nâng cao")
        self.toggle.setObjectName("advancedToggle")
        self.toggle.setCheckable(True)
        self.toggle.setAccessibleName("Hiện hoặc ẩn cài đặt kết nối nâng cao")
        layout.addWidget(self.toggle)
        self.advanced = QWidget()
        advanced_form = QFormLayout(self.advanced)
        advanced_form.setContentsMargins(0, 0, 0, 0)
        advanced_form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        advanced_form.setSpacing(10)
        for key, label in [("apiUrl", "Địa chỉ API"), ("dashboardUrl", "Trang quản lý")]:
            field = QLineEdit(settings.get(key, ""))
            field.setAccessibleName(label)
            self.fields[key] = field
            advanced_form.addRow(label, field)
        self.runtime = QLineEdit((settings.get("runtimeCommand") or [""])[0])
        self.runtime.setAccessibleName("File chạy runtime")
        self.runtime.setPlaceholderText("Tự động dùng runtime đi kèm ứng dụng")
        runtime_row = QHBoxLayout()
        runtime_row.addWidget(self.runtime, 1)
        browse_runtime = QPushButton("Chọn file…")
        browse_runtime.clicked.connect(self.browse_runtime)
        runtime_row.addWidget(browse_runtime)
        advanced_form.addRow("Runtime", runtime_row)
        self.advanced.hide()
        self.toggle.toggled.connect(self.show_advanced)
        layout.addWidget(self.advanced)
        layout.addStretch()
        self.buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Save).setText("Lưu cài đặt")
        self.buttons.button(QDialogButtonBox.Save).setObjectName("primary")
        self.buttons.button(QDialogButtonBox.Cancel).setText("Hủy")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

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
