import json, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest
from vault import Vault, WrongPassword, CorruptVault, new_entry
from generator import generate, strength


def mk(tmp):
    return Vault(os.path.join(tmp, "v.vault"))


def test_roundtrip_and_wrong_password(tmp_path):
    v = mk(tmp_path); v.create("Master-Password-1")
    v.add(new_entry(title="Gmail", password="s3cr€t è"))
    raw = open(v.path, encoding="utf-8").read()
    assert "Gmail" not in raw and "s3cr" not in raw
    w = mk(tmp_path)
    with pytest.raises(WrongPassword):
        w.unlock("sbagliata")
    w.unlock("Master-Password-1")
    assert w.entries[0]["password"] == "s3cr€t è"


def test_tamper_detected(tmp_path):
    v = mk(tmp_path); v.create("pw-pw-pw-pw"); v.add(new_entry(title="x"))
    d = json.load(open(v.path)); d["data"] = d["data"][:-6] + "AAAAAA"
    json.dump(d, open(v.path, "w"))
    with pytest.raises((WrongPassword, CorruptVault)):
        mk(tmp_path).unlock("pw-pw-pw-pw")


def test_garbage_file(tmp_path):
    p = tmp_path / "v.vault"; p.write_text("non json")
    with pytest.raises(CorruptVault):
        Vault(str(p)).unlock("x")


def test_change_master_and_backup(tmp_path):
    v = mk(tmp_path); v.create("old-old-old-1"); v.add(new_entry(title="a"))
    assert v.verify("old-old-old-1") and not v.verify("zzz")
    v.change_master("new-new-new-2")
    assert not os.path.isfile(v.backup_path)      # la copia con la vecchia password non deve restare
    w = mk(tmp_path); w.unlock("new-new-new-2"); assert w.entries[0]["title"] == "a"
    with pytest.raises(WrongPassword):
        mk(tmp_path).unlock("old-old-old-1")


def test_generator():
    for _ in range(50):
        p = generate(12, avoid_ambiguous=True)
        assert len(p) == 12 and any(c.isdigit() for c in p) and any(c.isupper() for c in p)
        assert not set(p) & set("O0oIl1|")
    assert generate(3, True, False, False, False) .islower()
    assert strength("")[0] == -1 and strength("password1")[0] == 0 and strength(generate(24))[0] == 4


def test_kdf_params_bounded(tmp_path):
    v = mk(tmp_path); v.create("pw-pw-pw-pw-1")
    d = json.load(open(v.path)); d["kdf"]["n"] = 2 ** 30
    json.dump(d, open(v.path, "w"))
    with pytest.raises(CorruptVault):
        mk(tmp_path).unlock("pw-pw-pw-pw-1")


def test_old_backup_removed_after_master_change(tmp_path):
    v = mk(tmp_path); v.create("old-old-old-1"); v.add(new_entry(title="a"))
    assert os.path.isfile(v.backup_path)
    v.change_master("new-new-new-2")
    assert not os.path.isfile(v.backup_path)


def test_safe_url(tmp_path):
    os.environ["CASSAFORTE_HOME"] = str(tmp_path)
    from common import safe_url
    assert safe_url("github.com") == "https://github.com"
    assert safe_url("http://x.it/a?b=1") == "http://x.it/a?b=1"
    for bad in ("file:///C:/Windows/System32/calc.exe", "javascript:alert(1)", "ms-msdt:/id", "\\\\server\\share\\x.exe",
                "C:\\Windows\\System32\\calc.exe", "ftp://x.it", "", "   ", "https://"):
        assert safe_url(bad) is None, bad
