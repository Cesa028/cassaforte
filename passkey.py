"""Sblocco con Windows Hello (impronta, volto o PIN).

Windows crea una chiave RSA legata al dispositivo (nel TPM) che si può usare solo dopo la verifica di
Windows Hello. La firma RSA PKCS#1 di un valore fisso è sempre la stessa: da quella si ricava un segreto di
32 byte che avvolge la chiave dati dell'archivio. La chiave privata non esce mai dal TPM e il segreto
non viene scritto in chiaro su disco.
"""
from __future__ import annotations

import asyncio
import os
import sys

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

INFO = b"cassaforte/passkey/v1"


class PasskeyError(Exception):
    """Errore comprensibile da mostrare all'utente."""


class PasskeyCancelled(PasskeyError):
    pass


def _log(exc):
    try:
        from common import log
        log.error("passkey: %r", exc)           # il dettaglio tecnico va nel log, non all'utente
    except Exception:
        pass


def _run(coro):
    return asyncio.run(coro)


async def _aw(op):
    return await op


def available() -> bool:
    if sys.platform != "win32":
        return False
    try:
        from winrt.windows.security.credentials import KeyCredentialManager
        return bool(_run(_aw(KeyCredentialManager.is_supported_async())))
    except Exception:
        return False


def _buf(b: bytes):
    from winrt.windows.storage.streams import DataWriter
    w = DataWriter()
    w.write_bytes(b)
    return w.detach_buffer()


def _raw(buffer) -> bytes:
    from winrt.windows.storage.streams import DataReader
    r = DataReader.from_buffer(buffer)
    out = bytearray(buffer.length)
    r.read_bytes(out)
    return bytes(out)


def _status_error(status) -> PasskeyError:
    name = getattr(status, "name", str(status)).upper()
    if "CANCEL" in name or "PREFERS" in name:
        return PasskeyCancelled("Operazione annullata.")
    if "LOCKED" in name:
        return PasskeyError("Il dispositivo di sicurezza è bloccato. Sblocca Windows Hello e riprova.")
    if "NOT_FOUND" in name:
        return PasskeyError("La passkey non esiste più su questo computer. Usa la master password.")
    return PasskeyError("Windows Hello non è riuscito a confermare la tua identità. Riprova o usa la master password.")


def _secret(signature: bytes, salt: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=INFO).derive(signature)


async def _sign(cred, salt: bytes) -> bytes:
    res = await _aw(cred.request_sign_async(_buf(salt)))
    if getattr(res.status, "name", str(res.status)).upper() != "SUCCESS":
        raise _status_error(res.status)
    return _raw(res.result)


def create(salt: bytes) -> tuple[bytes, bytes]:
    """Crea la chiave in Windows Hello e restituisce (nome credenziale, segreto per `salt`)."""
    from winrt.windows.security.credentials import KeyCredentialCreationOption, KeyCredentialManager
    if not available():
        raise PasskeyError("Questo computer non supporta Windows Hello.")
    name = "Cassaforte-" + os.urandom(8).hex()

    async def go():
        res = await _aw(KeyCredentialManager.request_create_async(name, KeyCredentialCreationOption.FAIL_IF_EXISTS))
        if getattr(res.status, "name", str(res.status)).upper() != "SUCCESS":
            raise _status_error(res.status)
        try:
            return await _sign(res.credential, salt)
        except Exception:
            await _aw(KeyCredentialManager.delete_async(name))      # non lasciare credenziali orfane
            raise
    try:
        sig = _run(go())
    except PasskeyError:
        raise
    except Exception as exc:
        _log(exc)
        raise PasskeyError("Windows Hello non è riuscito a creare la passkey. Riprova o usa la master password.") from exc
    return name.encode(), _secret(sig, salt)


def get_secret(cred_id: bytes, salt: bytes) -> bytes:
    from winrt.windows.security.credentials import KeyCredentialManager
    if not available():
        raise PasskeyError("Questo computer non supporta Windows Hello.")

    async def go():
        res = await _aw(KeyCredentialManager.open_async(cred_id.decode()))
        if getattr(res.status, "name", str(res.status)).upper() != "SUCCESS":
            raise _status_error(res.status)
        return await _sign(res.credential, salt)
    try:
        sig = _run(go())
    except PasskeyError:
        raise
    except Exception as exc:
        _log(exc)
        raise PasskeyError("Windows Hello non è riuscito a usare la passkey. Riprova o usa la master password.") from exc
    return _secret(sig, salt)


def exists(cred_id: bytes) -> bool:
    """False solo se Windows dice che la chiave non è di questo computer (es. archivio arrivato da un altro PC)."""
    try:
        from winrt.windows.security.credentials import KeyCredentialManager
        res = _run(_aw(KeyCredentialManager.open_async(cred_id.decode())))
        return "NOT_FOUND" not in getattr(res.status, "name", str(res.status)).upper()
    except Exception as exc:
        _log(exc)
        return True


def forget(cred_id: bytes):
    """Cancella la chiave da Windows Hello (se non c'è più, nessun problema)."""
    try:
        from winrt.windows.security.credentials import KeyCredentialManager
        _run(_aw(KeyCredentialManager.delete_async(cred_id.decode())))
    except Exception as exc:
        _log(exc)
