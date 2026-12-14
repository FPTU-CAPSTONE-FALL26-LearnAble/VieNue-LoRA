"""Tray controller. Heavy libraries run only in the independent runtime process."""
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import subprocess
import sys
import threading
import time
import webbrowser
from .api_client import ApiClient
from .config import adopt_bundled_model, api_url, data_root, read_settings, save_settings, https_url
from .credentials import Credentials
from .errors import AgentError, http_failure
from .job_worker import run
from .credentials import timestamp
from .lifecycle import Control, Journal, Monitor, setup_logging, close_logging
from .model_manager import download, verify
from .runtime_process import RuntimeAdapter, doctor
from .pairing import describe_model, pair_device, pairing_message, read_model_summary

log = logging.getLogger("learnable_tts_agent.desktop")
OFFLINE_NOTICE_SECONDS = 30
EXPIRY_WARNING_SECONDS = 30 * 60


def startup_failure(stage, error):
    """Map a worker start-up failure to a public code; never inspect the message."""
    if isinstance(error, AgentError):
        return error.code
    if stage == "doctor":
        return "GPU_CHECK_FAILED"
    if stage == "verify":
        return "MODEL_MISSING" if isinstance(error, FileNotFoundError) else "MODEL_INVALID"
    return "STARTUP_FAILED"


def main(on_ready=None):
    if sys.platform != "win32":
        raise SystemExit("The desktop application requires Windows 10/11 x64")
    from PySide6.QtCore import QObject, QTimer, Signal, Slot, Qt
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
    # The packaged app has no console: keep native/Python fatal errors in a file for support.
    crash_log = None
    try:
        import faulthandler
        crash_log = open(root / "logs" / "crash.log", "a", encoding="utf-8")
        crash_log.write(f"--- agent started {datetime.now(timezone.utc).isoformat()}" + chr(10))
        crash_log.flush()
        faulthandler.enable(crash_log, all_threads=True)
    except OSError:
        pass

    class Events(QObject):
        state = Signal(str, str)
        done = Signal(str, str)

    class Tray(QObject):
        def __init__(self):
            super().__init__()
            self.events = Events(self)
            self.events.state.connect(self.state, Qt.QueuedConnection)
            self.events.done.connect(self.finished, Qt.QueuedConnection)
            self.thread = None
            self.monitor = Monitor()
            self.control = Control(lambda state, code: self.events.state.emit(state, code), self.monitor)
            self.current_state = ""
            self.current_code = ""
            self.offline_since = None
            self.offline_noticed = False
            self.expiry_noticed = None
            self.monitor_window = None
            self.pair_window = None
            self.result_window = None
            self.busy = False
            self.exiting = False
            self.pending = None
            self.last_notice = ""
            try:
                self.settings = read_settings(root)
            except (ValueError, OSError):
                self.settings = {}
            try:
                adopted = adopt_bundled_model(self.settings, Path(sys.executable).parent)
                if adopted:
                    save_settings(adopted, root)
                    self.settings = adopted
            except (ValueError, OSError):
                pass
            self.model_summary = read_model_summary(self.settings.get("modelDir"))
            self.vault = Credentials()
            self.tray = QSystemTrayIcon(app.style().standardIcon(QStyle.SP_MediaVolume), app)
            self.menu = QMenu()
            self.status = self.menu.addAction("Status: Starting")
            self.status.setEnabled(False)
            self.detail = self.menu.addAction("")
            self.detail.setEnabled(False)
            self.menu.addSeparator()
            actions = [("Monitor", self.open_monitor), ("Open Dashboard", self.dashboard), ("Settings", self.configure),
                ("Pair Device", self.pair), ("Pause / Resume", self.pause),
                ("Check GPU", self.gpu), ("View Logs", self.logs),
                ("Check for Updates / Install Package", self.install), ("Unpair Device", self.unpair),
                ("Start with Windows", self.startup), ("Exit", self.exit)]
            for label, callback in actions:
                action = QAction(label, self.menu)
                action.triggered.connect(lambda checked=False, fn=callback: self.safe(fn))
                self.menu.addAction(action)
            self.tray.setContextMenu(self.menu)
            self.tray.activated.connect(lambda reason: reason == QSystemTrayIcon.DoubleClick and self.safe(self.open_monitor))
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

        @Slot(str, str)
        def state(self, state, code=""):
            self.current_state, self.current_code = state, code
            if state == "OFFLINE":
                self.offline_since = self.offline_since or time.monotonic()
            else:
                self.offline_since, self.offline_noticed = None, False
            from .monitor_model import state_text
            label, detail, _ = state_text(state, code)
            self.status.setText("Status: " + label + (" — " + detail if detail else ""))
            self.tray.setToolTip("LearnAble TTS Agent — " + label)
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
            base = api_url(self.settings)
            try:
                credential = self.vault.load(base)
            except Exception:
                self.state("PAIRING_REQUIRED", "DEVICE_UNPAIRED")
                return
            if not credential:
                self.monitor.set_credential_expiry(None)
                self.state("PAIRING_REQUIRED")
                return
            expires = credential.get("expiresAt")
            self.monitor.set_credential_expiry(expires)
            model_dir = self.settings.get("modelDir")
            if not model_dir:
                self.state("MODEL_SETUP_REQUIRED")
                return
            paused, reason = self.control.paused.is_set(), self.control.pause_reason
            self.control = Control(lambda state, code: self.events.state.emit(state, code), self.monitor)
            if paused:
                self.control.paused.set()
                self.control.pause_reason = reason
            control = self.control
            def worker():
                api = None
                stage = "verify"
                try:
                    control.state("STARTING", "VERIFYING_MODEL")
                    # Disk integrity check is background work; it never loads GPU weights.
                    manifest = verify(Path(model_dir))
                    self.model_summary = describe_model(manifest)
                    stage = "startup"
                    adapter = RuntimeAdapter(model_dir, self.runtime_command(), manifest)
                    stage = "doctor"
                    control.state("STARTING", "CHECKING_GPU")
                    try:
                        adapter.capabilities.update(doctor(self.runtime_command()))
                    except subprocess.TimeoutExpired as error:
                        # GPU details are informational. A cold first start can exceed the timeout;
                        # a real GPU problem still fails the first job and pauses the queue.
                        log.warning("gpu check slow", extra={"event": "STARTUP_FAILED", "stage": "doctor",
                                                              "errorType": type(error).__name__, "code": "GPU_CHECK_TIMEOUT"})
                        self.monitor.problem("doctor", None, type(error).__name__)
                    stage = "heartbeat"
                    api = ApiClient(base, credential["token"])
                    run(api, adapter, control.stop, control, Journal(root / "jobs"))
                    if control.last_error == "AUTH_EXPIRED" and expires and timestamp(expires) <= datetime.now(timezone.utc):
                        log.warning("device credential expired", extra={"event": "CREDENTIAL_EXPIRED"})
                        self.events.state.emit("PAIRING_REQUIRED", "CREDENTIAL_EXPIRED")
                except Exception as error:
                    code = startup_failure(stage, error)
                    log.warning("worker start failed", extra={"event": "STARTUP_FAILED", "stage": stage,
                                                              "errorType": type(error).__name__, "code": code})
                    self.monitor.problem(stage, None, type(error).__name__)
                    model_problem = code in ("MODEL_MISSING", "MODEL_INVALID", "MODEL_VERSION_MISMATCH")
                    self.events.state.emit("MODEL_SETUP_REQUIRED" if model_problem else "ERROR", code)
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

        @Slot()
        def tick(self):
            self.check_warnings()
            if self.thread and self.thread.is_alive():
                return
            if self.exiting and not self.busy:
                self.tray.hide()
                app.quit()
            elif self.pending:
                callback, self.pending = self.pending, None
                self.safe(callback)

        def check_warnings(self):
            if (self.offline_since and not self.offline_noticed and
                    time.monotonic() - self.offline_since > OFFLINE_NOTICE_SECONDS):
                self.offline_noticed = True
                self.notice("Lost connection to the LearnAble server for over 30 seconds. The agent keeps retrying; "
                            "open Monitor for details.")
            expires = self.monitor.snapshot()["credentialExpires"]
            if expires and expires != self.expiry_noticed:
                try:
                    left = (timestamp(expires) - datetime.now(timezone.utc)).total_seconds()
                except ValueError:
                    return
                if 0 < left <= EXPIRY_WARNING_SECONDS:
                    self.expiry_noticed = expires
                    self.notice(f"The device token expires in {int(left // 60) + 1} minutes. "
                                "Register this device again on the web and use Pair Device to keep receiving jobs.")

        def open_monitor(self, tab=0):
            # Read-only window: safe while a job runs, so it bypasses idle_action.
            from .monitor_window import MonitorWindow
            if self.monitor_window is None:
                self.monitor_window = MonitorWindow(self.monitor, root / "logs", self.status_info,
                    open_folder=open_folder, open_settings=lambda: self.safe(self.configure),
                    open_pair=lambda: self.safe(self.pair))
            self.monitor_window.show_tab(tab)

        def status_info(self):
            return {"state": self.current_state, "code": self.current_code,
                    "device": self.settings.get("deviceLabel", ""), "model": self.model_summary["model"], "languages": self.model_summary["languages"],
                    "paused": self.control.paused.is_set()}

        def background(self, title, callback):
            self.busy = True
            def task():
                try:
                    message = callback()
                    self.events.done.emit(title, message or "Done")
                except Exception as error:
                    message = pairing_message(error) if title == "Pair device" else "Operation failed. Check network, package checksum and settings."
                    self.events.done.emit(title, message)
            threading.Thread(target=task, daemon=True).start()

        @Slot(str, str)
        def finished(self, title, message):
            self.busy = False
            if self.exiting:
                self.tick()
                return
            self.result_window = QMessageBox(self.monitor_window)
            self.result_window.setWindowTitle(title)
            self.result_window.setTextFormat(Qt.PlainText)
            self.result_window.setText(message)
            self.result_window.setIcon(QMessageBox.Information)
            self.result_window.setStandardButtons(QMessageBox.Ok)
            self.result_window.finished.connect(self.result_closed)
            self.result_window.open()
            self.settings = read_settings(root)
            self.start()

        @Slot(int)
        def result_closed(self, result):
            if self.result_window is not None:
                self.result_window.deleteLater()
                self.result_window = None

        def logs(self):
            self.open_monitor(tab=1)

        def dashboard(self):
            url = self.settings.get("dashboardUrl")
            if url:
                webbrowser.open(https_url(url))
            else:
                self.notice("Set the HTTPS dashboard URL in Settings.")

        def configure(self):
            self.idle_action(self.settings_dialog)

        def settings_dialog(self):
            from .settings_dialog import SettingsDialog
            dialog = SettingsDialog(self.settings)
            if dialog.exec() == QDialog.Accepted:
                value = dialog.values()
                if api_url(value) != api_url(self.settings) and self.vault.load(api_url(self.settings)):
                    raise ValueError("Unpair the current server before changing the API URL")
                save_settings(value, root)
                self.settings = value
                self.model_summary = read_model_summary(value.get("modelDir"))
            self.start()

        def pair(self):
            self.idle_action(self.pair_dialog)

        @Slot()
        def pair_dialog(self):
            base = api_url(self.settings)
            if self.vault.load(base) and self.current_state != "PAIRING_REQUIRED":
                self.notice("Unpair the current device before pairing another account.")
                self.start()
                return
            if self.pair_window is not None:
                self.pair_window.raise_()
                self.pair_window.activateWindow()
                return
            from .pair_dialog import PairDeviceDialog
            self.pair_window = PairDeviceDialog(self.model_summary, self.monitor_window)
            self.pair_window.accepted.connect(self.complete_pair)
            self.pair_window.rejected.connect(self.discard_pair)
            self.pair_window.open()

        @Slot()
        def discard_pair(self):
            if self.pair_window is not None:
                self.pair_window.clear_sensitive()
                self.pair_window.deleteLater()
                self.pair_window = None

        @Slot()
        def complete_pair(self):
            if self.pair_window is None:
                return
            registration = self.pair_window.registration()
            self.discard_pair()
            base = api_url(self.settings)
            def check():
                try:
                    self.model_summary = pair_device(base, registration, self.settings.get("modelDir"), self.vault)
                    self.monitor.contact()
                    self.monitor.set_credential_expiry(registration["expiresAt"])
                    return "Device paired. The model package is verified and the server accepted this device."
                finally:
                    registration.clear()
            self.background("Pair device", check)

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
            base = api_url(self.settings)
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
    if "--monitor" in sys.argv:
        controller.open_monitor()
    if on_ready is not None:
        on_ready(controller, app)
    try:
        return app.exec()
    finally:
        controller.control.stop.set()
        if controller.thread:
            controller.thread.join(timeout=45)
        instance.close()
        close_logging()
        if crash_log:
            import faulthandler
            faulthandler.disable()
            crash_log.close()


if __name__ == "__main__":
    raise SystemExit(main())
