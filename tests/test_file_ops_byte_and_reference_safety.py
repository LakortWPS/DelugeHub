import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_file_ops():
    for package, path in (("app", ROOT / "app"), ("app.core", ROOT / "app" / "core")):
        if package not in sys.modules:
            module = types.ModuleType(package)
            module.__path__ = [str(path)]
            sys.modules[package] = module
    # models.py has no Qt dependency and is needed by file_ops' import.
    for name in ("models", "file_ops"):
        full_name = "app.core." + name
        path = ROOT / "app" / "core" / (name + ".py")
        module = types.ModuleType(full_name)
        module.__file__ = str(path)
        module.__package__ = "app.core"
        sys.modules[full_name] = module
        exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), module.__dict__)
    return sys.modules["app.core.file_ops"]


file_ops = _load_file_ops()


def test_write_preserves_crlf_and_does_not_add_bom(tmp_path):
    path = tmp_path / "SONG.XML"
    original = b'<song>\r\n<fileName>SAMPLES/a.wav</fileName>\r\n</song>\r\n'
    path.write_bytes(original)
    text, encoding = file_ops._read_xml(path)

    file_ops._write_xml(path, text, encoding)

    assert path.read_bytes() == original
    assert not path.read_bytes().startswith(b"\xef\xbb\xbf")


def test_write_preserves_existing_bom_without_adding_another(tmp_path):
    path = tmp_path / "SONG.XML"
    path.write_bytes(b"\xef\xbb\xbf<song>\r\n</song>\r\n")
    text, encoding = file_ops._read_xml(path)

    file_ops._write_xml(path, text.replace("<song>", "<song> "), encoding)

    assert path.read_bytes() == b"\xef\xbb\xbf<song> \r\n</song>\r\n"


def test_reference_update_ignores_case_and_preserves_crlf(tmp_path):
    path = tmp_path / "KIT.XML"
    path.write_bytes(b'<kit>\r\n<osc1 fileName="samples/kick.wav"/>\r\n</kit>\r\n')

    assert file_ops.update_xml_path(path, "SAMPLES/KICK.WAV", "SAMPLES/snare.wav")
    assert path.read_bytes() == b'<kit>\r\n<osc1 fileName="SAMPLES/snare.wav"/>\r\n</kit>\r\n'


def test_reference_update_decodes_xml_escaped_ampersand(tmp_path):
    path = tmp_path / "KIT.XML"
    path.write_text('<kit><osc1 fileName="SAMPLES/A&amp;B/kick.wav"/></kit>', encoding="utf-8")

    assert file_ops.update_xml_path(path, "SAMPLES/A&B/kick.wav", "SAMPLES/C&D/snare.wav")
    assert 'fileName="SAMPLES/C&amp;D/snare.wav"' in path.read_text(encoding="utf-8")


def test_reference_update_does_not_replace_longer_path(tmp_path):
    path = tmp_path / "KIT.XML"
    original = '<kit><osc1 fileName="SAMPLES/kick.wav2"/></kit>'
    path.write_text(original, encoding="utf-8")

    assert not file_ops.update_xml_path(path, "SAMPLES/KICK.WAV", "SAMPLES/snare.wav")
    assert path.read_text(encoding="utf-8") == original
