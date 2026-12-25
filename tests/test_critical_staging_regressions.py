import sys
import ast
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
def _load(name):
    full = 'app.core.' + name
    if 'app' not in sys.modules:
        pkg=types.ModuleType('app'); pkg.__path__=[str(ROOT/'app')]; sys.modules['app']=pkg
    if 'app.core' not in sys.modules:
        pkg=types.ModuleType('app.core'); pkg.__path__=[str(ROOT/'app/core')]; sys.modules['app.core']=pkg
    path=ROOT/'app/core'/f'{name}.py'; mod=types.ModuleType(full); mod.__file__=str(path); mod.__package__='app.core'; sys.modules[full]=mod; exec(compile(path.read_text(),str(path),'exec'),mod.__dict__); return mod
file_ops=_load('file_ops'); history=_load('history'); staging=_load('staging')


def _change(kind, path, **kw): return staging.PendingChange(kind, path, 'test', **kw)

def test_rename_chain_applied_without_overwrite(tmp_path):
    a=tmp_path/'a'; b=tmp_path/'b'; a.write_text('A'); b.write_text('B')
    store=staging.StagingStore(); store.add(_change(staging.ChangeType.RENAME,a,new_name='b')); store.add(_change(staging.ChangeType.RENAME,b,new_name='c'))
    result=store.apply_all(); assert result.failed == 0 and (tmp_path/'b').read_text()=='A' and (tmp_path/'c').read_text()=='B'

def test_rename_collision_remains_pending_and_is_reported(tmp_path):
    a=tmp_path/'a'; b=tmp_path/'b'; a.write_text('A'); b.write_text('B')
    store=staging.StagingStore(); store.add(_change(staging.ChangeType.RENAME,a,new_name='b'))
    result=store.apply_all(); assert result.failed == 1 and result.failures and a.exists() and b.read_text()=='B' and store.count()==1

def test_rename_target_staged_for_delete_is_safe(tmp_path, monkeypatch):
    trash=tmp_path/'trash'; trash.mkdir()
    a=tmp_path/'a'; b=tmp_path/'b'; a.write_text('A'); b.write_text('B')
    
    def trash_file(p):
        dest=trash/p.name; p.rename(dest); return dest
    monkeypatch.setattr(history,'move_to_trash',trash_file)
    store=staging.StagingStore(); store.add(_change(staging.ChangeType.RENAME,a,new_name='b')); store.add(_change(staging.ChangeType.DELETE,b))
    result=store.apply_all(); assert result.failed == 0 and (tmp_path/'b').read_text()=='A'

def test_load_missing_or_corrupt_clears_memory_but_preserves_old_disk(tmp_path):
    old=tmp_path/'old'; new=tmp_path/'new'; old.mkdir(); new.mkdir()
    store=staging.StagingStore(); store.set_sd_root(old); original=old/'x'; store.add(_change(staging.ChangeType.DELETE,original))
    old_pending=old/staging.PENDING_FILE; saved=old_pending.read_text()
    assert store.load_from_disk(new) is False and store.count()==0 and old_pending.read_text()==saved
    store.add(_change(staging.ChangeType.DELETE,original)); saved=old_pending.read_text(); (new/staging.PENDING_FILE).write_text('{bad')
    assert store.load_from_disk(new) is False and store.count()==0 and old_pending.read_text()==saved

def test_trash_names_remain_unique_across_counter_restart(tmp_path, monkeypatch):
    trash=tmp_path/'trash'; trash.mkdir(); monkeypatch.setattr(history,'trash_dir',lambda:trash)
    import itertools
    monkeypatch.setattr(history,'_trash_counter',itertools.count())
    first=tmp_path/'same.wav'; first.write_text('1'); dest1=history.move_to_trash(first)
    monkeypatch.setattr(history,'_trash_counter',itertools.count())
    second=tmp_path/'same.wav'; second.write_text('2'); dest2=history.move_to_trash(second)
    assert dest1 != dest2 and dest1.read_text()=='1' and dest2.read_text()=='2'

def test_swap_cycle_is_rejected_without_mutation(tmp_path):
    a=tmp_path/'a'; b=tmp_path/'b'; a.write_text('A'); b.write_text('B')
    store=staging.StagingStore(); store.add(_change(staging.ChangeType.RENAME,a,new_name='b')); store.add(_change(staging.ChangeType.RENAME,b,new_name='a'))
    result=store.apply_all()
    assert result.failed == 2 and a.read_text()=='A' and b.read_text()=='B' and store.count()==2

def test_case_only_rename_and_rejected_collision(tmp_path):
    a=tmp_path/'Name'; a.write_text('A')
    store=staging.StagingStore(); store.add(_change(staging.ChangeType.RENAME,a,new_name='name'))
    result=store.apply_all()
    assert result.failed == 0 and (tmp_path/'name').read_text()=='A'

def test_failed_staged_delete_does_not_overwrite_rename_target(tmp_path, monkeypatch):
    a=tmp_path/'a'; b=tmp_path/'b'; a.write_text('A'); b.write_text('B')
    def fail(_): raise OSError('trash unavailable')
    # _apply imports history dynamically; patch the exact module currently in sys.modules.
    monkeypatch.setattr(sys.modules['app.core.history'], 'move_to_trash', fail)
    store=staging.StagingStore(); store.add(_change(staging.ChangeType.RENAME,a,new_name='b')); store.add(_change(staging.ChangeType.DELETE,b))
    result=store.apply_all()
    assert result.failed == 2 and a.read_text()=='A' and b.read_text()=='B' and store.count()==2

def test_pending_store_switch_a_b_a_isolated(tmp_path):
    a=tmp_path/'A'; b=tmp_path/'B'; a.mkdir(); b.mkdir()
    store=staging.StagingStore(); pa=a/'a.wav'; pb=b/'b.wav'
    store.set_sd_root(a); store.add(_change(staging.ChangeType.DELETE,pa))
    store.load_from_disk(b); assert store.count()==0
    store.add(_change(staging.ChangeType.DELETE,pb)); store.load_from_disk(a)
    assert store.count()==1 and store.get_all()[0].file_path==pa

def test_corrupt_pending_file_is_backed_up_before_autosave(tmp_path):
    root=tmp_path/'B'; root.mkdir(); pending=root/staging.PENDING_FILE; pending.write_text('{corrupt')
    store=staging.StagingStore(); assert store.load_from_disk(root) is False
    store.add(_change(staging.ChangeType.DELETE, root/'x.wav'))
    backups=list(root.glob(staging.PENDING_FILE+'.corrupt*'))
    assert backups and backups[0].read_text()=='{corrupt'
    assert pending.read_text() != '{corrupt'

def test_trash_restore_same_name_across_two_sessions(tmp_path, monkeypatch):
    trash=tmp_path/'trash'; trash.mkdir(); monkeypatch.setattr(history,'trash_dir',lambda:trash)
    original=tmp_path/'same.wav'; original.write_text('first'); one=history.move_to_trash(original)
    original.write_text('second'); two=history.move_to_trash(original)
    assert one != two and one.read_text()=='first' and two.read_text()=='second'
    history.restore_from_trash(one, original)
    assert original.read_text()=='first' and two.read_text()=='second'


def _unused_delete_blocker():
    source=(ROOT/'app/modules/batch_hub.py').read_text(encoding='utf-8')
    tree=ast.parse(source)
    node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='unused_sample_deletion_block_reason')
    ns={'Path':Path,'Optional':__import__('typing').Optional,'__package__':'app.modules'}
    exec(compile(ast.Module(body=[node],type_ignores=[]),str(ROOT/'app/modules/batch_hub.py'),'exec'),ns)
    return ns[node.name]

def test_unused_delete_rechecks_malformed_or_unreadable_xml(tmp_path, monkeypatch):
    from types import SimpleNamespace
    blocker=_unused_delete_blocker(); root=tmp_path/'SD'; (root/'SONGS').mkdir(parents=True)
    xml=root/'SONGS'/'bad.XML'; xml.write_text('<song>')
    index=SimpleNamespace(scan_errors=[],root_path=root)
    assert blocker(index,root) and xml.exists()
    xml.write_text('<song/>')
    real_read=Path.read_text
    def fail_xml(self,*args,**kwargs):
        if self==xml: raise OSError('denied')
        return real_read(self,*args,**kwargs)
    monkeypatch.setattr(Path,'read_text',fail_xml)
    assert blocker(index,root) and xml.exists()

def test_unused_delete_blocked_by_scan_errors():
    from types import SimpleNamespace
    root=Path('.')
    assert _unused_delete_blocker()(SimpleNamespace(scan_errors=['bad']),root)


def test_xml_edit_and_rename_combine_in_either_order(tmp_path):
    for rename_first in (True, False):
        root = tmp_path / str(rename_first); root.mkdir()
        path = root / 'song.XML'; path.write_text('<song>old</song>')
        store = staging.StagingStore()
        rename = _change(staging.ChangeType.RENAME, path, new_name='renamed.XML')
        edit = _change(staging.ChangeType.XML_EDIT, path, new_content='<song>new</song>')
        for change in ((rename, edit) if rename_first else (edit, rename)):
            store.add(change)
        assert store.count() == 1
        result = store.apply_all()
        assert result.failed == 0
        assert (root / 'renamed.XML').read_text() == '<song>new</song>'
        assert not path.exists()


def test_export_does_not_claim_pending_delete_was_applied(tmp_path):
    root = tmp_path / 'source'; dest = tmp_path / 'dest'
    root.mkdir(); dest.mkdir()
    source = root / 'gone.wav'; source.write_text('keep')
    store = staging.StagingStore(); store.set_sd_root(root)
    store.add(_change(staging.ChangeType.DELETE, source))
    report = store.apply_all(dest)
    assert report.success == 0 and report.failed == 1
    assert source.exists() and store.count() == 1


def test_autosave_serializes_latest_state_once_per_add(tmp_path, monkeypatch):
    root = tmp_path / 'card'; root.mkdir()
    store = staging.StagingStore(); store.set_sd_root(root)
    calls = []
    original = store.save_to_disk
    def counted(path):
        calls.append(path)
        return original(path)
    monkeypatch.setattr(store, 'save_to_disk', counted)
    store.add(_change(staging.ChangeType.DELETE, root / 'a'))
    store.add(_change(staging.ChangeType.DELETE, root / 'b'))
    assert len(calls) == 2
    data = (root / staging.PENDING_FILE).read_text()
    assert 'a' in data and 'b' in data


def test_pending_rename_replacement_preserves_staged_xml(tmp_path):
    root = tmp_path / 'replace'; root.mkdir()
    path = root / 'song.XML'; path.write_text('<song>old</song>')
    store = staging.StagingStore()
    store.add(_change(staging.ChangeType.RENAME, path, new_name='first.XML'))
    store.add(_change(staging.ChangeType.RENAME, path, new_name='second.XML', new_content='<song>edit</song>'))
    store.add(_change(staging.ChangeType.RENAME, path, new_name='final.XML'))
    result = store.apply_all()
    assert result.failed == 0
    assert (root / 'final.XML').read_text() == '<song>edit</song>'
    assert not (root / 'first.XML').exists() and not (root / 'second.XML').exists()


def test_add_many_persists_batch_once_with_all_pending_items(tmp_path, monkeypatch):
    root = tmp_path / 'batch'; root.mkdir()
    store = staging.StagingStore(); store.set_sd_root(root)
    calls = []
    original = store.save_to_disk
    def counted(path):
        calls.append(path)
        original(path)
    monkeypatch.setattr(store, 'save_to_disk', counted)
    store.add_many([_change(staging.ChangeType.DELETE, root / f'{n}.wav') for n in range(50)])
    assert len(calls) == 1
    restored = staging.StagingStore()
    assert restored.load_from_disk(root) is True and restored.count() == 50
