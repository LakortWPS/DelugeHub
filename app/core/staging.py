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
    """Return a safe pure filename or raise ValueError.

    Reject both POSIX and Windows path syntax regardless of the host OS so
    staged changes and UI callers share the same validation.
    """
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
