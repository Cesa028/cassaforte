"""Archivio cifrato (formato 2).

Un'unica chiave dati casuale (DK, 256 bit) cifra tutto con AES-256-GCM. La DK viene "avvolta" (cifrata) da due
chiavi indipendenti, entrambe derivate con scrypt:
  - la master password dell'utente;
  - la chiave di recupero (mostrata una sola volta all'utente; nel file resta solo cifrata dentro l'archivio).
Né la master password né la DK sono mai scritte su disco. Cambiare password o chiave ruota la DK, così una vecchia
copia del file con la vecchia password non apre più i dati correnti.
"""
from __future__ import annotations

import base64
import binascii
import hmac
import json
import os
import secrets
import shutil
import time
import uuid

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

FORMAT = 2
AAD_V1 = b"cassaforte/1"
AAD_DATA = b"cassaforte/2/data"
AAD_MASTER = b"cassaforte/2/wrap/master"
AAD_RECOVERY = b"cassaforte/2/wrap/recovery"
AAD_PASSKEY = b"cassaforte/2/wrap/passkey"
KDF_N, KDF_R, KDF_P = 2 ** 16, 8, 1
RK_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
RK_LEN = 30


class VaultError(Exception):
    pass


class WrongPassword(VaultError):
    pass


class WrongRecoveryKey(WrongPassword):
    pass


class CorruptVault(VaultError):
    pass


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def _derive(secret: str, salt: bytes, n=KDF_N, r=KDF_R, p=KDF_P) -> bytes:
    return Scrypt(salt=salt, length=32, n=n, r=r, p=p).derive(secret.encode("utf-8"))


def _check_kdf(kdf: dict):
    """Parametri letti dal file: vanno limitati, altrimenti un file manipolato potrebbe esaurire la memoria."""
    try:
        n, r, p = int(kdf["n"]), int(kdf["r"]), int(kdf["p"])
        salt = base64.b64decode(kdf["salt"])
    except (KeyError, ValueError, TypeError, binascii.Error) as exc:
        raise CorruptVault("Il file dell'archivio è illeggibile o danneggiato.") from exc
    if not (2 ** 14 <= n <= 2 ** 18 and n & (n - 1) == 0 and 1 <= r <= 8 and 1 <= p <= 2) or len(salt) < 8:
        raise CorruptVault("Parametri di cifratura non validi.")
    return n, r, p, salt


def generate_recovery_key() -> str:
    """30 caratteri base32 (150 bit) in 6 gruppi da 5: ABCDE-FGHIJ-..."""
    return "-".join("".join(secrets.choice(RK_ALPHABET) for _ in range(5)) for _ in range(6))


def normalize_recovery_key(text: str) -> str:
    return "".join(ch for ch in (text or "").upper() if ch in RK_ALPHABET)


def new_account(**kw) -> dict:
    """Un account (sottovoce) di un sito: etichetta, credenziali e codici di recupero [{code, used}]."""
    a = dict(id=uuid.uuid4().hex, label="", username="", password="", codes=[])
    a.update(kw)
    return a


CARD_TYPES = {"credit": "Carta di credito", "debit": "Carta di debito", "bancomat": "Bancomat"}
CARD_FIELDS = ("type", "bank", "number", "holder", "expiry", "cvc", "key6", "pin")


def new_card(**kw) -> dict:
    """Dati di una carta (credito, debito, bancomat). Tutto è facoltativo tranne il numero, che chiede l'interfaccia."""
    c = dict(type="credit", bank="", number="", holder="", expiry="", cvc="", key6="", pin="")
    c.update({k: v for k, v in kw.items() if k in CARD_FIELDS})
    return c


def is_card(e: dict) -> bool:
    return e.get("kind") == "card" and isinstance(e.get("card"), dict)


def card_last4(e: dict) -> str:
    digits = "".join(ch for ch in str(e.get("card", {}).get("number", "")) if ch.isdigit())
    return digits[-4:]


def new_entry(**kw) -> dict:
    """Una voce (un sito) con uno o più account. `username`/`password` sono accettati per comodità
    e creano il primo account."""
    now = time.time()
    legacy = {k: kw.pop(k) for k in ("username", "password") if k in kw}
    e = dict(id=uuid.uuid4().hex, kind="login", title="", url="", notes="", category="", fav=False,
             created=now, modified=now, accounts=[])
    e.update(kw)
    if legacy and not e["accounts"]:
        e["accounts"] = [new_account(**legacy)]
    return e


def migrate(e: dict) -> bool:
    """Porta una voce del vecchio formato (utente/password piatti) al formato con account."""
    changed = False
    if "accounts" not in e:
        has = e.get("username") or e.get("password")
        e["accounts"] = [new_account(username=e.get("username", ""), password=e.get("password", ""))] if has else []
        changed = True
    for k in ("username", "password"):
        if k in e:
            del e[k]
            changed = True
    for a in e["accounts"]:
        for k in ("id", "label", "username", "password", "codes"):
            if k not in a:
                a[k] = uuid.uuid4().hex if k == "id" else ([] if k == "codes" else "")
                changed = True
        a["codes"] = [c if isinstance(c, dict) else dict(code=str(c), used=False) for c in a["codes"]]
    return changed


class Vault:
    def __init__(self, path: str):
        self.path = path
        self.entries: list[dict] = []
        self.recovery_key: str | None = None
        self.icons: dict = {}                 # dominio -> {png: base64, t: quando}; cifrate come tutto il resto
        self.upgraded = False                 # True se l'archivio era del formato 1 ed è stato convertito
        self._dk: bytes | None = None
        self._mkdf: dict | None = None        # parametri scrypt della master (con salt)
        self._mkek: bytes | None = None       # chiave derivata dalla master (serve per riavvolgere la DK)
        self._mwrap: dict | None = None
        self._rwrap: dict | None = None
        self.passkey: dict | None = None      # {id, salt, secret} in base64; vive solo dentro il contenuto cifrato
        self._pwrap: dict | None = None

    # ---- stato ----
    @property
    def exists(self) -> bool:
        return os.path.isfile(self.path)

    @property
    def backup_path(self) -> str:
        return self.path + ".bak"

    @property
    def unlocked(self) -> bool:
        return self._dk is not None

    def _read(self) -> dict:
        try:
            with open(self.path, encoding="utf-8") as f:
                doc = json.load(f)
            if not isinstance(doc, dict):
                raise ValueError
            return doc
        except (OSError, ValueError) as exc:
            raise CorruptVault("Il file dell'archivio è illeggibile o danneggiato.") from exc

    def has_recovery_wrap(self) -> bool:
        """True se il file contiene una chiave di recupero (si legge senza sbloccare)."""
        try:
            return bool(self._read().get("wraps", {}).get("recovery"))
        except (VaultError, AttributeError):
            return False

    # ---- avvolgimento della chiave dati ----
    def _set_dk(self, dk: bytes):
        nonce = os.urandom(12)
        self._mwrap = dict(kdf=self._mkdf, nonce=_b64(nonce), data=_b64(AESGCM(self._mkek).encrypt(nonce, dk, AAD_MASTER)))
        self._rwrap = None
        if self.recovery_key:
            salt = os.urandom(16)
            kek = _derive(normalize_recovery_key(self.recovery_key), salt)
            rn = os.urandom(12)
            self._rwrap = dict(kdf=dict(n=KDF_N, r=KDF_R, p=KDF_P, salt=_b64(salt)), nonce=_b64(rn),
                               data=_b64(AESGCM(kek).encrypt(rn, dk, AAD_RECOVERY)))
        self._pwrap = None
        if self.passkey:
            pn = os.urandom(12)
            self._pwrap = dict(id=self.passkey["id"], salt=self.passkey["salt"], nonce=_b64(pn),
                               data=_b64(AESGCM(base64.b64decode(self.passkey["secret"])).encrypt(pn, dk, AAD_PASSKEY)))
        self._dk = dk

    def _rotate(self, new_master: str | None = None, new_recovery: bool = False):
        """Nuova DK (e, se richiesto, nuova master o nuova chiave di recupero) e salvataggio."""
        if new_master is not None:
            salt = os.urandom(16)
            self._mkdf = dict(n=KDF_N, r=KDF_R, p=KDF_P, salt=_b64(salt))
            self._mkek = _derive(new_master, salt)
        if new_recovery:
            self.recovery_key = generate_recovery_key()
        self._set_dk(os.urandom(32))
        self.save()
        self._drop_backup()        # la copia precedente è avvolta con la VECCHIA password/chiave

    # ---- ciclo di vita ----
    def create(self, master: str):
        salt = os.urandom(16)
        self._mkdf = dict(n=KDF_N, r=KDF_R, p=KDF_P, salt=_b64(salt))
        self._mkek = _derive(master, salt)
        self.recovery_key = generate_recovery_key()
        self.entries = []
        self._drop_backup()
        self._set_dk(os.urandom(32))
        self.save()

    def _load_payload(self, doc: dict, dk: bytes):
        try:
            plain = AESGCM(dk).decrypt(base64.b64decode(doc["nonce"]), base64.b64decode(doc["data"]), AAD_DATA)
            payload = json.loads(plain.decode("utf-8"))
            icons = payload.get("icons")
            pk = payload.get("passkey")
            if not (isinstance(pk, dict) and all(isinstance(pk.get(k), str) for k in ("id", "salt", "secret", "mkek"))):
                pk = None
            return payload["entries"], payload.get("recovery_key"), icons if isinstance(icons, dict) else {}, pk
        except (InvalidTag, KeyError, ValueError, TypeError, binascii.Error) as exc:
            raise CorruptVault("Il contenuto dell'archivio è danneggiato.") from exc

    def unlock(self, master: str):
        doc = self._read()
        fmt = doc.get("format")
        if fmt == 1:
            return self._unlock_v1(doc, master)
        if fmt != FORMAT:
            raise CorruptVault("Versione del file non supportata.")
        try:
            m = doc["wraps"]["master"]
            n, r, p, salt = _check_kdf(m["kdf"])
            nonce, data = base64.b64decode(m["nonce"]), base64.b64decode(m["data"])
        except (KeyError, TypeError, ValueError, binascii.Error) as exc:
            raise CorruptVault("Il file dell'archivio è illeggibile o danneggiato.") from exc
        kek = _derive(master, salt, n, r, p)
        try:
            dk = AESGCM(kek).decrypt(nonce, data, AAD_MASTER)
        except InvalidTag as exc:
            raise WrongPassword("Master password errata.") from exc
        entries, rk, icons, pk = self._load_payload(doc, dk)
        self.entries, self.recovery_key, self.icons, self.passkey = entries, rk, icons, pk
        self._mkdf, self._mkek, self._dk = dict(m["kdf"]), kek, dk
        self._mwrap, self._rwrap = m, doc["wraps"].get("recovery")
        self._pwrap = doc["wraps"].get("passkey") if pk else None
        if pk and not self._pwrap:           # file riscritto da un'app che non conosce la passkey (es. Android): la ripristina
            self._set_dk(dk)
            self.save()
        if any([migrate(e) for e in self.entries]):        # voci create da una versione precedente
            self.save()

    def _unlock_v1(self, doc: dict, master: str):
        """Archivio del formato 1 (chiave derivata direttamente dalla master): si apre e si converte."""
        try:
            n, r, p, salt = _check_kdf(doc["kdf"])
            nonce, data = base64.b64decode(doc["nonce"]), base64.b64decode(doc["data"])
        except (KeyError, TypeError, ValueError, binascii.Error) as exc:
            raise CorruptVault("Il file dell'archivio è illeggibile o danneggiato.") from exc
        key = _derive(master, salt, n, r, p)
        try:
            plain = AESGCM(key).decrypt(nonce, data, AAD_V1)
            entries = json.loads(plain.decode("utf-8"))["entries"]
        except InvalidTag as exc:
            raise WrongPassword("Master password errata.") from exc
        except (ValueError, KeyError) as exc:
            raise CorruptVault("Il contenuto dell'archivio è danneggiato.") from exc
        self.entries, self.recovery_key = entries, None
        for e in self.entries:
            migrate(e)
        self._mkdf, self._mkek = dict(n=n, r=r, p=p, salt=doc["kdf"]["salt"]), key
        self._set_dk(os.urandom(32))
        self.save()
        self.upgraded = True

    def reset_with_recovery(self, recovery_key: str, new_master: str):
        """Password dimenticata: apre l'archivio con la chiave di recupero e imposta una nuova master password."""
        doc = self._read()
        if doc.get("format") != FORMAT:
            raise VaultError("Questo archivio non ha una chiave di recupero.")
        rw = doc.get("wraps", {}).get("recovery")
        if not rw:
            raise VaultError("Questo archivio non ha una chiave di recupero.")
        norm = normalize_recovery_key(recovery_key)
        if len(norm) != RK_LEN:
            raise WrongRecoveryKey("Chiave di recupero non corretta.")
        try:
            n, r, p, salt = _check_kdf(rw["kdf"])
            nonce, data = base64.b64decode(rw["nonce"]), base64.b64decode(rw["data"])
        except (KeyError, TypeError, ValueError, binascii.Error) as exc:
            raise CorruptVault("Il file dell'archivio è illeggibile o danneggiato.") from exc
        try:
            dk = AESGCM(_derive(norm, salt, n, r, p)).decrypt(nonce, data, AAD_RECOVERY)
        except InvalidTag as exc:
            raise WrongRecoveryKey("Chiave di recupero non corretta.") from exc
        entries, rk, icons, pk = self._load_payload(doc, dk)
        self.entries, self.recovery_key, self.icons, self.passkey = entries, rk, icons, pk
        for e in self.entries:
            migrate(e)
        self._rotate(new_master=new_master)

    def lock(self):
        self._dk = self._mkek = self._mwrap = self._rwrap = self._pwrap = None
        self.passkey = None
        self.recovery_key = None
        self.entries = []
        self.icons = {}

    def verify(self, master: str) -> bool:
        salt = base64.b64decode(self._mkdf["salt"])
        k = _derive(master, salt, self._mkdf["n"], self._mkdf["r"], self._mkdf["p"])
        return hmac.compare_digest(k, self._mkek)

    def change_master(self, new_master: str):
        self._rotate(new_master=new_master)

    def new_recovery_key(self) -> str:
        """Genera (o sostituisce) la chiave di recupero. La vecchia smette di funzionare."""
        self._rotate(new_recovery=True)
        return self.recovery_key

    # ---- passkey ----
    def passkey_info(self):
        """(id credenziale, sale) se l'archivio si può aprire con una passkey; si legge senza sbloccare."""
        try:
            w = self._read().get("wraps", {}).get("passkey")
            return base64.b64decode(w["id"]), base64.b64decode(w["salt"])
        except (VaultError, KeyError, TypeError, ValueError, binascii.Error):
            return None

    def enable_passkey(self, cred_id: bytes, salt: bytes, secret: bytes):
        if not self.unlocked or self._mkek is None:
            raise VaultError("Archivio bloccato.")
        if len(secret) != 32:
            raise VaultError("Segreto della passkey non valido.")
        self.passkey = dict(id=_b64(cred_id), salt=_b64(salt), secret=_b64(secret))
        self._set_dk(self._dk)
        self.save()

    def disable_passkey(self):
        self.passkey = None
        self._rotate()          # nuova chiave dati: la vecchia avvolta dalla passkey non apre più niente

    def unlock_passkey(self, secret: bytes):
        doc = self._read()
        if doc.get("format") != FORMAT:
            raise CorruptVault("Versione del file non supportata.")
        try:
            w = doc["wraps"]["passkey"]
            nonce, data = base64.b64decode(w["nonce"]), base64.b64decode(w["data"])
            m = doc["wraps"]["master"]
            _check_kdf(m["kdf"])
        except (KeyError, TypeError, ValueError, binascii.Error) as exc:
            raise CorruptVault("Questo archivio non ha una passkey.") from exc
        try:
            dk = AESGCM(secret).decrypt(nonce, data, AAD_PASSKEY)
        except (InvalidTag, ValueError) as exc:
            raise WrongPassword("Passkey non corretta.") from exc
        entries, rk, icons, pk = self._load_payload(doc, dk)
        if not pk:
            raise CorruptVault("Il contenuto dell'archivio è danneggiato.")
        try:
            mkek = base64.b64decode(pk["mkek"])
        except (ValueError, binascii.Error) as exc:
            raise CorruptVault("Il contenuto dell'archivio è danneggiato.") from exc
        self.entries, self.recovery_key, self.icons = entries, rk, icons
        self.passkey = {k: pk[k] for k in ("id", "salt", "secret")}
        self._mkdf, self._mkek, self._dk = dict(m["kdf"]), mkek, dk
        self._mwrap, self._rwrap, self._pwrap = m, doc["wraps"].get("recovery"), w
        if any([migrate(e) for e in self.entries]):
            self.save()

    def save(self):
        if not self.unlocked:
            raise VaultError("Archivio bloccato.")
        nonce = os.urandom(12)
        body = {"entries": self.entries, "recovery_key": self.recovery_key, "icons": self.icons}
        if self.passkey and self._mkek:
            body["passkey"] = dict(self.passkey, mkek=_b64(self._mkek))
        plain = json.dumps(body, ensure_ascii=False).encode("utf-8")
        wraps = dict(master=self._mwrap)
        if self.passkey and self._pwrap:
            wraps["passkey"] = self._pwrap
        if self._rwrap:
            wraps["recovery"] = self._rwrap
        doc = dict(format=FORMAT, app="cassaforte", wraps=wraps, nonce=_b64(nonce),
                   data=_b64(AESGCM(self._dk).encrypt(nonce, plain, AAD_DATA)))
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(doc))
            f.flush()
            os.fsync(f.fileno())
        if os.path.isfile(self.path):
            shutil.copy2(self.path, self.backup_path)       # copia di sicurezza dell'ultima versione valida
        os.replace(tmp, self.path)

    def _drop_backup(self):
        try:
            os.remove(self.backup_path)
        except OSError:
            pass

    def restore_backup(self):
        shutil.copy2(self.backup_path, self.path)

    # ---- voci ----
    def categories(self) -> list[str]:
        return sorted({e["category"] for e in self.entries if e.get("category")}, key=str.lower)

    def add(self, e: dict):
        self.entries.append(e)
        self.save()

    def update(self, e: dict):
        e["modified"] = time.time()
        self.save()

    def remove(self, e: dict) -> int:
        i = self.entries.index(e)
        del self.entries[i]
        self.save()
        return i

    def insert(self, i: int, e: dict):
        self.entries.insert(i, e)
        self.save()
