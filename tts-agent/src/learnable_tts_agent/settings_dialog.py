"""Desktop settings view, styled after the LearnAble lecturer web app (see theme.py).

Runtime and dashboard settings stay behind the advanced section.
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget,
)

from .config import DEFAULT_API_URL
from .pairing import read_model_summary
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
        self._settings.setdefault("apiUrl", DEFAULT_API_URL)
        if not self._settings["apiUrl"]:
            self._settings["apiUrl"] = DEFAULT_API_URL
        self.setWindowTitle("LearnAble TTS Agent · Settings")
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
        header.addWidget(_label("Local TTS on this computer", "title"))
        header.addWidget(_label("Name this device and choose the verified model package "
                                "before you pair it with LearnAble.", "description"))
        layout.addLayout(header)

        card = QFrame()
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(24, 20, 24, 22)
        card_layout.setSpacing(14)
        card_layout.addWidget(_label("Device & model", "cardTitle"))
        card_layout.addLayout(self._field("deviceLabel", "Device name", "For example: Lecturer laptop"))
        card_layout.addLayout(self._field("modelDir", "Model folder", "Choose the installed model package",
                                          "Pick the model folder that contains manifest.json and manifest.sha256.",
                                          browse=("Browse…", self.browse_model)))
        self.model_details = _label("", "hint")
        card_layout.addWidget(self.model_details)
        self.fields["modelDir"].editingFinished.connect(self.refresh_model)
        self.refresh_model()
        layout.addWidget(card)

        panel = QFrame()
        panel.setObjectName("panel")
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(16, 14, 16, 14)
        panel_layout.setSpacing(4)
        panel_layout.addWidget(_label("After saving", "panelTitle"))
        panel_layout.addWidget(_label("Open the tray menu (the ^ arrow next to the clock), choose Pair Device and paste the "
                                      "device token, Agent ID and expiry from the device registration page on the web.", "hint"))
        layout.addWidget(panel)

        self.toggle = QPushButton("›  Advanced settings")
        self.toggle.setObjectName("advancedToggle")
        self.toggle.setCheckable(True)
        self.toggle.setCursor(Qt.PointingHandCursor)
        self.toggle.setAccessibleName("Show or hide advanced settings")
        layout.addWidget(self.toggle)

        self.advanced = QWidget()
        advanced_layout = QVBoxLayout(self.advanced)
        advanced_layout.setContentsMargins(0, 0, 0, 0)
        advanced_layout.setSpacing(14)
        advanced_layout.addLayout(self._field("dashboardUrl", "Web dashboard URL", "https://www.learnable.site"))
        self.runtime = QLineEdit((settings.get("runtimeCommand") or [""])[0])
        advanced_layout.addLayout(self._field(None, "Runtime", "Uses the runtime bundled with the app",
                                              browse=("Browse…", self.browse_runtime), widget=self.runtime))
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
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Save settings")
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
        self.toggle.setText(("⌄" if visible else "›") + "  Advanced settings")
        self.adjustSize()

    def browse_model(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose model folder", self.fields["modelDir"].text())
        if folder:
            self.fields["modelDir"].setText(folder)
            self.refresh_model()

    def refresh_model(self):
        info = read_model_summary(self.fields["modelDir"].text().strip())
        self.model_details.setText(info["model"] + "\nSupported languages: " + info["languages"])

    def browse_runtime(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose trusted runtime", self.runtime.text(), "Applications (*.exe)")
        if path:
            self.runtime.setText(path)

    def values(self):
        value = dict(self._settings)
        value.update({key: field.text().strip() for key, field in self.fields.items()})
        value["apiUrl"] = value.get("apiUrl") or DEFAULT_API_URL
        runtime = self.runtime.text().strip()
        previous = self._settings.get("runtimeCommand") or []
        if runtime:
            value["runtimeCommand"] = previous if previous and runtime == previous[0] else [runtime]
        else:
            value.pop("runtimeCommand", None)
        return value
