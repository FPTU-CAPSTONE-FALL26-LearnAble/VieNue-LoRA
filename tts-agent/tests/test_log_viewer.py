import importlib.util
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from learnable_tts_agent import log_reader
from learnable_tts_agent.lifecycle import close_logging, setup_logging

JOB = "3f1c2b8e-4d5a-4b6c-9d7e-1a2b3c4d5e6f"


class LogReaderTests(unittest.TestCase):
    def test_reads_agent_log_newest_first_with_labels(self):
        with tempfile.TemporaryDirectory() as tmp:
            setup_logging(tmp)
            log = logging.getLogger("learnable_tts_agent.job_worker")
            log.warning("connection failed", extra={"event": "CONNECTION_FAILED"})
            log.info("job complete", extra={"event": "JOB_COMPLETE", "job_id": JOB,
                                            "durationSeconds": 12.5, "audioSeconds": 8.25, "wavBytes": 409600})
            close_logging()
            entries = log_reader.read_entries(Path(tmp) / "logs" / "agent.log")
        self.assertEqual(["JOB_COMPLETE", "CONNECTION_FAILED"], [e["event"] for e in entries])
        self.assertEqual("Hoàn tất job", entries[0]["eventLabel"])
        self.assertEqual(JOB, entries[0]["jobId"])
        self.assertEqual("audio 8.2 s · xử lý 12.5 s · 400 KB", entries[0]["details"])
        self.assertEqual(("WARNING", "Cảnh báo", "Mất kết nối máy chủ"),
                         (entries[1]["level"], entries[1]["levelLabel"], entries[1]["eventLabel"]))

    def test_limit_garbage_and_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "agent.log"
            lines = [json.dumps({"time": f"t{i}", "level": "INFO", "event": "AGENT_EVENT"}) for i in range(5)]
            path.write_text("\n".join(lines + ["not json", ""]), encoding="utf-8")
            entries = log_reader.read_entries(path, limit=3)
            self.assertEqual(["", "t4", "t3"], [e["time"] for e in entries])
            self.assertEqual("not json", entries[0]["eventLabel"])
            self.assertEqual([], log_reader.read_entries(Path(tmp) / "missing.log"))

    def test_tail_drops_partial_first_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "agent.log"
            line = json.dumps({"time": "t", "level": "INFO", "event": "AGENT_EVENT"})
            path.write_bytes("\n".join([line] * 50).encode("utf-8"))  # exact sizes: no CRLF translation
            with patch.object(log_reader, "MAX_TAIL_BYTES", (len(line) + 1) * 10 + 5):
                entries = log_reader.read_entries(path)
            self.assertEqual(10, len(entries))
            self.assertTrue(all(e["event"] == "AGENT_EVENT" for e in entries))

    def test_files_current_then_rotated_newest_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("agent.log.2026-12-04", "agent.log", "agent.log.2026-12-05", "other.txt"):
                (Path(tmp) / name).write_text("", encoding="utf-8")
            self.assertEqual(["agent.log", "agent.log.2026-12-05", "agent.log.2026-12-04"],
                             [p.name for p in log_reader.log_files(tmp)])


@unittest.skipUnless(sys.platform == "win32" and importlib.util.find_spec("PySide6"), "Qt/Windows required")
class LogsDialogTests(unittest.TestCase):
    def test_dialog_filters_levels(self):
        from PySide6.QtWidgets import QApplication
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            owned = QApplication.instance() is None
            app = QApplication.instance() or QApplication([])
            from learnable_tts_agent.logs_dialog import LogsDialog
            with tempfile.TemporaryDirectory() as tmp:
                rows = [{"time": "a", "level": "INFO", "event": "AGENT_EVENT"},
                        {"time": "b", "level": "WARNING", "event": "CONNECTION_FAILED"}]
                (Path(tmp) / "agent.log").write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
                dialog = LogsDialog(tmp)
                self.assertEqual(2, dialog.table.rowCount())
                dialog.level_box.setCurrentIndex(1)
                self.assertEqual(1, dialog.table.rowCount())
                self.assertEqual("Mất kết nối máy chủ", dialog.table.item(0, 2).text().strip())
                dialog.timer.stop()
                dialog.close()
            app.processEvents()
            if owned:
                app.shutdown()  # the tray test creates its own QApplication later


if __name__ == "__main__":
    unittest.main()
