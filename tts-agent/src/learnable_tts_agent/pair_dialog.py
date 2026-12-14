"""Pair Device form with local validation and optional registration JSON paste."""
import json
from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTextEdit, QVBoxLayout
from .errors import AgentError
from .pairing import pairing_message, validate_registration
from .theme import DESTRUCTIVE, STYLE, logo_header

class PairDeviceDialog(QDialog):
    def __init__(self, summary=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("LearnAble TTS Agent · Pair Device")
        self.setMinimumWidth(620)
        self.setStyleSheet(STYLE)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(14)
        layout.addLayout(logo_header())
        title = QLabel("Pair this device")
        title.setObjectName("title")
        layout.addWidget(title)
        description = QLabel("Register this device on the lecturer website, then copy the three registration fields below.")
        description.setWordWrap(True)
        description.setObjectName("description")
        layout.addWidget(description)
        if summary:
            details = QLabel(summary["model"] + "\nSupported languages: " + summary["languages"])
            details.setTextFormat(Qt.PlainText)
            details.setWordWrap(True)
            layout.addWidget(details)
        card = QFrame()
        card.setObjectName("card")
        fields = QVBoxLayout(card)
        fields.setContentsMargins(20, 16, 20, 16)
        self.fields = {}
        for key, label, placeholder in (
            ("token", "Device token", "64 hexadecimal characters, not a login JWT"),
            ("agentId", "Agent ID", "UUID from device registration"),
            ("expiresAt", "Expires at", "ISO 8601 timestamp including timezone"),
        ):
            field = QLineEdit()
            field.setAccessibleName(label)
            field.setPlaceholderText(placeholder)
            field.setMaxLength(1024 if key == "token" else 128)
            if key == "token":
                field.setEchoMode(QLineEdit.Password)
            self.fields[key] = field
            title = QLabel(label)
            title.setObjectName("fieldLabel")
            title.setBuddy(field)
            fields.addWidget(title)
            fields.addWidget(field)
        layout.addWidget(card)
        self.toggle = QPushButton("Paste registration JSON instead")
        self.toggle.setCheckable(True)
        layout.addWidget(self.toggle)
        self.import_box = QFrame()
        imported = QVBoxLayout(self.import_box)
        self.json_input = QTextEdit()
        self.json_input.setAcceptRichText(False)
        self.json_input.setAccessibleName("Registration JSON containing the device token")
        self.json_input.setPlaceholderText("Paste the registration response here. It stays in memory only.")
        self.json_input.setMaximumHeight(110)
        imported.addWidget(self.json_input)
        self.import_button = QPushButton("Use registration fields")
        self.import_button.clicked.connect(self.import_registration)
        imported.addWidget(self.import_button)
        self.import_box.hide()
        self.toggle.toggled.connect(self.import_box.setVisible)
        layout.addWidget(self.import_box)
        self.error = QLabel()
        self.error.setTextFormat(Qt.PlainText)
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color: " + DESTRUCTIVE[1])
        self.error.setAccessibleName("Pairing validation error")
        layout.addWidget(self.error)
        footer = QHBoxLayout()
        footer.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.submit = QPushButton("Verify model and pair")
        self.submit.setObjectName("primary")
        self.submit.setDefault(True)
        self.submit.clicked.connect(self.accept)
        footer.addWidget(cancel)
        footer.addWidget(self.submit)
        layout.addLayout(footer)

    def registration(self):
        return {key: field.text().strip() for key, field in self.fields.items()}

    @Slot()
    def import_registration(self):
        try:
            value = json.loads(self.json_input.toPlainText())
            value = value.get("data", value)
            candidate = {key: value[key] for key in self.fields}
            if not all(isinstance(value, str) for value in candidate.values()):
                raise ValueError()
            validate_registration(candidate)
        except AgentError as error:
            self.error.setText(pairing_message(error))
            return
        except (ValueError, KeyError, TypeError, AttributeError):
            self.error.setText("Paste a registration response containing token, agentId and expiresAt.")
            return
        for key, field in self.fields.items():
            field.setText(candidate[key])
        candidate.clear()
        self.json_input.clear()
        self.error.clear()
        self.toggle.setChecked(False)

    @Slot()
    def accept(self):
        value = self.registration()
        try:
            validate_registration(value)
        except AgentError as error:
            self.error.setText(pairing_message(error))
            return
        finally:
            value.clear()
        self.json_input.clear()
        super().accept()

    def clear_sensitive(self):
        for field in self.fields.values():
            field.clear()
        self.json_input.clear()

    @Slot()
    def reject(self):
        self.clear_sensitive()
        super().reject()
