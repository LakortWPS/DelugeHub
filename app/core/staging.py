"""
DelugeHub — Staging Store
Puffert alle destruktiven Änderungen (XML-Edit, Rename, Delete) im RAM
und schreibt sie erst auf expliziten Nutzerbefehl auf Disk.
"""
from __future__ import annotations
import json
import logging
import ntpath
import shutil
from dataclasses import dataclass, field, asdict
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)


def validate_rename_name(name: Optional[str]) -> str:
    """Return a safe pure filename or raise ValueError."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Der neue Name darf nicht leer sein")
    if name != name.strip() or "/" in name or "\\" in name or ".." in name:
        raise ValueError("Der neue Name muss ein einfacher Dateiname sein")
    if Path(name).is_absolute() or ntpath.isabs(name) or ntpath.splitdrive(name)[0]:
        raise ValueError("Absolute und laufwerksbezogene Namen sind nicht erlaubt")
    return name


class ChangeType(str, Enum):
    XML_EDIT = "xml_edit"
    RENAME   = "rename"
    DELETE   = "delete"


@dataclass
class PendingChange:
    change_type:   ChangeType
    file_path:     Path
    source_module: str
    timestamp:     str = field(default_factory=lambda: datetime.now().isoformat())
    new_content:   Optional[str] = None
    encoding:      str = "utf-8"
    new_name:      Optional[str] = None

    @property
    def display_name(self) -> str:
        name = self.file_path.name
        if self.change_type == ChangeType.RENAME:
            return f"{name} -> {self.new_name}"
        if self.change_type == ChangeType.DELETE:
            return f"{name} (loeschen)"
        return f"{name} (bearbeitet)"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["file_path"] = str(self.file_path)
        d["change_type"] = self.change_type.value
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "PendingChange":
        d = d.copy()
        d["file_path"] = Path(d["file_path"])
        d["change_type"] = ChangeType(d["change_type"])
        return cls(**d)


@dataclass
class ApplyReport:
    success: int = 0
    failed: int = 0
    trashed: list[tuple[Path, Path]] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)

    def __iter__(self):
        yield self.success
        yield self.failed


def plan_global_replace(
    xml_files: list[Path], find_text: str, replace_text: str,
    source_module: str = "batch_hub",
) -> list[PendingChange]:
    from .file_ops import _read_xml
    from .xml_parser import validate_xml_text_strict

    find_fwd = find_text.replace("\\", "/")
    replace_fwd = replace_text.replace("\\", "/")
    find_bwd = find_text.replace("/", "\\")
    replace_bwd = replace_text.replace("/", "\\")

    changes: list[PendingChange] = []
    for xml_file in xml_files:
        try:
            text, enc = _read_xml(xml_file)
        except Exception:
            continue
        new_text = text.replace(find_fwd, replace_fwd).replace(find_bwd, replace_bwd)
        if new_text == text:
            continue
        error = validate_xml_text_strict(new_text, context=str(xml_file))
        if error is not None:
            log.warning(
                "plan_global_replace: %s uebersprungen - Ergebnis waere kein "
                "gueltiges XML mehr (%s)", xml_file.name, error,
            )
            continue
        changes.append(PendingChange(
            change_type=ChangeType.XML_EDIT,
            file_path=xml_file,
            source_module=source_module,
            new_content=new_text,
            encoding=enc,
        ))
    return changes


def global_replace_rejections(
    xml_files: list[Path], find_text: str, replace_text: str,
) -> list[tuple[Path, str]]:
    from .file_ops import _read_xml
    from .xml_parser import validate_xml_text_strict

    find_fwd = find_text.replace("\\", "/")
    replace_fwd = replace_text.replace("\\", "/")
    find_bwd = find_text.replace("/", "\\")
    replace_bwd = replace_text.replace("/", "\\")

    rejected: list[tuple[Path, str]] = []
    for xml_file in xml_files:
        try:
            text, _enc = _read_xml(xml_file)
        except Exception:
            continue
        new_text = text.replace(find_fwd, replace_fwd).replace(find_bwd, replace_bwd)
        if new_text == text:
            continue
        error = validate_xml_text_strict(new_text, context=str(xml_file))
        if error is not None:
            rejected.append((xml_file, error))
    return rejected


def preview_global_replace(xml_files: list[Path], find_text: str) -> list[tuple[Path, int]]:
    from .file_ops import _read_xml

    find_fwd = find_text.replace("\\", "/")
    find_bwd = find_text.replace("/", "\\")
    results: list[tuple[Path, int]] = []
    for xml_file in xml_files:
        try:
            text, _enc = _read_xml(xml_file)
        except Exception:
            continue
        count = text.count(find_fwd)
        if find_bwd != find_fwd:
            count += text.count(find_bwd)
        if count > 0:
            results.append((xml_file, count))
    return results


PENDING_FILE = ".delugyhub_pending.json"


class StagingStore:
    def __init__(self):
        self._changes: dict[Path, PendingChange] = {}
        self._sd_root: Optional[Path] = None
        self._autosave_blocked = False

    def set_sd_root(self, sd_root: Path) -> None:
        self._sd_root = sd_root

    def add(self, change: PendingChange) -> None:
        self._changes[change.file_path] = change
        self._autosave()

    def remove(self, file_path: Path) -> None:
        self._changes.pop(file_path, None)
        self._autosave()

    def clear_module(self, source_module: str) -> None:
        keys = [k for k, v in self._changes.items() if v.source_module == source_module]
        for k in keys:
            del self._changes[k]
        self._autosave()

    def clear_all(self) -> None:
        self._changes.clear()
        self._autosave()

    def get_all(self) -> list[PendingChange]:
        return list(self._changes.values())

    def get_for_module(self, source_module: str) -> list[PendingChange]:
        return [v for v in self._changes.values() if v.source_module == source_module]

    def count(self) -> int:
        return len(self._changes)

    def peek(self, file_path: Path) -> Optional[str]:
        change = self._changes.get(file_path)
        if change is None or change.change_type != ChangeType.XML_EDIT:
            return None
        return change.new_content

    def apply_all(self, dest_root: Optional[Path] = None) -> ApplyReport:
        return self._apply(list(self._changes.values()), dest_root)

    def apply_for_module(self, source_module: str, dest_root: Optional[Path] = None) -> ApplyReport:
        return self._apply(self.get_for_module(source_module), dest_root)

    def _apply(self, changes: list[PendingChange], dest_root: Optional[Path]) -> ApplyReport:
        from .file_ops import _write_xml
        from .history import move_to_trash
        report = ApplyReport()
        applied_paths = []
        blocked, targets = self._blocked_rename_sources(changes, dest_root)
        for source, reason in blocked.items():
            report.failed += 1
            report.failures.append(reason)
        renames = self._ordered_renames(changes, targets, blocked)
        for source, reason in blocked.items():
            if not any(reason == existing for existing in report.failures):
                report.failed += 1
                report.failures.append(reason)
        ordered = ([c for c in changes if c.change_type == ChangeType.XML_EDIT]
                   + [c for c in changes if c.change_type == ChangeType.DELETE]
                   + renames)
        delete_sources = {c.file_path for c in changes if c.change_type == ChangeType.DELETE}
        for c in ordered:
            if c.change_type == ChangeType.RENAME and c.file_path in blocked:
                continue
            try:
                target = self._resolve_target(c.file_path, dest_root)
                if c.change_type == ChangeType.XML_EDIT:
                    if dest_root:
                        target.parent.mkdir(parents=True, exist_ok=True)
                    _write_xml(target, c.new_content, c.encoding)
                elif c.change_type == ChangeType.RENAME:
                    new_path = targets[c.file_path]
                    if c.file_path in delete_sources:
                        raise ValueError("Pfad ist zugleich zum Löschen vorgemerkt")
                    if new_path != target and new_path.exists():
                        raise FileExistsError(f"Zieldatei existiert weiterhin: {new_path.name}")
                    if dest_root:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(str(c.file_path), str(new_path))
                    elif target == new_path and target.name.casefold() == new_path.name.casefold() and target.name != new_path.name:
                        temp = target.with_name(target.name + ".delugyhub-rename-tmp")
                        target.rename(temp)
                        try:
                            temp.rename(new_path)
                        except Exception:
                            temp.rename(target)
                            raise
                    else:
                        target.rename(new_path)
                elif c.change_type == ChangeType.DELETE:
                    if not dest_root and c.file_path.exists():
                        trash_path = move_to_trash(c.file_path)
                        report.trashed.append((c.file_path, trash_path))
                applied_paths.append(c.file_path)
                report.success += 1
            except Exception as e:
                log.error("Staging apply fehlgeschlagen (%s): %s", c.file_path.name, e)
                report.failed += 1
                report.failures.append(f"{c.file_path.name}: {e}")
        for p in applied_paths:
            self._changes.pop(p, None)
        self._autosave()
        return report

    def _blocked_rename_sources(
        self, changes: list[PendingChange], dest_root: Optional[Path]
    ) -> tuple[dict[Path, str], dict[Path, Path]]:
        rename_changes = [c for c in changes if c.change_type == ChangeType.RENAME]
        targets_by_source: dict[Path, Path] = {}
        if not rename_changes:
            return {}, targets_by_source

        target_counts: dict[tuple[Path, str], int] = {}
        blocked: dict[Path, str] = {}
        for c in rename_changes:
            try:
                safe_name = validate_rename_name(c.new_name)
            except ValueError as exc:
                blocked[c.file_path] = f"{c.file_path.name}: {exc}"
                continue
            target = self._resolve_target(c.file_path, dest_root).parent / safe_name
            targets_by_source[c.file_path] = target
            key = (target.parent, target.name.casefold())
            target_counts[key] = target_counts.get(key, 0) + 1

        delete_sources = {c.file_path for c in changes if c.change_type == ChangeType.DELETE}
        for c in rename_changes:
            if c.file_path in blocked:
                continue
            target = targets_by_source[c.file_path]
            if target == c.file_path:
                continue
            if target_counts[(target.parent, target.name.casefold())] > 1:
                blocked[c.file_path] = (
                    f"{c.file_path.name}: Zielname {target.name} ist im Batch mehrfach belegt"
                )

        for src in self._rename_cycles(targets_by_source, blocked):
            target = targets_by_source[src]
            blocked[src] = (
                f"{src.name}: Umbenennung würde sich mit {target.name} im Batch tauschen"
            )

        while True:
            progressed = False
            for c in rename_changes:
                if c.file_path in blocked:
                    continue
                target = targets_by_source[c.file_path]
                if target == c.file_path or target in delete_sources or not target.exists():
                    continue
                occupant_moves = (
                    target in targets_by_source
                    and target not in blocked
                    and targets_by_source[target] != target
                )
                if occupant_moves:
                    continue
                blocked[c.file_path] = (
                    f"{c.file_path.name}: Zieldatei {target.name} existiert bereits"
                )
                progressed = True
            if not progressed:
                break
        return blocked, targets_by_source

    @staticmethod
    def _rename_cycles(
        targets_by_source: dict[Path, Path], blocked: dict[Path, str]
    ) -> set[Path]:
        cyclic: set[Path] = set()
        for start in targets_by_source:
            if start in blocked or start in cyclic:
                continue
            seen: list[Path] = []
            cur = start
            while cur in targets_by_source and cur not in blocked:
                if cur in seen:
                    cyclic.update(seen[seen.index(cur):])
                    break
                seen.append(cur)
                nxt = targets_by_source[cur]
                if nxt == cur:
                    break
                cur = nxt
        return cyclic

    @staticmethod
    def _ordered_renames(
        changes: list[PendingChange],
        targets_by_source: dict[Path, Path],
        blocked: dict[Path, str],
    ) -> list[PendingChange]:
        remaining = [
            c for c in changes
            if c.change_type == ChangeType.RENAME and c.file_path not in blocked
        ]
        ordered: list[PendingChange] = []
        while remaining:
            progressed = False
            for c in list(remaining):
                target = targets_by_source[c.file_path]
                occupant_pending = any(
                    other.file_path == target and other is not c for other in remaining
                )
                if not occupant_pending:
                    ordered.append(c)
                    remaining.remove(c)
                    progressed = True
            if not progressed:
                for c in remaining:
                    blocked[c.file_path] = (
                        f"{c.file_path.name}: Umbenennung würde sich mit einer "
                        "anderen Datei im Batch tauschen"
                    )
                break
        return ordered

    def _resolve_target(self, original: Path, dest_root: Optional[Path]) -> Path:
        if dest_root is None or self._sd_root is None:
            return original
        try:
            rel = original.relative_to(self._sd_root)
        except ValueError:
            raise ValueError(
                f"Pfad {original!r} liegt nicht unter SD-Root {self._sd_root!r}"
            )
        return dest_root / rel

    def _autosave(self) -> None:
        if self._sd_root and not self._autosave_blocked:
            try:
                self.save_to_disk(self._sd_root)
            except OSError as e:
                log.warning("Autosave fehlgeschlagen (%s): %s", self._sd_root, e)

    def save_to_disk(self, sd_root: Path) -> None:
        data = [c.to_dict() for c in self._changes.values()]
        target = sd_root / PENDING_FILE
        tmp = target.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(target)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise

    def load_from_disk(self, sd_root: Path) -> bool:
        path = sd_root / PENDING_FILE
        if not path.exists():
            self._changes.clear()
            self._sd_root = sd_root
            self._autosave_blocked = False
            return False
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            self._changes = {Path(d["file_path"]): PendingChange.from_dict(d) for d in data}
            self._sd_root = sd_root
            self._autosave_blocked = False
            return bool(self._changes)
        except Exception as exc:
            self._changes.clear()
            self._sd_root = sd_root
            self._autosave_blocked = False
            if path.exists():
                backup = path.with_name(path.name + ".corrupt")
                suffix = 1
                while backup.exists():
                    backup = path.with_name(path.name + f".corrupt.{suffix}")
                    suffix += 1
                try:
                    shutil.copy2(path, backup)
                except OSError:
                    self._autosave_blocked = True
                    log.warning("Corrupt pending file backup failed (%s): %s", path, exc)
                else:
                    log.warning("Corrupt pending file backed up to %s", backup)
            return False

    def delete_disk_file(self) -> None:
        if self._sd_root:
            (self._sd_root / PENDING_FILE).unlink(missing_ok=True)
