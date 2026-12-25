"""
DelugeHub — Backup & Restore
ZIP-based SD card backups with history and selective restore.
"""
import json
import shutil
import zipfile
from datetime import datetime
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional
import logging
import ntpath
import posixpath

from PySide6.QtCore import QThread, Signal

log = logging.getLogger(__name__)

BACKUP_META_FILE = "delugyhub_backup.json"
IGNORE_PATTERNS = {".DS_Store", "Thumbs.db", "desktop.ini", "FIRMWARE.BIN"}


@dataclass
class BackupEntry:
    path: Path
    timestamp: datetime
    label: str
    sd_root: str
    size_bytes: int = 0
    file_count: int = 0
    notes: str = ""
    exclude_samples: bool = False

    @property
    def size_mb(self) -> float:
        return self.size_bytes / (1024 * 1024)

    @property
    def timestamp_str(self) -> str:
        return self.timestamp.strftime("%Y-%m-%d  %H:%M")


def load_backup_history(backup_dir: Path) -> list[BackupEntry]:
    """Scan backup_dir for all .zip backups with metadata."""
    entries = []
    if not backup_dir.exists():
        return entries

    for zf in sorted(backup_dir.glob("*.zip"), reverse=True):
        meta = _read_meta_from_zip(zf)
        if meta:
            try:
                timestamp = datetime.fromisoformat(meta.get("timestamp", "2000-01-01"))
                entries.append(BackupEntry(
                    path=zf,
                    timestamp=timestamp,
                    label=meta.get("label", zf.stem),
                    sd_root=meta.get("sd_root", ""),
                    size_bytes=zf.stat().st_size,
                    file_count=meta.get("file_count", 0),
                    notes=meta.get("notes", ""),
                    exclude_samples=meta.get("exclude_samples", False),
                ))
                continue
            except (TypeError, ValueError, OSError) as exc:
                # One malformed sidecar must not prevent other backups appearing.
                log.warning("Invalid backup metadata in %s: %s", zf, exc)
        # ZIP without usable metadata — still include it using its mtime.
        try:
            ts = datetime.fromtimestamp(zf.stat().st_mtime)
            entries.append(BackupEntry(
                path=zf,
                timestamp=ts,
                label=zf.stem,
                sd_root="",
                size_bytes=zf.stat().st_size,
            ))
        except OSError as exc:
            log.warning("Could not stat backup %s: %s", zf, exc)
    return entries


def _read_meta_from_zip(zf_path: Path) -> Optional[dict]:
    try:
        with zipfile.ZipFile(zf_path, "r") as z:
            if BACKUP_META_FILE in z.namelist():
                metadata = json.loads(z.read(BACKUP_META_FILE))
                return metadata if isinstance(metadata, dict) else None
    except Exception:
        pass
    return None


def list_zip_contents(zf_path: Path) -> list[str]:
    """List all files inside a backup ZIP."""
    try:
        with zipfile.ZipFile(zf_path, "r") as z:
            return [n for n in z.namelist() if n != BACKUP_META_FILE]
    except Exception:
        return []


def restore_from_backup(zf_path: Path, dest_root: Path,
                        files: Optional[list[str]] = None,
                        progress_cb=None) -> dict:
    """
    Restore files from a backup ZIP to dest_root.
    files: if None, restore everything; otherwise restore only these paths.
    Returns {"restored": int, "failed": int}
    """
    restored = 0
    failed = 0
    root = Path(dest_root).resolve()
    try:
        with zipfile.ZipFile(zf_path, "r") as z:
            names = [n for n in z.namelist()
                     if n != BACKUP_META_FILE and not n.endswith("/")]
            if files is not None:
                names = [n for n in names if n in files]

            total = len(names)
            for i, name in enumerate(names):
                try:
                    # ZIP names are untrusted. Reject platform-specific absolute
                    # paths, then resolve against the selected root so traversal
                    # and existing symlinked parents cannot escape it.
                    if ("\\" in name or posixpath.isabs(name)
                            or ntpath.isabs(name) or ntpath.splitdrive(name)[0]):
                        raise ValueError("unsafe absolute or platform-specific ZIP path")
                    target = (root / name).resolve()
                    target.relative_to(root)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    # Recheck after creating parents in case a parent resolves
                    # through a symlink.
                    target = (root / name).resolve()
                    target.relative_to(root)
                    with z.open(name) as src, open(target, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    restored += 1
                except Exception as e:
                    log.error(f"restore failed for {name}: {e}")
                    failed += 1
                if progress_cb:
                    progress_cb(int((i + 1) / max(total, 1) * 100),
                                f"Restore: {Path(name).name}")
    except Exception as e:
        log.error(f"restore_from_backup error: {e}")
    return {"restored": restored, "failed": failed}
