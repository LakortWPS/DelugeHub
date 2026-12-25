"""Focused method-level regressions that do not require PySide6/libEGL."""
import ast
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _method_from_source(file_path, class_name, method_name, namespace):
    source = Path(file_path).read_text(encoding="utf-8")
    tree = ast.parse(source)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == class_name)
    method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == method_name)
    isolated = ast.Module(body=[method], type_ignores=[])
    exec(compile(ast.fix_missing_locations(isolated), str(file_path), "exec"), namespace)
    return namespace[method_name]


class Combo:
    def __init__(self, items=()):
        self.items = list(items)
        self.current = None

    def findText(self, value):
        try:
            return self.items.index(value)
        except ValueError:
            return -1

    def addItem(self, value):
        self.items.append(value)

    def setCurrentIndex(self, index):
        self.current = self.items[index]


class Label:
    def setText(self, value):
        self.text = value


class Slider:
    def __init__(self):
        self.value = None

    def set_value(self, value):
        self.value = value


def test_synth_editor_preserves_unknown_osc_types_and_selects_root_volume(tmp_path):
    # Load only the parser module without importing app/__init__.py (which imports Qt).
    for name, path in (("app", ROOT / "app"), ("app.core", ROOT / "app" / "core")):
        if name not in sys.modules:
            pkg = types.ModuleType(name)
            pkg.__path__ = [str(path)]
            sys.modules[name] = pkg
    models = types.ModuleType("app.core.models")
    for name in ("Song", "Kit", "Synth", "SampleRef"):
        setattr(models, name, type(name, (), {}))
    sys.modules["app.core.models"] = models
    file_ops = types.ModuleType("app.core.file_ops")
    file_ops._find_nth_path_occurrence = lambda *args: None
    def read_xml(path):
        return Path(path).read_text(encoding="utf-8"), "utf-8"
    file_ops._read_xml = read_xml
    sys.modules["app.core.file_ops"] = file_ops
    parser_path = ROOT / "app/core/xml_parser.py"
    parser_name = "app.core.xml_parser"
    parser = types.ModuleType(parser_name)
    parser.__file__ = str(parser_path)
    parser.__package__ = "app.core"
    sys.modules[parser_name] = parser
    exec(compile(parser_path.read_text(encoding="utf-8"), str(parser_path), "exec"), parser.__dict__)

    method = _method_from_source(
        ROOT / "app/modules/synth_editor.py", "SynthEditorModule", "_load_params",
        {"__name__": "app.modules.synth_editor", "__package__": "app.modules", "Synth": object, "hex_to_norm": lambda value: int(value, 16) / 0xFFFFFFFF},
    )
    xml = tmp_path / "synth.XML"
    xml.write_text(
        '<sound><osc1><volume>0xFFFFFFFF</volume></osc1>'
        '<volume>0x40000000</volume><envelope1><volume>0x00000000</volume></envelope1></sound>',
        encoding="utf-8",
    )
    class Editor:
        _synth_title = Label()
        _osc1_type = Combo(["sine"])
        _osc2_type = Combo(["saw"])
        _param_sliders = {"volume": Slider()}
        _filter_type = Combo(["lpf12"])
        _lfo1_shape = Combo([])
        _status = Label()
    editor = Editor()
    synth = types.SimpleNamespace(name="test", osc1_type="user-wave", osc2_type="custom", file_path=xml)
    method(editor, synth)
    assert editor._osc1_type.current == "user-wave"
    assert editor._osc2_type.current == "custom"
    assert editor._param_sliders["volume"].value == int("40000000", 16) / 0xFFFFFFFF, getattr(editor._status, "text", None)
    source = (ROOT / "app/modules/synth_editor.py").read_text(encoding="utf-8")
    assert '"volume": "./volume"' in source
    assert '"volume": ".//volume"' not in source


def test_restore_completion_requests_rescan_only_after_successful_restore():
    method = _method_from_source(
        ROOT / "app/modules/backup_sync.py", "BackupSyncModule", "_on_restore_done", {}
    )
    class Signal:
        def __init__(self): self.emitted = 0
        def emit(self): self.emitted += 1
    class Widget:
        def setVisible(self, _): pass
        def setEnabled(self, _): pass
        def setText(self, _): pass
    class Module:
        _progress = Widget()
        _restore_btn = Widget()
        _status = Widget()
        _sd_root = Path("/card")
        request_rescan = Signal()
    module = Module()
    method(module, {"restored": 2, "failed": 0})
    assert module.request_rescan.emitted == 1
    method(module, {"restored": 0, "failed": 1})
    assert module.request_rescan.emitted == 1
    module._sd_root = None
    method(module, {"restored": 1, "failed": 0})
    assert module.request_rescan.emitted == 1
