from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_modules_import_table_sort_and_regex_names():
    song = (ROOT / "app/modules/song_manager.py").read_text(encoding="utf-8")
    sample = (ROOT / "app/modules/sample_manager.py").read_text(encoding="utf-8")
    kit = (ROOT / "app/modules/kit_manager.py").read_text(encoding="utf-8")
    assert "from ..widgets.table_sort import TableSort" in song
    assert "from ..widgets.table_sort import TableSort" in sample
    assert "import re" in kit
