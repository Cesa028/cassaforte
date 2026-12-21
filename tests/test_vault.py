import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest
import base64
from vault import Vault, WrongPassword, CorruptVault, VaultError, new_entry, new_account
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
    assert w.entries[0]["accounts"][0]["password"] == "s3cr€t è"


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
    d = json.load(open(v.path)); d["wraps"]["master"]["kdf"]["n"] = 2 ** 30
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


def test_legacy_entries_migrate_to_accounts(tmp_path):
    v = mk(tmp_path); v.create("pw-pw-pw-pw-9")
    v.entries.append(dict(id="old1", title="Vecchia", username="mario", password="pw1", url="x.it", notes="",
                          category="Web", fav=False, created=1.0, modified=1.0))
    v.entries.append(dict(id="old2", title="Solo nota", username="", password="", url="", notes="n",
                          category="", fav=False, created=1.0, modified=1.0))
    v.save()
    w = mk(tmp_path); w.unlock("pw-pw-pw-pw-9")
    e = w.entries[0]
    assert "username" not in e and "password" not in e
    assert e["accounts"][0]["username"] == "mario" and e["accounts"][0]["password"] == "pw1"
    assert e["accounts"][0]["codes"] == [] and e["accounts"][0]["id"]
    assert w.entries[1]["accounts"] == []
    z = mk(tmp_path); z.unlock("pw-pw-pw-pw-9")          # la migrazione è stata salvata
    assert z.entries[0]["accounts"][0]["username"] == "mario"


def test_accounts_and_codes_roundtrip(tmp_path):
    from vault import new_account
    v = mk(tmp_path); v.create("pw-pw-pw-pw-8")
    v.add(new_entry(title="Google", accounts=[
        new_account(label="Personale", username="a@x.it", password="p1", codes=[dict(code="1111", used=True), dict(code="2222", used=False)]),
        new_account(label="Lavoro", username="b@x.it", password="p2")]))
    w = mk(tmp_path); w.unlock("pw-pw-pw-pw-8")
    acc = w.entries[0]["accounts"]
    assert [a["label"] for a in acc] == ["Personale", "Lavoro"]
    assert acc[0]["codes"][0] == dict(code="1111", used=True)
    assert new_entry(title="t", username="u", password="p")["accounts"][0]["username"] == "u"


# ---------------- formato 2: chiave di recupero ----------------
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from vault import WrongRecoveryKey, generate_recovery_key, normalize_recovery_key, AAD_MASTER, AAD_DATA


def test_recovery_key_format():
    k = generate_recovery_key()
    assert len(k) == 35 and k.count("-") == 5 and len(normalize_recovery_key(k)) == 30
    assert normalize_recovery_key(k.lower().replace("-", " ")) == normalize_recovery_key(k)
    assert len({generate_recovery_key() for _ in range(50)}) == 50


def test_reset_password_with_recovery_key(tmp_path):
    v = mk(tmp_path); v.create("master-dimenticata-1"); v.add(new_entry(title="Banca", username="u", password="segreta"))
    rk = v.recovery_key
    assert rk and v.has_recovery_wrap()
    w = mk(tmp_path)
    with pytest.raises(WrongRecoveryKey):
        w.reset_with_recovery("AAAAA-AAAAA-AAAAA-AAAAA-AAAAA-AAAAA", "nuova-master-lunga-2")
    with pytest.raises(WrongRecoveryKey):
        w.reset_with_recovery("troppo-corta", "nuova-master-lunga-2")
    w.reset_with_recovery(rk.lower(), "nuova-master-lunga-2")           # minuscole e trattini non contano
    assert w.entries[0]["accounts"][0]["password"] == "segreta"
    z = mk(tmp_path)
    with pytest.raises(WrongPassword):
        z.unlock("master-dimenticata-1")
    z.unlock("nuova-master-lunga-2")
    assert z.entries[0]["title"] == "Banca" and z.recovery_key != rk     # la chiave di recupero viene rinnovata
    y = mk(tmp_path)
    with pytest.raises(WrongRecoveryKey):                                # la vecchia chiave non vale più
        y.reset_with_recovery(rk, "ancora-un-altra-master-3")


def test_old_copy_and_old_password_cannot_open_new_data(tmp_path):
    """Cambiata la master (es. perché trapelata), una vecchia copia del file non deve aprire i dati attuali."""
    v = mk(tmp_path); v.create("vecchia-master-1"); v.add(new_entry(title="x", password="p"))
    old_copy = json.load(open(v.path))
    v.change_master("nuova-master-lunga-2")
    new_doc = json.load(open(v.path))
    m = old_copy["wraps"]["master"]; kd = m["kdf"]
    kek = Scrypt(salt=base64.b64decode(kd["salt"]), length=32, n=kd["n"], r=kd["r"], p=kd["p"]).derive(b"vecchia-master-1")
    old_dk = AESGCM(kek).decrypt(base64.b64decode(m["nonce"]), base64.b64decode(m["data"]), AAD_MASTER)
    with pytest.raises(InvalidTag):
        AESGCM(old_dk).decrypt(base64.b64decode(new_doc["nonce"]), base64.b64decode(new_doc["data"]), AAD_DATA)


def test_new_recovery_key_invalidates_old_one(tmp_path):
    v = mk(tmp_path); v.create("master-lunga-123"); old = v.recovery_key
    new = v.new_recovery_key()
    assert new != old
    with pytest.raises(WrongRecoveryKey):
        mk(tmp_path).reset_with_recovery(old, "x-master-lunga-9")
    mk(tmp_path).reset_with_recovery(new, "x-master-lunga-9")


def test_secrets_never_written_in_clear(tmp_path):
    v = mk(tmp_path); v.create("MasterSegretissima-42"); v.add(new_entry(title="Sito", username="utente", password="PwUnicaDiProva-77"))
    rk = v.recovery_key
    v.change_master("AltraMaster-Segreta-43")
    v.add(new_entry(title="Altro", password="Seconda-Pw-88"))
    blob = b"".join(open(os.path.join(tmp_path, f), "rb").read() for f in os.listdir(tmp_path))
    for secret in ("MasterSegretissima-42", "AltraMaster-Segreta-43", "PwUnicaDiProva-77", "Seconda-Pw-88", rk, rk.replace("-", ""),
                   "Sito", "utente"):
        assert secret.encode() not in blob, secret


def test_v1_vault_is_upgraded(tmp_path):
    from vault import AAD_V1
    salt = os.urandom(16)
    key = Scrypt(salt=salt, length=32, n=2 ** 16, r=8, p=1).derive(b"master-v1-lunga")
    nonce = os.urandom(12)
    plain = json.dumps({"entries": [dict(id="a", title="Vecchia", username="u", password="p", url="", notes="",
                                         category="", fav=False, created=1.0, modified=1.0)]}).encode()
    doc = dict(format=1, app="cassaforte", kdf=dict(n=2 ** 16, r=8, p=1, salt=base64.b64encode(salt).decode()),
               nonce=base64.b64encode(nonce).decode(), data=base64.b64encode(AESGCM(key).encrypt(nonce, plain, AAD_V1)).decode())
    path = tmp_path / "v.vault"; path.write_text(json.dumps(doc))
    v = Vault(str(path))
    with pytest.raises(WrongPassword):
        v.unlock("sbagliata")
    v.unlock("master-v1-lunga")
    assert v.upgraded and v.recovery_key is None and v.entries[0]["accounts"][0]["username"] == "u"
    assert json.load(open(path))["format"] == 2
    w = Vault(str(path)); w.unlock("master-v1-lunga")
    assert w.entries[0]["title"] == "Vecchia" and not w.has_recovery_wrap()
    rk = w.new_recovery_key()
    z = Vault(str(path)); z.reset_with_recovery(rk, "nuova-master-lunga-7"); assert z.entries[0]["title"] == "Vecchia"


def test_icons_are_encrypted_and_roundtrip(tmp_path):
    v = mk(tmp_path); v.create("pw-icone-lunga-1")
    v.icons["google.com"] = dict(png="iVBORw0KGgoAAAANSUhEUg", t=1)
    v.save()
    raw = open(v.path, "rb").read()
    assert b"google" not in raw and b"iVBOR" not in raw
    w = mk(tmp_path); w.unlock("pw-icone-lunga-1")
    assert w.icons["google.com"]["png"].startswith("iVBOR")
    w.lock()
    assert w.icons == {}
    z = mk(tmp_path); z.reset_with_recovery(v.recovery_key, "nuova-master-lunga-5")
    assert z.icons["google.com"]["t"] == 1


# ---- passkey (segreto finto: la parte Windows Hello non si può automatizzare) ----
def _pk_vault(tmp_path):
    v = Vault(str(tmp_path / "pk.vault"))
    v.create("master-1")
    v.add(new_entry(title="Sito", accounts=[new_account(username="u", password="pw-segreta")]))
    v.save()
    return v


def test_passkey_roundtrip(tmp_path):
    v = _pk_vault(tmp_path)
    secret, cid, salt = os.urandom(32), os.urandom(32), os.urandom(32)
    v.enable_passkey(cid, salt, secret)
    raw = open(v.path, "rb").read()
    assert secret not in raw and base64.b64encode(secret) not in raw      # il segreto non è in chiaro
    w = Vault(v.path)
    assert w.passkey_info() == (cid, salt)
    w.unlock_passkey(secret)
    assert w.entries[0]["accounts"][0]["password"] == "pw-segreta"
    assert w.verify("master-1")                                           # la master resta usabile
    fresh = (cid, os.urandom(32), os.urandom(32))                         # nuovo sale e nuovo segreto (Windows Hello)
    w.change_master("master-2", fresh)                                    # cambio master dopo sblocco con passkey
    x = Vault(v.path)
    x.unlock("master-2")
    assert x.passkey is not None
    y = Vault(v.path)
    with pytest.raises(WrongPassword):
        y.unlock_passkey(secret)                                          # il vecchio segreto non apre più nulla
    y.unlock_passkey(fresh[2])
    assert y.entries[0]["title"] == "Sito"


def test_passkey_wrong_secret_and_disable(tmp_path):
    v = _pk_vault(tmp_path)
    secret = os.urandom(32)
    v.enable_passkey(os.urandom(32), os.urandom(32), secret)
    with pytest.raises(WrongPassword):
        Vault(v.path).unlock_passkey(os.urandom(32))
    v.disable_passkey()
    assert Vault(v.path).passkey_info() is None
    with pytest.raises(VaultError):
        Vault(v.path).unlock_passkey(secret)
    Vault(v.path).unlock("master-1")


def test_recovery_reset_drops_passkey_and_new_recovery_key_keeps_it(tmp_path):
    v = _pk_vault(tmp_path)
    secret = os.urandom(32)
    v.enable_passkey(os.urandom(32), os.urandom(32), secret)
    rk = v.recovery_key
    v.new_recovery_key()
    assert rk != v.recovery_key
    Vault(v.path).unlock_passkey(secret)                                  # nuova chiave di recupero: la passkey resta
    w = Vault(v.path)
    w.reset_with_recovery(v.recovery_key, "nuova-master")
    assert Vault(v.path).passkey_info() is None                           # il reset toglie la passkey
    with pytest.raises(VaultError):
        Vault(v.path).unlock_passkey(secret)


def test_revocation_old_copy_with_old_master_opens_nothing_after_change(tmp_path):
    """La vecchia copia (con vecchia master) contiene chiave di recupero e segreto passkey di allora: nessuno deve aprire il file nuovo."""
    v = _pk_vault(tmp_path)
    secret = os.urandom(32)
    v.enable_passkey(os.urandom(32), os.urandom(32), secret)
    old = open(v.path, "rb").read()
    old_rk = v.recovery_key
    v.change_master("master-nuova-2")
    copy = tmp_path / "vecchia.vault"
    copy.write_bytes(old)
    o = Vault(str(copy)); o.unlock("master-1")
    leaked_rk, leaked_pk = o.recovery_key, o.passkey
    assert leaked_rk == old_rk and leaked_pk is not None
    n = Vault(v.path)
    with pytest.raises(WrongRecoveryKey):
        n.reset_with_recovery(leaked_rk, "x-master-lunga-9")
    with pytest.raises(VaultError):
        Vault(v.path).unlock_passkey(base64.b64decode(leaked_pk["secret"]))
    assert "mkek" not in (leaked_pk or {})


def test_concurrent_saves_keep_vault_readable(tmp_path):
    import threading
    v = _pk_vault(tmp_path)
    errs = []
    def rot():
        try:
            for _ in range(3): v.new_recovery_key()
        except Exception as exc: errs.append(exc)
    def sav():
        try:
            for _ in range(15): v.save()
        except Exception as exc: errs.append(exc)
    ts = [threading.Thread(target=rot), threading.Thread(target=sav)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert not errs
    w = Vault(v.path); w.unlock("master-1")
    assert w.entries[0]["title"] == "Sito"


def test_card_roundtrip_and_encrypted(tmp_path):
    from vault import new_card, is_card, card_last4
    v = Vault(str(tmp_path / "c.vault"))
    v.create("master-1")
    e = new_entry(kind="card", title="Visa", accounts=[], card=new_card(type="debit", number="4111111111111111", holder="MARIO ROSSI",
                                                                       expiry="09/28", cvc="123", pin="4821", key6="654321"))
    v.add(e)
    raw = open(v.path, "rb").read()
    for secret in (b"4111111111111111", b"MARIO ROSSI", b"4821", b"654321"):
        assert secret not in raw
    w = Vault(v.path)
    w.unlock("master-1")
    c = w.entries[0]
    assert is_card(c) and card_last4(c) == "1111" and c["card"]["pin"] == "4821" and c["card"]["type"] == "debit"
    assert new_entry(title="x")["kind"] == "login" and not is_card(new_entry(title="x"))


def test_passkey_restored_if_wrap_lost(tmp_path):
    """Un'altra app (Android) può riscrivere il file senza il terzo avvolgimento: Windows lo ripristina."""
    import json
    v = _pk_vault(tmp_path)
    secret = os.urandom(32)
    v.enable_passkey(os.urandom(32), os.urandom(32), secret)
    doc = json.load(open(v.path, encoding="utf-8"))
    del doc["wraps"]["passkey"]
    json.dump(doc, open(v.path, "w", encoding="utf-8"))
    assert Vault(v.path).passkey_info() is None
    Vault(v.path).unlock("master-1")
    assert Vault(v.path).passkey_info() is not None
    Vault(v.path).unlock_passkey(secret)
