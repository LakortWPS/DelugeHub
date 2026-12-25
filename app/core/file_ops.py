"""
DelugeHub — File Operations
All destructive file ops: move, rename, delete samples + auto-update XML references.
"""
import hashlib
import logging
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .models import SDCardIndex

log = logging.getLogger(__name__)

# Modul-level Cache für XML-Dateilisten (stabil während einer Session)
_xml_file_cache: dict = {}


def invalidate_xml_cache(sd_root=None) -> None:
    """Cache leeren — wird beim Scan-Start aufgerufen."""
    global _xml_file_cache
    if sd_root is None:
        _xml_file_cache.clear()
    else:
        _xml_file_cache.pop(sd_root, None)


# Byte-oriented reading is intentional: Path.read_text() performs universal
# newline conversion and writing with utf-8-sig adds a BOM to every file.
_XML_ENCODINGS = ("utf-8", "latin-1")


def _read_xml(path: Path) -> tuple[str, str]:
    """Return (text, encoding) without changing BOMs or line endings."""
    data = path.read_bytes()
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig"), "utf-8-sig"
    for enc in _XML_ENCODINGS:
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    # latin-1 accepts every byte value, so this is unreachable.
    raise RuntimeError(f"Could not decode {path} with any known encoding")


def _write_xml(path: Path, content: str, encoding: str = "utf-8") -> None:
    """Atomically write exactly the supplied text, preserving its newlines."""
    tmp = path.with_suffix(".tmp")
    try:
        tmp.write_bytes(content.encode(encoding))
        tmp.replace(path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def _all_xml_files(sd_root: Path) -> list[Path]:
    """All XML files across SONGS, KITS, SYNTHS (cached per sd_root)."""
    if sd_root in _xml_file_cache:
        return _xml_file_cache[sd_root]
    xmls = []
    for folder in ("SONGS", "KITS", "SYNTHS"):
        d = sd_root / folder
        if d.exists():
            for f in d.rglob("*"):
                if f.is_file() and f.suffix.lower() == ".xml":
                    xmls.append(f)
    _xml_file_cache[sd_root] = xmls
    return xmls


# A sample path in Deluge XML is either attribute text (fileName="…") or
# element text (<fileName>…</fileName>). A bare substring match would also
# hit a longer filename that merely starts with the same characters.
_PATH_BEFORE = {'"', '>'}
_PATH_AFTER = {'"', '<'}


def _xml_path_text(value: str) -> str:
    """Escape a path for its XML attribute/element-text representation."""
    return (value.replace("&", "&amp;")
                 .replace("<", "&lt;")
                 .replace(">", "&gt;")
                 .replace('"', "&quot;"))


def _path_variants(old_rel: str, new_rel: str) -> tuple[str, str, str, str]:
    old_fwd = _xml_path_text(old_rel.replace("\\", "/"))
    new_fwd = _xml_path_text(new_rel.replace("\\", "/"))
    old_bwd = _xml_path_text(old_rel.replace("/", "\\"))
    new_bwd = _xml_path_text(new_rel.replace("/", "\\"))
    return old_fwd, new_fwd, old_bwd, new_bwd


def _is_bounded_path(text: str, start: int, length: int) -> bool:
    """True when the match sits on an XML attribute or element-text boundary."""
    end = start + length
    before_ok = start > 0 and text[start - 1] in _PATH_BEFORE
    after_ok = end < len(text) and text[end] in _PATH_AFTER
    return before_ok and after_ok


def _find_case_insensitive(text: str, needle: str, pos: int) -> int:
    if not needle:
        return -1
    match = re.search(re.escape(needle), text[pos:], flags=re.IGNORECASE)
    return pos + match.start() if match else -1


def _next_bounded_path(
    text: str, old_fwd: str, old_bwd: str, pos: int
) -> Optional[tuple[int, int, bool]]:
    """
    Next left-to-right whole-path match, ignoring case as Deluge/FAT does.
    Returns (start, length, matched_forward_variant) or None.
    """
    while True:
        idx_fwd = _find_case_insensitive(text, old_fwd, pos)
        idx_bwd = (_find_case_insensitive(text, old_bwd, pos)
                   if old_bwd and old_bwd.casefold() != old_fwd.casefold() else -1)
        candidates = []
        if idx_fwd != -1:
            candidates.append((idx_fwd, True, old_fwd))
        if idx_bwd != -1:
            candidates.append((idx_bwd, False, old_bwd))
        if not candidates:
            return None
        idx, is_fwd, matched = min(candidates, key=lambda c: c[0])
        if _is_bounded_path(text, idx, len(matched)):
            return idx, len(matched), is_fwd
        pos = idx + 1


def _replace_bounded_paths(
    text: str, old_fwd: str, new_fwd: str, old_bwd: str, new_bwd: str
) -> str:
    """Replace every bounded occurrence of either slash variant, left to right."""
    parts: list[str] = []
    pos = 0
    while True:
        found = _next_bounded_path(text, old_fwd, old_bwd, pos)
        if found is None:
            parts.append(text[pos:])
            break
        idx, length, is_fwd = found
        parts.append(text[pos:idx])
        parts.append(new_fwd if is_fwd else new_bwd)
        pos = idx + length
    return "".join(parts)


def compute_xml_path_update(xml_file: Path, old_rel: str, new_rel: str) -> Optional[tuple[str, str]]:
    """
    Compute a whole-path replacement without writing anything to disk.

    Matching ignores case and recognizes XML-escaped paths (for example
    ``A&amp;B.wav``). Both slash variants are supported. Returns
    (new_text, encoding), or None when there is no change/read failure.
    """
    try:
        text, enc = _read_xml(xml_file)
        old_fwd, new_fwd, old_bwd, new_bwd = _path_variants(old_rel, new_rel)
        new_text = _replace_bounded_paths(text, old_fwd, new_fwd, old_bwd, new_bwd)
        if new_text != text:
            return new_text, enc
        return None
    except Exception as e:
        log.error(f"compute_xml_path_update failed for {xml_file}: {e}")
        return None


def update_xml_path(xml_file: Path, old_rel: str, new_rel: str) -> bool:
    """Replace references directly on disk; return True only after a write."""
    result = compute_xml_path_update(xml_file, old_rel, new_rel)
    if result is None:
        return False
    text, enc = result
    try:
        _write_xml(xml_file, text, enc)
        return True
    except Exception as e:
        log.error(f"update_xml_path failed for {xml_file}: {e}")
        return False


def _find_nth_path_occurrence(
    text: str, old_fwd: str, old_bwd: str, n: int
) -> Optional[tuple[int, int, bool]]:
    """Find the n-th bounded occurrence across both slash variants."""
    pos = 0
    count = 0
    while True:
        found = _next_bounded_path(text, old_fwd, old_bwd, pos)
        if found is None:
            return None
        idx, length, is_fwd = found
        if count == n:
            return idx, length, is_fwd
        count += 1
        pos = idx + length


def compute_xml_path_update_at(
    xml_file: Path,
    old_rel: str,
    new_rel: str,
    occurrence_index: int,
    source_text: Optional[str] = None,
) -> Optional[tuple[str, str]]:
    """Replace only one document-order occurrence, optionally in staged text."""
    try:
        if source_text is None:
            text, enc = _read_xml(xml_file)
        else:
            text = source_text
            try:
                _, enc = _read_xml(xml_file)
            except Exception:
                enc = "utf-8"

        old_fwd, new_fwd, old_bwd, new_bwd = _path_variants(old_rel, new_rel)
        found = _find_nth_path_occurrence(text, old_fwd, old_bwd, occurrence_index)
        if found is None:
            return None
        idx, length, is_fwd = found
        replacement = new_fwd if is_fwd else new_bwd
        new_text = text[:idx] + replacement + text[idx + length:]
        if new_text == text:
            return None
        return new_text, enc
    except Exception as e:
        log.error(f"compute_xml_path_update_at failed for {xml_file}: {e}")
        return None


def find_referencing_xmls(sd_root: Path, rel_path: str) -> list[Path]:
    """Return XML files containing a whole-path reference to rel_path."""
    old_fwd, _, old_bwd, _ = _path_variants(rel_path, rel_path)
    results = []
    for xml in _all_xml_files(sd_root):
        try:
            text, _ = _read_xml(xml)
            if _next_bounded_path(text, old_fwd, old_bwd, 0) is not None:
                results.append(xml)
        except Exception:
            pass
    return results


def rename_sample(
    sample_abs: Path, new_name: str, sd_root: Path
) -> tuple[Optional[Path], list[Path]]:
    """Rename a sample file and update all XML references."""
    if not sample_abs.exists():
        return None, []

    new_abs = sample_abs.parent / new_name
    if new_abs.exists():
        log.warning(f"rename_sample: target already exists: {new_abs}")
        return None, []

    old_rel = str(sample_abs.relative_to(sd_root)).replace("\\", "/")
    new_rel = str(new_abs.relative_to(sd_root)).replace("\\", "/")
    sample_abs.rename(new_abs)

    updated = []
    for xml in _all_xml_files(sd_root):
        if update_xml_path(xml, old_rel, new_rel):
            updated.append(xml)

    log.info(f"Renamed {sample_abs.name} → {new_name} | updated {len(updated)} XMLs")
    return new_abs, updated


def move_sample(
    sample_abs: Path, target_folder: Path, sd_root: Path
) -> tuple[Optional[Path], list[Path]]:
    """Move a sample to target_folder and update all XML references."""
    if not sample_abs.exists():
        return None, []

    new_abs = target_folder / sample_abs.name
    if new_abs == sample_abs:
        return sample_abs, []
    if new_abs.exists():
        log.warning(f"move_sample: target already exists: {new_abs}")
        return None, []

    target_folder.mkdir(parents=True, exist_ok=True)
    old_rel = str(sample_abs.relative_to(sd_root)).replace("\\", "/")
    new_rel = str(new_abs.relative_to(sd_root)).replace("\\", "/")
    shutil.move(str(sample_abs), str(new_abs))

    updated = []
    for xml in _all_xml_files(sd_root):
        if update_xml_path(xml, old_rel, new_rel):
            updated.append(xml)

    log.info(f"Moved {sample_abs.name} → {target_folder.name}/ | updated {len(updated)} XMLs")
    return new_abs, updated


def delete_sample(sample_abs: Path) -> bool:
    """Delete a sample file. Returns True on success."""
    try:
        sample_abs.unlink()
        return True
    except Exception as e:
        log.error(f"delete_sample: {e}")
        return False


def fix_xml_path(xml_file: Path, old_rel: str, new_rel: str) -> bool:
    """Fix a single broken path in one XML file."""
    return update_xml_path(xml_file, old_rel, new_rel)


def batch_fix_paths(fixes: list[tuple[Path, str, str]]) -> dict:
    """Apply multiple path fixes across multiple XML files."""
    fixed = 0
    failed = 0
    for xml_file, old_rel, new_rel in fixes:
        if update_xml_path(xml_file, old_rel, new_rel):
            fixed += 1
        else:
            failed += 1
    return {"fixed": fixed, "failed": failed}


def copy_file_to_sd(src: Path, dest: Path) -> bool:
    """Copy an external file onto the SD card. Creates dest parent dirs."""
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(src), str(dest))
        return True
    except Exception as e:
        log.error(f"copy_file_to_sd: {e}")
        return False


_PATH_BOUNDARIES = set("\"'><")


def replace_bounded_sample_path(text: str, old_rel: str, new_rel: str) -> str:
    """Replace whole sample-path tokens without writing them anywhere."""
    if text is None:
        return text
    old_fwd, new_fwd, old_bwd, new_bwd = _path_variants(old_rel, new_rel)
    return _replace_bounded_paths(text, old_fwd, new_fwd, old_bwd, new_bwd)


@dataclass
class IdenticalSampleGroup:
    """Samples whose bytes match. wasted_bytes is every copy except the largest."""
    members: list
    wasted_bytes: int


def _sha256_file(path: Path) -> Optional[str]:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as e:
        log.warning("SHA-256 fehlgeschlagen für %s: %s", path, e)
        return None
    return digest.hexdigest()


def identical_sample_groups(samples: list) -> list:
    """Group samples that share the same size and the same SHA-256."""
    by_size: dict = {}
    for sample in samples:
        size = int(getattr(sample, "size_bytes", 0) or 0)
        path = getattr(sample, "file_path", None)
        if path is None or size < 0:
            continue
        by_size.setdefault(size, []).append(sample)

    groups = []
    for size, members in by_size.items():
        if len(members) < 2:
            continue
        by_hash: dict = {}
        for sample in members:
            digest = _sha256_file(Path(sample.file_path))
            if digest is None:
                continue
            by_hash.setdefault(digest, []).append(sample)
        for hashed in by_hash.values():
            unique = []
            seen = set()
            for sample in hashed:
                key = str(Path(sample.file_path))
                if key in seen:
                    continue
                seen.add(key)
                unique.append(sample)
            if len(unique) < 2:
                continue
            total = sum(int(getattr(s, "size_bytes", 0) or 0) for s in unique)
            largest = max(int(getattr(s, "size_bytes", 0) or 0) for s in unique)
            groups.append(IdenticalSampleGroup(members=unique, wasted_bytes=total - largest))
    return groups


def preferred_keep_index(members: list) -> int:
    """Index of the most referenced file; ties keep the earlier index."""
    best = 0
    best_key = None
    for i, sample in enumerate(members):
        refs = getattr(sample, "referenced_by", None) or []
        key = (len(refs), -i)
        if best_key is None or key > best_key:
            best_key = key
            best = i
    return best
