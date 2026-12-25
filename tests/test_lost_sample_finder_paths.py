import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "app" / "modules" / "lost_sample_finder.py"


def _relative_sample_path():
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "relative_sample_path")
    namespace = {"Path": Path}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(SOURCE), "exec"), namespace)
    return namespace[node.name]


def test_relative_sample_path_stays_inside_card(tmp_path):
    card = tmp_path / "card"
    sample = card / "SAMPLES" / "KICK" / "a.wav"
    sample.parent.mkdir(parents=True)
    sample.write_bytes(b"wav")
    assert _relative_sample_path()(sample, card) == "SAMPLES/KICK/a.wav"


def test_external_absolute_pc_path_is_rejected(tmp_path):
    card = tmp_path / "card"
    card.mkdir()
    external = tmp_path / "pc" / "a.wav"
    external.parent.mkdir()
    external.write_bytes(b"wav")
    with pytest.raises(ValueError, match="außerhalb der SD-Card"):
        _relative_sample_path()(external, card)


def test_stats_use_distinct_xml_files_not_reference_count():
    source = SOURCE.read_text(encoding="utf-8")
    assert "len({ref.xml_file for ref in self._refs})" in source
    assert "self._index.total_missing_refs} XML-Dateien" not in source


def test_py_side6_scoped_check_state_is_used():
    source = SOURCE.read_text(encoding="utf-8")
    assert "Qt.CheckState.Checked" in source
    assert "chk.setCheckState(Qt.Checked)" not in source
