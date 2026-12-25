# Bug fixes

## Malformed backup metadata could abort loading the backup history

- **File:** `app/core/backup.py` (`_read_meta_from_zip`, `load_backup_history`)
- **Root cause:** A ZIP with syntactically valid JSON but an invalid/missing-type timestamp caused `datetime.fromisoformat()` (or metadata field use) to raise. The exception was not caught inside the archive iteration, so loading the backup list stopped and later backups were not shown.
- **Fix:** Treat metadata as usable only when it is a JSON object, validate timestamp conversion per archive, log invalid metadata, and fall back to displaying that ZIP using its file modification time and filename. Other archives continue to load.
- **Regression coverage:** Tests cover invalid timestamp and non-object metadata alongside valid archives.

## Mixed instrument/audio tracks were undercounted

- **File:** `app/core/xml_parser.py` (`parse_song`)
- **Root cause:** Track detection stopped after the first matching element family. Songs containing both `<instrumentTrack>` and `<audioTrack>` counted only instrument tracks, despite audio tracks being documented as part of the supported track-count metadata.
- **Fix:** Count both current track families; only use the legacy `<track>` / `<instrument>` fallback when neither current family occurs.
- **Regression coverage:** `tests/test_firmware_key.py` verifies two instrument tracks plus one audio track yield three.

## Pad assignment mishandled XML-escaped sample paths

- **File:** `app/core/xml_parser.py` (`_first_path_in_span`, `assign_folder_to_pads`)
- **Root cause:** The raw-XML path extraction kept entities such as `&amp;` encoded, then compared that spelling against a decoded user-facing replacement path. The exact sample occurrence was not reliably selected. Replacement/insertion also did not consistently XML-escape newly assigned paths.
- **Fix:** Decode XML entities while extracting the current path, locate the matching escaped source spelling, and escape replacement values for XML.
- **Regression coverage:** `tests/test_kit_folder_assign.py` covers assigning one pad when two pads share an ampersand path and escaping an ampersand in a newly assigned path.

## Card/backup comparison treated case-only path differences as two files

- **File:** `app/core/card_diff.py` (`_matches`, `_file_type`, `diff_card_against_zip`)
- **Root cause:** Path-prefix filtering and path-set comparison were case-sensitive, so case changes in a ZIP versus FAT/exFAT card appeared as a new file and a missing file.
- **Fix:** Match category prefixes and compare canonicalized case-folded relative paths while retaining the card's spelling for display.
- **Regression coverage:** `tests/test_card_diff.py` verifies a same-content path with different case is counted unchanged, not new/missing.
