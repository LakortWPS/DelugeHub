import sys
import types
import zipfile
from pathlib import Path

# Keep this core-module test headless when PySide6 is unavailable.
try:
    from PySide6.QtCore import QThread, Signal  # noqa: F401
except ImportError:
    qtcore = types.ModuleType("PySide6.QtCore")
    class QThread:
        pass
    class Signal:
        def __init__(self, *args):
            pass
    qtcore.QThread = QThread
    qtcore.Signal = Signal
    pyside = types.ModuleType("PySide6")
    pyside.QtCore = qtcore
    sys.modules.setdefault("PySide6", pyside)
    sys.modules.setdefault("PySide6.QtCore", qtcore)

from tests._helpers import load_core_module
backup = load_core_module("backup")


def test_bad_backup_metadata_falls_back_without_hiding_other_archives(tmp_path):
    broken = tmp_path / "20260101_bad.zip"
    good = tmp_path / "20260102_good.zip"
    with zipfile.ZipFile(broken, "w") as zf:
        zf.writestr(backup.BACKUP_META_FILE, '{"timestamp":"not-a-date"}')
    with zipfile.ZipFile(good, "w") as zf:
        zf.writestr(backup.BACKUP_META_FILE, '{"timestamp":"2026-01-02T12:00:00","label":"Good"}')

    history = backup.load_backup_history(tmp_path)

    assert {entry.path for entry in history} == {broken, good}
    by_path = {entry.path: entry for entry in history}
    assert by_path[broken].label == broken.stem
    assert by_path[good].label == "Good"


def test_non_object_backup_metadata_falls_back_to_archive_entry(tmp_path):
    archive = tmp_path / "array_metadata.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr(backup.BACKUP_META_FILE, '["not", "an object"]')

    history = backup.load_backup_history(tmp_path)

    assert len(history) == 1
    assert history[0].label == archive.stem
