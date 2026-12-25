"""Regression coverage for untrusted backup and staged rename paths."""
import sys
import types
import zipfile
from pathlib import Path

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
staging = load_core_module("staging")


def test_backup_restore_rejects_parent_traversal_but_restores_valid_files(tmp_path):
    archive = tmp_path / "hostile.zip"
    destination = tmp_path / "selected"
    destination.mkdir()
    escaped = tmp_path / "escaped.txt"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("../../escaped.txt", "outside")
        zf.writestr("nested/../inside.txt", "inside")

    result = backup.restore_from_backup(archive, destination)

    assert result == {"restored": 1, "failed": 1}
    assert not escaped.exists()
    assert (destination / "inside.txt").read_text() == "inside"


def test_backup_restore_rejects_symlinked_parent_escape(tmp_path):
    archive = tmp_path / "symlink.zip"
    destination = tmp_path / "selected"
    outside = tmp_path / "outside"
    destination.mkdir()
    outside.mkdir()
    (destination / "redirect").symlink_to(outside, target_is_directory=True)
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("redirect/payload.txt", "outside")

    result = backup.restore_from_backup(archive, destination)

    assert result == {"restored": 0, "failed": 1}
    assert not (outside / "payload.txt").exists()


def test_staging_rejects_unsafe_rename_names_without_moving_source(tmp_path):
    source = tmp_path / "source.XML"
    source.write_text("original")
    unsafe_names = (
        "../../OUT.XML", "../OUT.XML", "sub/name.XML", "sub\\name.XML",
        "/tmp/OUT.XML", "C:\\OUT.XML", "C:OUT.XML", "..", "",
    )

    for name in unsafe_names:
        store = staging.StagingStore()
        store.add(staging.PendingChange(
            staging.ChangeType.RENAME, source, "test", new_name=name,
        ))
        result = store.apply_all()

        assert result.success == 0, name
        assert result.failed == 1, name
        assert source.read_text() == "original", name
        assert not (tmp_path.parent / "OUT.XML").exists(), name
        assert store.count() == 1, name


def test_staging_still_allows_pure_filename_rename(tmp_path):
    source = tmp_path / "source.XML"
    source.write_text("original")
    store = staging.StagingStore()
    store.add(staging.PendingChange(
        staging.ChangeType.RENAME, source, "test", new_name="renamed.XML",
    ))

    result = store.apply_all()

    assert result.success == 1
    assert result.failed == 0
    assert not source.exists()
    assert (tmp_path / "renamed.XML").read_text() == "original"
