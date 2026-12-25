"""Tests for app.core.file_ops.compute_xml_path_update."""
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_core_module(name):
    full_name = "app.core." + name
    if "app" not in sys.modules:
        pkg = types.ModuleType("app")
        pkg.__path__ = [str(ROOT / "app")]
        sys.modules["app"] = pkg
    if "app.core" not in sys.modules:
        pkg = types.ModuleType("app.core")
        pkg.__path__ = [str(ROOT / "app" / "core")]
        sys.modules["app.core"] = pkg
    path = ROOT / "app" / "core" / (name + ".py")
    source = path.read_text(encoding="utf-8")
    module = types.ModuleType(full_name)
    module.__file__ = str(path)
    module.__package__ = "app.core"
    sys.modules[full_name] = module
    exec(compile(source, str(path), "exec"), module.__dict__)
    return module


file_ops = _load_core_module("file_ops")
compute_xml_path_update = file_ops.compute_xml_path_update
update_xml_path = file_ops.update_xml_path


def test_returns_new_text_and_encoding_without_writing(tmp_path):
    f = tmp_path / "kit.XML"
    original = '<sound><osc1 fileName="SAMPLES/KICK/old.wav"></osc1></sound>'
    f.write_text(original, encoding="utf-8")

    result = compute_xml_path_update(f, "SAMPLES/KICK/old.wav", "SAMPLES/KICK/new.wav")

    assert result is not None
    new_text, enc = result
    assert "SAMPLES/KICK/new.wav" in new_text
    assert "old.wav" not in new_text
    # BOM-less UTF-8 remains BOM-less UTF-8; no implicit utf-8-sig write.
    assert enc == "utf-8"
    assert f.read_text(encoding="utf-8") == original


def test_returns_none_when_path_not_found(tmp_path):
    f = tmp_path / "kit.XML"
    f.write_text('<sound><osc1 fileName="SAMPLES/SNARE/x.wav"></osc1></sound>', encoding="utf-8")
    assert compute_xml_path_update(f, "SAMPLES/KICK/old.wav", "SAMPLES/KICK/new.wav") is None


def test_returns_none_for_missing_file(tmp_path):
    assert compute_xml_path_update(tmp_path / "missing.XML", "old.wav", "new.wav") is None


def test_update_xml_path_writes_same_content_as_compute(tmp_path):
    f = tmp_path / "kit.XML"
    original = '<sound><osc1 fileName="SAMPLES/KICK/old.wav"></osc1></sound>'
    f.write_text(original, encoding="utf-8")
    result = compute_xml_path_update(f, "SAMPLES/KICK/old.wav", "SAMPLES/KICK/new.wav")
    assert result is not None
    expected_text, enc = result

    assert update_xml_path(f, "SAMPLES/KICK/old.wav", "SAMPLES/KICK/new.wav") is True
    assert f.read_text(encoding=enc) == expected_text
    assert not f.read_bytes().startswith(b"\xef\xbb\xbf")


def test_whole_file_replace_does_not_touch_a_longer_filename(tmp_path):
    f = tmp_path / "kit.XML"
    original = (
        '<sound><osc1 fileName="SAMPLES/KICK/kick.wav2"></osc1></sound>'
        '<sound><osc1 fileName="SAMPLES/KICK/kick.wav"></osc1></sound>'
    )
    f.write_text(original, encoding="utf-8")
    result = compute_xml_path_update(f, "SAMPLES/KICK/kick.wav", "SAMPLES/SNARE/snare.wav")
    assert result is not None
    new_text, _enc = result
    assert 'fileName="SAMPLES/KICK/kick.wav2"' in new_text
    assert 'fileName="SAMPLES/SNARE/snare.wav"' in new_text


def test_update_xml_path_returns_false_when_no_match(tmp_path):
    f = tmp_path / "kit.XML"
    original = '<sound><osc1 fileName="SAMPLES/SNARE/x.wav"></osc1></sound>'
    f.write_text(original, encoding="utf-8")
    assert update_xml_path(f, "SAMPLES/KICK/old.wav", "SAMPLES/KICK/new.wav") is False
    assert f.read_text(encoding="utf-8") == original


def test_bounded_replace_keeps_longer_token_with_same_prefix():
    text = '<osc1 fileName="SAMPLES/a.wav"></osc1>SAMPLES/a.wav.bak'
    new = file_ops.replace_bounded_sample_path(text, "SAMPLES/a.wav", "SAMPLES/b.wav")
    assert 'fileName="SAMPLES/b.wav"' in new
    assert "SAMPLES/a.wav.bak" in new
    assert "SAMPLES/b.wav.bak" not in new
