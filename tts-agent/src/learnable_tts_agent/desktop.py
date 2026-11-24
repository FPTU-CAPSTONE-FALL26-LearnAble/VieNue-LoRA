"""Tray controller. Heavy libraries run only in the independent runtime process."""
import json
from pathlib import Path
import sys
import threading
import webbrowser
from .api_client import ApiClient
from .config import data_root, read_settings, save_settings, https_url
from .credentials import Credentials
from .errors import AgentError, http_failure
from .job_worker import run
from .lifecycle import Control, Journal, setup_logging, close_logging
from .model_manager import download, verify
from .runtime_process import RuntimeAdapter, doctor


def main():
    if sys.platform != "win32":
        raise SystemExit("The desktop application requires Windows 10/11 x64")
    from PySide6.QtCore import QObject, QTimer, Signal
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
        QInputDialog, QLabel, QLineEdit, QMenu, QMessageBox, QStyle, QSystemTrayIcon)
    from .windows import SingleInstance, autostart, open_folder

    if "--self-test" in sys.argv:
        import os
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        test_app = QApplication([sys.argv[0]])
        # Exercise Qt/plugin/native loading without registering startup or pairing.
        dialog = QDialog()
        QFormLayout(dialog).addRow("Status", QLabel("Runtime ready"))
        return 0

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("LearnAble TTS Agent")
    root = data_root()
    try:
        instance = SingleInstance(root)
    except RuntimeError:
        QMessageBox.information(None, "LearnAble TTS Agent", "The agent is already running in the system tray.")
        return 1
    setup_logging(root)

    class Events(QObject):
        state = Signal(str, str)
        done = Signal(str, str)

    class Tray:
        def __init__(self):
            self.events = Events()
            self.events.state.connect(self.state)
            self.events.done.connect(self.finished)
            self.thread = None
            self.control = Control(lambda state, code: self.events.state.emit(state, code))
            self.busy = False
            self.exiting = False
            self.pending = None
            self.last_notice = ""
            try:
                self.settings = read_settings(root)
            except (ValueError, OSError):
                self.settings = {}
            self.vault = Credentials()
            self.tray = QSystemTrayIcon(app.style().standardIcon(QStyle.SP_MediaVolume), app)
            self.menu = QMenu()
            self.status = self.menu.addAction("STARTING")
            self.status.setEnabled(False)
            self.detail = self.menu.addAction("")
            self.detail.setEnabled(False)
            self.menu.addSeparator()
            actions = [("Open Dashboard", self.dashboard), ("Settings", self.configure),
                ("Pair Device", self.pair), ("Pause / Resume", self.pause),
                ("Check GPU", self.gpu), ("View Logs", lambda: open_folder(root / "logs")),
                ("Check for Updates / Install Package", self.install), ("Unpair Device", self.unpair),
                ("Start with Windows", self.startup), ("Exit", self.exit)]
            for label, callback in actions:
                action = QAction(label, self.menu)
                action.triggered.connect(lambda checked=False, fn=callback: self.safe(fn))
                self.menu.addAction(action)
            self.tray.setContextMenu(self.menu)
            self.tray.setToolTip("LearnAble TTS Agent")
            self.tray.show()
            self.timer = QTimer()
            self.timer.timeout.connect(self.tick)
            self.timer.start(250)
            self.start()

        def safe(self, callback):
            try:
                callback()
            except Exception:
                self.notice("Operation could not be completed. Check settings and retry.")

        def notice(self, message):
            self.tray.showMessage("LearnAble TTS Agent", message, QSystemTrayIcon.Warning, 5000)

        def state(self, state, code=""):
            self.status.setText(state + (" — " + code if code else ""))
            self.tray.setToolTip("LearnAble TTS Agent — " + state)
            if state in ("PAIRING_REQUIRED", "MODEL_SETUP_REQUIRED", "ERROR") and (state + code) != self.last_notice:
                self.notice(state.replace("_", " ") + (": " + code if code else ""))
                self.last_notice = state + code

        def runtime_command(self):
            command = self.settings.get("runtimeCommand")
            if command:
                return command
            path = Path(sys.executable).parent / "runtime" / "LearnAble-TTS-Runtime.exe"
            if not path.exists():
                raise AgentError("MODEL_MISSING")
            return [str(path)]

        def start(self):
            if self.busy or self.exiting or (self.thread and self.thread.is_alive()):
                return
            base = self.settings.get("apiUrl", "")
            if not base:
                self.state("PAIRING_REQUIRED")
                return
            try:
                credential = self.vault.load(base)
            except Exception:
                self.state("PAIRING_REQUIRED", "DEVICE_UNPAIRED")
                return
            if not credential:
                self.state("PAIRING_REQUIRED")
                return
            model_dir = self.settings.get("modelDir")
            if not model_dir:
                self.state("MODEL_SETUP_REQUIRED")
                return
            paused = self.control.paused.is_set()
            self.control = Control(lambda state, code: self.events.state.emit(state, code))
            if paused:
                self.control.paused.set()
            def worker():
                api = None
                try:
                    # Disk integrity check is background work; it never loads GPU weights.
                    manifest = verify(Path(model_dir))
                    adapter = RuntimeAdapter(model_dir, self.runtime_command(), manifest)
                    adapter.capabilities.update(doctor(self.runtime_command()))
                    api = ApiClient(base, credential["token"])
                    run(api, adapter, self.control.stop, self.control, Journal(root / "jobs"))
                except AgentError as error:
                    self.events.state.emit("ERROR", error.code)
                except Exception:
                    self.events.state.emit("MODEL_SETUP_REQUIRED", "MODEL_MISSING")
                finally:
                    if api:
                        api.close()
            self.detail.setText(f"{self.settings.get('deviceLabel', 'Paired device')} — model: {Path(model_dir).name}")
            self.thread = threading.Thread(target=worker, name="tts-worker", daemon=True)
            self.thread.start()

        def idle_action(self, callback):
            if self.busy or self.pending:
                self.notice("Wait for the current setup operation to finish.")
                return
            if self.control.active.is_set():
                self.notice("Pause and wait for the current job to finish first.")
                return
            if self.thread and self.thread.is_alive():
                self.control.stop.set()
                self.pending = callback
            else:
                callback()

        def tick(self):
            if self.thread and self.thread.is_alive():
                return
            if self.exiting and not self.busy:
                self.tray.hide()
                app.quit()
            elif self.pending:
                callback, self.pending = self.pending, None
                self.safe(callback)

        def background(self, title, callback):
            self.busy = True
            def task():
                try:
                    message = callback()
                    self.events.done.emit(title, message or "Done")
                except Exception:
                    self.events.done.emit(title, "Operation failed. Check network, package checksum and settings.")
            threading.Thread(target=task, daemon=True).start()

        def finished(self, title, message):
            self.busy = False
            QMessageBox.information(None, title, message)
            self.settings = read_settings(root)
            self.start()

        def dashboard(self):
            url = self.settings.get("dashboardUrl")
            if url:
                webbrowser.open(https_url(url))
            else:
                self.notice("Set the HTTPS dashboard URL in Settings.")

        def configure(self):
            self.idle_action(self.settings_dialog)

        def settings_dialog(self):
            dialog = QDialog()
            dialog.setWindowTitle("LearnAble TTS settings")
            layout = QFormLayout(dialog)
            fields = {}
            for key, label in [("apiUrl", "API URL (include /api/v1)"), ("dashboardUrl", "Web dashboard URL"),
                               ("deviceLabel", "Device label"), ("modelDir", "Verified model folder")]:
                field = QLineEdit(self.settings.get(key, ""))
                field.setAccessibleName(label)
                layout.addRow(label, field)
                fields[key] = field
            runtime = QLineEdit((self.settings.get("runtimeCommand") or [""])[0])
            layout.addRow("Runtime executable (optional)", runtime)
            layout.addRow(QLabel("Use a trusted runtime executable. No Python installation is needed for packaged releases."))
            buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            layout.addRow(buttons)
            if dialog.exec() == QDialog.Accepted:
                value = {key: field.text().strip() for key, field in fields.items()}
                if runtime.text().strip():
                    value["runtimeCommand"] = [runtime.text().strip()]
                if self.settings.get("apiUrl") and value["apiUrl"] != self.settings["apiUrl"] and self.vault.load(self.settings["apiUrl"]):
                    raise ValueError("Unpair the current server before changing the API URL")
                save_settings(value, root)
                self.settings = value
            self.start()

        def pair(self):
            self.idle_action(self.pair_dialog)

        def pair_dialog(self):
            base = self.settings.get("apiUrl")
            if not base:
                self.notice("Set the HTTPS API URL first.")
                return
            if self.vault.load(base):
                self.notice("Unpair the current device before pairing another account.")
                self.start()
                return
            dialog = QDialog()
            dialog.setWindowTitle("Pair device — controlled PoC")
            form = QFormLayout(dialog)
            form.addRow(QLabel("Register this device on the lecturer web page, then enter its one-time returned details.\nCredentials expire after eight hours. No lecturer password or JWT is stored here."))
            token, agent, expiry = QLineEdit(), QLineEdit(), QLineEdit()
            token.setEchoMode(QLineEdit.Password)
            form.addRow("Device token", token)
            form.addRow("Agent ID", agent)
            form.addRow("Expires at (ISO 8601)", expiry)
            buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            form.addRow(buttons)
            accepted = dialog.exec() == QDialog.Accepted
            registration = {"token": token.text().strip(), "agentId": agent.text().strip(), "expiresAt": expiry.text().strip()}
            token.clear()
            if accepted:
                def check():
                    api = ApiClient(base, registration["token"])
                    try:
                        model_dir = self.settings.get("modelDir")
                        if not model_dir:
                            raise ValueError("Select a model first")
                        manifest = verify(Path(model_dir))
                        api.post("tts-agents/heartbeat", {"modelVersion": manifest["modelVersion"], "capabilities": "{}"})
                        self.vault.save(base, registration)
                        return "Device paired. Existing credentials expire after eight hours."
                    finally:
                        api.close()
                        registration.clear()
                self.background("Pair device", check)
            else:
                self.start()

        def pause(self):
            if self.control.paused.is_set():
                self.control.resume()
                self.start()
            else:
                self.control.pause()

        def gpu(self):
            def check():
                def task():
                    info = doctor(self.runtime_command())
                    return f"{info['gpu']} — {info['vramBytes'] / 1024**3:.1f} GiB\nPyTorch {info['torch']}, CUDA {info['cuda']}\nThis check does not prove model capacity or quality."
                self.background("GPU check", task)
            self.idle_action(check)

        def install(self):
            self.idle_action(self.install_dialog)

        def install_dialog(self):
            kind, ok = QInputDialog.getItem(None, "Install verified package", "Package", ["Model", "Runtime"], 0, False)
            if not ok:
                self.start()
                return
            url, ok = QInputDialog.getText(None, "Trusted package", "HTTPS manifest URL")
            if not ok:
                self.start()
                return
            checksum, ok = QInputDialog.getText(None, "Integrity", "SHA-256 supplied through a trusted channel")
            if not ok:
                self.start()
                return
            self.state("UPDATING")
            def task():
                folder = download(url.strip(), checksum.strip(), root / ("models" if kind == "Model" else "runtime"))
                manifest = verify(folder)
                value = dict(self.settings)
                if kind == "Model":
                    if manifest["modelId"] == "learnable-tts-runtime":
                        raise ValueError("Expected model package")
                    value["modelDir"] = str(folder)
                else:
                    entry = manifest.get("entrypoint", "")
                    executable = folder / entry
                    if manifest["modelId"] != "learnable-tts-runtime" or entry not in {f["path"] for f in manifest["files"]} or executable.suffix.lower() != ".exe":
                        raise ValueError("Invalid runtime package")
                    value["runtimeCommand"] = [str(executable)]
                save_settings(value, root)  # Atomic switch; previous version is retained.
                return "Package verified and activated. Previous versions are retained for manual rollback."
            self.background("Package update", task)

        def unpair(self):
            self.idle_action(self.do_unpair)

        def do_unpair(self):
            base = self.settings.get("apiUrl")
            credential = self.vault.load(base) if base else None
            if not credential:
                self.state("PAIRING_REQUIRED")
                return
            def task():
                api = ApiClient(base, credential["token"])
                revoked = False
                try:
                    try:
                        api.delete("tts-agents/current")
                        revoked = True
                    except Exception as error:
                        revoked = http_failure(error) in (401, 403)
                finally:
                    api.close()
                    self.vault.clear(base)
                return "Device unpaired and revoked." if revoked else "Local credential removed. Server revocation was not confirmed; revoke the device on the lecturer dashboard."
            self.background("Unpair device", task)

        def startup(self):
            answer = QMessageBox.question(None, "Start with Windows", "Start LearnAble TTS Agent after signing in to Windows?")
            autostart(answer == QMessageBox.Yes)

        def exit(self):
            self.exiting = True
            self.control.stop.set()
            self.state("PAUSING")
            # Keep Qt alive until the worker has killed inference and finished cleanup.
            self.tick()

    if not QSystemTrayIcon.isSystemTrayAvailable():
        QMessageBox.critical(None, "LearnAble TTS Agent", "Windows system tray is unavailable.")
        instance.close()
        return 1
    controller = Tray()
    try:
        return app.exec()
    finally:
        controller.control.stop.set()
        if controller.thread:
            controller.thread.join(timeout=45)
        instance.close()
        close_logging()


if __name__ == "__main__":
    raise SystemExit(main())
