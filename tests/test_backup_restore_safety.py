import sys
import types
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_backup():
    # backup.py only needs Qt for BackupWorker; the restore tests stay headless.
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

    full_name = "app.core.backup"
    if "app" not in sys.modules:
        pkg = types.ModuleType("app")
        pkg.__path__ = [str(ROOT / "app")]
        sys.modules["app"] = pkg
    if "app.core" not in sys.modules:
        pkg = types.ModuleType("app.core")
        pkg.__path__ = [str(ROOT / "app" / "core")]
        sys.modules["app.core"] = pkg
    path = ROOT / "app" / "core" / "backup.py"
    module = types.ModuleType(full_name)
    module.__file__ = str(path)
    module.__package__ = "app.core"
    sys.modules[full_name] = module
    exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), module.__dict__)
    return module


backup = _load_backup()


def test_restore_rejects_zip_slip_before_writing_any_file(tmp_path):
    archive = tmp_path / "malicious.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("SONGS/ok.XML", "ok")
        zf.writestr("../outside.XML", "bad")
    dest = tmp_path / "card"

    with pytest.raises(ValueError, match="Unsicherer Pfad"):
        backup.restore_from_backup(archive, dest)

    assert not (tmp_path / "outside.XML").exists()
    assert not (dest / "SONGS" / "ok.XML").exists()


@pytest.mark.parametrize("name", ["/absolute.XML", "C:/outside.XML", "..\\outside.XML"])
def test_restore_rejects_absolute_and_windows_paths(tmp_path, name):
    archive = tmp_path / "malicious.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr(name, "bad")

    with pytest.raises(ValueError, match="Unsicherer Pfad"):
        backup.restore_from_backup(archive, tmp_path / "card")


def test_corrupt_zip_raises_instead_of_reporting_success(tmp_path):
    archive = tmp_path / "broken.zip"
    archive.write_bytes(b"this is not a zip archive")

    with pytest.raises(zipfile.BadZipFile):
        backup.restore_from_backup(archive, tmp_path / "card")


def test_restore_valid_archive_and_reports_counts(tmp_path):
    archive = tmp_path / "valid.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("SONGS/one.XML", "one")
        zf.writestr("SAMPLES/kick.wav", b"wav")
    dest = tmp_path / "card"

    result = backup.restore_from_backup(archive, dest)

    assert result == {"restored": 2, "failed": 0}
    assert (dest / "SONGS" / "one.XML").read_text() == "one"
    assert (dest / "SAMPLES" / "kick.wav").read_bytes() == b"wav"


def test_restore_does_not_follow_symlink_outside_destination(tmp_path):
    archive = tmp_path / "valid.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("SONGS/one.XML", "one")
    dest = tmp_path / "card"
    outside = tmp_path / "outside"
    dest.mkdir()
    outside.mkdir()
    try:
        (dest / "SONGS").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are not available")

    with pytest.raises(ValueError, match="Zielordner"):
        backup.restore_from_backup(archive, dest)
    assert not (outside / "one.XML").exists()
