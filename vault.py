"""Archivio cifrato: AES-256-GCM, chiave derivata dalla master password con scrypt.

Il file contiene solo salt, parametri scrypt, nonce e testo cifrato: senza master password
non è leggibile e ogni modifica viene rilevata (GCM autentica tutto).
"""
from __future__ import annotations

import base64
import hmac
import json
import os
import shutil
import time
import uuid

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

FORMAT = 1
AAD = b"cassaforte/1"
KDF_N, KDF_R, KDF_P = 2 ** 16, 8, 1


class VaultError(Exception):
    pass


class WrongPassword(VaultError):
    pass


class CorruptVault(VaultError):
    pass


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def _derive(password: str, salt: bytes, n=KDF_N, r=KDF_R, p=KDF_P) -> bytes:
    return Scrypt(salt=salt, length=32, n=n, r=r, p=p).derive(password.encode("utf-8"))


def new_entry(**kw) -> dict:
    now = time.time()
    e = dict(id=uuid.uuid4().hex, title="", username="", password="", url="", notes="",
             category="", fav=False, created=now, modified=now)
    e.update(kw)
    return e


class Vault:
    def __init__(self, path: str):
        self.path = path
        self.entries: list[dict] = []
        self._key: bytes | None = None
        self._kdf: dict | None = None

    # ---- stato ----
    @property
    def exists(self) -> bool:
        return os.path.isfile(self.path)

    @property
    def backup_path(self) -> str:
        return self.path + ".bak"

    @property
    def unlocked(self) -> bool:
        return self._key is not None

    # ---- ciclo di vita ----
    def create(self, master: str):
        salt = os.urandom(16)
        self._key = _derive(master, salt)
        self._kdf = dict(n=KDF_N, r=KDF_R, p=KDF_P, salt=_b64(salt))
        self.entries = []
        self._drop_backup()
        self.save()

    def unlock(self, master: str):
        try:
            with open(self.path, encoding="utf-8") as f:
                doc = json.load(f)
            kdf = doc["kdf"]
            salt = base64.b64decode(kdf["salt"])
            nonce = base64.b64decode(doc["nonce"])
            data = base64.b64decode(doc["data"])
            if doc.get("format") != FORMAT:
                raise CorruptVault("Versione del file non supportata.")
            n, r, p = int(kdf["n"]), int(kdf["r"]), int(kdf["p"])
            # i parametri arrivano dal file: senza limiti un file manipolato potrebbe esaurire la memoria
            if not (2 ** 14 <= n <= 2 ** 18 and n & (n - 1) == 0 and 1 <= r <= 8 and 1 <= p <= 2):
                raise CorruptVault("Parametri di cifratura non validi.")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise CorruptVault("Il file dell'archivio è illeggibile o danneggiato.") from exc
        key = _derive(master, salt, n, r, p)
        try:
            plain = AESGCM(key).decrypt(nonce, data, AAD)
        except InvalidTag as exc:
            raise WrongPassword("Master password errata.") from exc
        try:
            self.entries = json.loads(plain.decode("utf-8"))["entries"]
        except (ValueError, KeyError) as exc:
            raise CorruptVault("Il contenuto dell'archivio è danneggiato.") from exc
        self._key, self._kdf = key, dict(n=n, r=r, p=p, salt=kdf["salt"])

    def lock(self):
        self._key = None
        self.entries = []

    def verify(self, master: str) -> bool:
        salt = base64.b64decode(self._kdf["salt"])
        k = _derive(master, salt, self._kdf["n"], self._kdf["r"], self._kdf["p"])
        return hmac.compare_digest(k, self._key)

    def change_master(self, new_master: str):
        salt = os.urandom(16)
        self._key = _derive(new_master, salt)
        self._kdf = dict(n=KDF_N, r=KDF_R, p=KDF_P, salt=_b64(salt))
        self.save()
        self._drop_backup()        # la copia precedente è cifrata con la VECCHIA master password

    def _drop_backup(self):
        try:
            os.remove(self.backup_path)
        except OSError:
            pass

    def save(self):
        if not self.unlocked:
            raise VaultError("Archivio bloccato.")
        nonce = os.urandom(12)
        plain = json.dumps({"entries": self.entries}, ensure_ascii=False).encode("utf-8")
        doc = dict(format=FORMAT, app="cassaforte", kdf=self._kdf, nonce=_b64(nonce),
                   data=_b64(AESGCM(self._key).encrypt(nonce, plain, AAD)))
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(doc))
            f.flush()
            os.fsync(f.fileno())
        if os.path.isfile(self.path):
            shutil.copy2(self.path, self.backup_path)       # copia di sicurezza dell'ultima versione valida
        os.replace(tmp, self.path)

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
