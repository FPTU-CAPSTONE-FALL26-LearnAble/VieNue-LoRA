"""Subprocess-only native event-loop regression; no real API, vault or model operations."""
import gc
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from datetime import datetime, timezone, timedelta
from uuid import uuid4
from unittest.mock import patch
import httpx
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtCore import QObject, QThread, QTimer
from PySide6.QtWidgets import QApplication, QSystemTrayIcon
from learnable_tts_agent import desktop, pairing
from learnable_tts_agent.config import save_settings

state = {"completed": 0, "canceled": 0, "ticks": 0, "workerOnGui": False, "timedOut": False}
class Vault:
    def load(self, *args): return None
    def save(self, *args): pass
class Api:
    def __init__(self, *args): pass
    def post(self, *args):
        if state["completed"] % 2:
            request = httpx.Request("POST", "https://fixture.invalid")
            raise httpx.HTTPStatusError("PRIVATE", request=request, response=httpx.Response(401, request=request))
    def close(self): pass
def verify_model(*args):
    state["workerOnGui"] |= QThread.currentThread() == QApplication.instance().thread()
    time.sleep(.06)
    return {"modelId": "fixture", "modelVersion": "v2", "runtime": {"languages": ["vi", "en"]}}

def ready(tray, app):
    assert isinstance(tray, QObject)
    assert tray.metaObject().indexOfSlot("finished(QString,QString)") >= 0
    assert tray.events.thread() == app.thread()
    tray.open_monitor()
    tray.monitor_window.timer.setInterval(5)
    phase = {"waiting": False}
    timer = QTimer(tray)
    def finish():
        timer.stop()
        tray.monitor_window.timer.stop()
        tray.monitor_window.logs.timer.stop()
        tray.monitor_window.close()
        app.quit()
    def drive():
        try:
            state["ticks"] += 1
            assert QThread.currentThread() == app.thread()
            if not phase["waiting"]:
                if state["completed"] == 20:
                    finish()
                    return
                tray.pair()
                assert tray.pair_window is not None
                if state["completed"] % 5 == 0:
                    tray.pair_window.reject()
                    assert tray.pair_window is None
                    state["canceled"] += 1
                    tray.pair()
                dialog = tray.pair_window
                dialog.fields["token"].setText("invalid")
                dialog.accept()
                assert tray.pair_window is dialog
                assert dialog.isVisible()
                value = {"token": "a" * 64, "agentId": str(uuid4()),
                         "expiresAt": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()}
                for key, text in value.items(): dialog.fields[key].setText(text)
                dialog.accept()
                assert tray.pair_window is None
                assert tray.busy
                phase["waiting"] = True
            elif tray.result_window is not None:
                assert tray.result_window.thread() == app.thread()
                assert not tray.busy
                message = tray.result_window.text()
                assert "PRIVATE" not in message
                assert ("401/403" in message) if state["completed"] % 2 else ("Device paired" in message)
                tray.result_window.accept()
                assert tray.result_window is None
                state["completed"] += 1
                phase["waiting"] = False
                gc.collect()
        except Exception as error:
            state["error"] = type(error).__name__
            finish()
    timer.timeout.connect(drive)
    timer.start(10)
    def timeout():
        state["timedOut"] = True
        finish()
    QTimer.singleShot(10000, timeout)

with tempfile.TemporaryDirectory() as folder:
    os.environ["LEARNABLE_TTS_HOME"] = folder
    save_settings({"modelDir": folder}, Path(folder))
    with patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=True), \
         patch.object(desktop, "Credentials", Vault), patch.object(pairing, "ApiClient", Api), \
         patch.object(pairing, "verify", verify_model):
        result = desktop.main(on_ready=ready)
print(json.dumps({"exit": result, **state}), flush=True)
assert result == 0 and state["completed"] == 20 and state["canceled"] == 4 and not state["workerOnGui"] and not state["timedOut"] and "error" not in state, state
