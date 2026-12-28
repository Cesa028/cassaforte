"""Trasferimento dell'archivio tra due dispositivi della stessa rete (protocollo in docs/trasferimento.md).

I due dispositivi si scambiano chiavi usa e getta (ECDH P-384) e mostrano lo stesso codice a 6 cifre: solo se l'utente
lo conferma su entrambi l'archivio parte, cifrato con AES-256-GCM. L'archivio è comunque già cifrato con la master
password, che non viene mai inviata. Qui non c'è interfaccia: gli eventi arrivano dal thread di rete.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import ipaddress
import json
import os
import socket
import threading
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_der_public_key

VERSION = 1
PORT, PORT_TRIES = 47820, 10
MAX_FILE = 64 * 1024 * 1024
MAX_HELLO = 4096
CHUNK = 256 * 1024
MAX_FRAME = CHUNK + 64
AAD = b"cassaforte/transfer/1"
CONNECT_S, HANDSHAKE_S, CONFIRM_S, IDLE_S = 5, 10, 120, 30

SEND, RECEIVE = "send", "receive"
_CONFIRM, _REJECT, _META, _DATA, _APPLIED, _ERROR = b"C", b"X", b"M", b"D", b"K", b"E"
_REFUSALS = {"busy": "L'altro dispositivo sta già facendo un trasferimento.",
             "empty": "Sull'altro dispositivo non c'è ancora un archivio da inviare.",
             "version": "I due dispositivi hanno versioni diverse di Cassaforte: aggiornale entrambe."}


class TransferError(Exception):
    """Errore comprensibile da mostrare all'utente."""


class Cancelled(TransferError):
    """Annullato qui: non serve nessun messaggio."""


# ---- utilità ----
def join(label: str, *parts: bytes) -> bytes:
    """Ogni parte è preceduta dalla lunghezza (2 byte), così campi diversi non possono confondersi."""
    return b"".join(len(p).to_bytes(2, "big") + p for p in (label.encode(), *parts))


def clean_name(text) -> str:
    name = "".join(c for c in str(text or "") if c.isprintable()).strip()[:40]
    return name or "Dispositivo"


def device_name() -> str:
    return clean_name(os.environ.get("COMPUTERNAME") or socket.gethostname())


def is_lan(ip: str) -> bool:
    """Solo indirizzi IPv4 privati (rete di casa): niente Internet e niente VPN tipo Tailscale (100.64.0.0/10)."""
    try:
        a = ipaddress.IPv4Address(ip)
    except ValueError:
        return False
    return a.is_loopback or any(a in ipaddress.IPv4Network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def parse_address(text: str):
    """«192.168.1.20» o «192.168.1.20:47821» -> (ip, porta), altrimenti None."""
    ip, sep, port = text.strip().partition(":")
    if not is_lan(ip) or (sep and not (port.isascii() and port.isdigit() and 0 < int(port) < 65536)):
        return None
    return ip, int(port) if sep else PORT


def local_addresses() -> list[str]:
    try:
        found = socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        return []
    return [ip for ip in found if is_lan(ip) and not ip.startswith("127.")]


def commitment(key: bytes, nonce: bytes) -> bytes:
    return hashlib.sha256(join("Cassaforte-commit-v1", key, nonce)).digest()


def short_code(transcript: bytes) -> str:
    h = hashlib.sha256(join("Cassaforte-code-v1", transcript)).digest()
    return f"{int.from_bytes(h[:6], 'big') % 1_000_000:06d}"


def session_keys(shared: bytes, transcript: bytes) -> tuple[bytes, bytes]:
    """(chiave di chi inizia, chiave di chi risponde)."""
    k = HKDF(algorithm=hashes.SHA256(), length=64, salt=transcript, info=b"Cassaforte-keys-v1").derive(shared)
    return k[:32], k[32:]


def _load_key(der: bytes) -> ec.EllipticCurvePublicKey:
    key = load_der_public_key(der)
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP384R1):
        raise ValueError
    return key


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


# ---- una connessione ----
class Session:
    """Un trasferimento con un altro dispositivo. `run` gira in un thread; confirm() e cancel() si chiamano da fuori."""

    def __init__(self, sock: socket.socket, name: str):
        self.sock, self.name = sock, clean_name(name)
        self.peer, self.code, self.sending = "", "", False
        self._buf = bytearray()
        self._tx = self._rx = b""
        self._ntx = self._nrx = 0
        self._accepted, self._cancelled = threading.Event(), threading.Event()
        sock.settimeout(0.2)

    def confirm(self):
        self._accepted.set()

    def cancel(self):
        self._cancelled.set()

    def close(self):
        """Chiude lasciando all'altro il tempo di leggere l'ultimo messaggio (chiudere con dati non letti lo scarterebbe)."""
        try:
            self.sock.shutdown(socket.SHUT_WR)
            end = time.monotonic() + 1
            while time.monotonic() < end and self.sock.recv(65536):
                pass
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass

    # -- cornici: 4 byte di lunghezza + contenuto
    def _send_frame(self, data: bytes):
        view = memoryview(len(data).to_bytes(4, "big") + data)
        end = time.monotonic() + IDLE_S
        try:
            while view:
                if self._cancelled.is_set():
                    raise Cancelled()
                try:
                    view = view[self.sock.send(view):]
                    end = time.monotonic() + IDLE_S
                except TimeoutError:
                    if time.monotonic() > end:
                        raise TransferError("L'altro dispositivo non risponde più.") from None
        except OSError as exc:
            raise TransferError("La connessione si è interrotta.") from exc

    def _poll_frame(self, limit: int):
        """Prossima cornice completa, oppure None se entro 0,2 secondi non è arrivata."""
        if self._cancelled.is_set():
            raise Cancelled()
        while True:
            if len(self._buf) >= 4:
                n = int.from_bytes(self._buf[:4], "big")
                if n > limit:
                    raise TransferError("L'altro dispositivo ha inviato dati non validi.")
                if len(self._buf) >= 4 + n:
                    out = bytes(self._buf[4:4 + n])
                    del self._buf[:4 + n]
                    return out
            try:
                data = self.sock.recv(65536)
            except TimeoutError:
                return None
            except OSError as exc:
                raise TransferError("La connessione si è interrotta.") from exc
            if not data:
                raise TransferError("L'altro dispositivo ha chiuso il collegamento.")
            self._buf += data

    def _recv_frame(self, limit: int, seconds: float) -> bytes:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            size = len(self._buf)
            f = self._poll_frame(limit)
            if f is not None:
                return f
            if len(self._buf) != size and limit > MAX_HELLO:
                end = time.monotonic() + seconds          # qualcosa sta arrivando: rete lenta, non ferma
        raise TransferError("L'altro dispositivo non risponde.")

    def _send(self, kind: bytes, body: bytes = b""):
        nonce = self._ntx.to_bytes(12, "big")
        self._ntx += 1
        self._send_frame(AESGCM(self._tx).encrypt(nonce, kind + body, AAD))

    def _open(self, frame: bytes) -> tuple[bytes, bytes]:
        nonce = self._nrx.to_bytes(12, "big")
        self._nrx += 1
        try:
            plain = AESGCM(self._rx).decrypt(nonce, frame, AAD)
        except (InvalidTag, ValueError) as exc:
            raise TransferError("Il collegamento non è sicuro: trasferimento annullato.") from exc
        kind, body = plain[:1], plain[1:]
        if kind == _REJECT:
            raise TransferError(f"Trasferimento annullato su {self.peer}.")
        if kind == _ERROR:
            raise TransferError(f"{self.peer} non ha accettato l'archivio: il suo è rimasto com'era.")
        return kind, body

    def _recv(self, expected: bytes) -> bytes:
        kind, body = self._open(self._recv_frame(MAX_FRAME, IDLE_S))
        if kind != expected:
            raise TransferError("L'altro dispositivo ha inviato dati non validi.")
        return body

    # -- accordo sulle chiavi
    @staticmethod
    def _parse(raw: bytes) -> dict:
        try:
            doc = json.loads(raw.decode("utf-8"))
        except ValueError as exc:
            raise TransferError("L'altro dispositivo ha inviato dati non validi.") from exc
        if not isinstance(doc, dict):
            raise TransferError("L'altro dispositivo ha inviato dati non validi.")
        if "error" in doc:
            raise TransferError(_REFUSALS.get(str(doc["error"]), "L'altro dispositivo ha rifiutato il collegamento."))
        return doc

    def _finish(self, private, peer_key: bytes, frames: tuple, initiator: bool):
        try:
            shared = private.exchange(ec.ECDH(), _load_key(peer_key))
        except Exception as exc:                      # chiave malformata o di un altro tipo
            raise TransferError("L'altro dispositivo ha inviato dati non validi.") from exc
        t = hashlib.sha256(join("Cassaforte-transfer-v1", *frames)).digest()
        a, b = session_keys(shared, t)
        self._tx, self._rx = (a, b) if initiator else (b, a)
        self.code = short_code(t)

    @staticmethod
    def _new_key():
        k = ec.generate_private_key(ec.SECP384R1())
        return k, k.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo), os.urandom(32)

    def start(self, action: str):
        """Chi ha scelto l'altro dispositivo: `action` dice se da qui l'archivio si invia o si riceve."""
        private, key, nonce = self._new_key()
        f1 = json.dumps(dict(app="cassaforte", v=VERSION, name=self.name, action=action,
                             commit=_b64(commitment(key, nonce)))).encode()
        self._send_frame(f1)
        f2 = self._recv_frame(MAX_HELLO, HANDSHAKE_S)
        doc = self._parse(f2)
        f3 = json.dumps(dict(key=_b64(key), nonce=_b64(nonce))).encode()
        try:
            peer_key, peer_nonce = base64.b64decode(doc["key"], validate=True), base64.b64decode(doc["nonce"], validate=True)
        except (KeyError, TypeError, ValueError, binascii.Error) as exc:
            raise TransferError("L'altro dispositivo ha inviato dati non validi.") from exc
        if len(peer_nonce) != 32:
            raise TransferError("L'altro dispositivo ha inviato dati non validi.")
        self.peer, self.sending = clean_name(doc.get("name")), action == SEND
        self._send_frame(f3)
        self._finish(private, peer_key, (f1, f2, f3), True)

    def refuse(self, reason: str):
        self._send_frame(json.dumps(dict(error=reason)).encode())

    def answer(self, can_send: bool):
        """Chi è stato scelto. L'altro si è già impegnato sulla sua chiave: non può sceglierla per pilotare il codice."""
        f1 = self._recv_frame(MAX_HELLO, HANDSHAKE_S)
        doc = self._parse(f1)
        if doc.get("app") != "cassaforte" or doc.get("action") not in (SEND, RECEIVE):
            raise TransferError("L'altro dispositivo ha inviato dati non validi.")
        if doc.get("v") != VERSION:
            self.refuse("version")
            raise TransferError(_REFUSALS["version"])
        if doc["action"] == RECEIVE and not can_send:
            self.refuse("empty")
            raise TransferError("Qui non c'è ancora un archivio da inviare.")
        private, key, nonce = self._new_key()
        f2 = json.dumps(dict(v=VERSION, name=self.name, key=_b64(key), nonce=_b64(nonce))).encode()
        self._send_frame(f2)
        f3 = self._recv_frame(MAX_HELLO, HANDSHAKE_S)
        try:
            rev = self._parse(f3)
            peer_key, peer_nonce = base64.b64decode(rev["key"], validate=True), base64.b64decode(rev["nonce"], validate=True)
            commit = base64.b64decode(doc["commit"], validate=True)
        except (KeyError, TypeError, ValueError, binascii.Error) as exc:
            raise TransferError("L'altro dispositivo ha inviato dati non validi.") from exc
        if not hmac.compare_digest(commitment(peer_key, peer_nonce), commit):
            raise TransferError("Il collegamento non è sicuro: trasferimento annullato.")
        self.peer, self.sending = clean_name(doc.get("name")), doc["action"] == RECEIVE
        self._finish(private, peer_key, (f1, f2, f3), False)

    # -- conferma e trasferimento
    def wait_confirmations(self):
        """Ritorna solo quando il codice è stato confermato qui e sull'altro dispositivo."""
        end, sent, peer_ok = time.monotonic() + CONFIRM_S, False, False
        while not (sent and peer_ok):
            if time.monotonic() > end:
                raise TransferError("Tempo scaduto: il codice non è stato confermato su entrambi i dispositivi.")
            if self._accepted.is_set() and not sent:
                self._send(_CONFIRM)
                sent = True
                continue                              # se l'altro aveva già confermato, il prossimo messaggio è già l'archivio
            if peer_ok:                               # manca solo la conferma qui: intanto si nota se l'altro annulla
                f = self._poll_frame(MAX_FRAME)
                if f is not None:
                    self._open(f)
                    raise TransferError("L'altro dispositivo ha inviato dati non validi.")
                continue
            f = self._poll_frame(MAX_FRAME)
            if f is not None:
                if self._open(f)[0] != _CONFIRM:
                    raise TransferError("L'altro dispositivo ha inviato dati non validi.")
                peer_ok = True

    def send_file(self, data: bytes, progress=None):
        self._send(_META, json.dumps(dict(size=len(data), sha256=hashlib.sha256(data).hexdigest())).encode())
        for i in range(0, len(data), CHUNK):
            self._send(_DATA, data[i:i + CHUNK])
            if progress:
                progress(min(i + CHUNK, len(data)), len(data))
        self._recv(_APPLIED)

    def receive_file(self, apply, progress=None):
        """Riceve l'archivio e chiama apply(bytes), che lo controlla e lo mette al posto di quello attuale."""
        try:
            meta = json.loads(self._recv(_META))
            size, digest = meta["size"], str(meta["sha256"])
            if not isinstance(size, int) or not 0 < size <= MAX_FILE:
                raise ValueError
        except (KeyError, TypeError, ValueError) as exc:
            raise TransferError("L'altro dispositivo ha inviato dati non validi.") from exc
        data = bytearray()
        while len(data) < size:
            part = self._recv(_DATA)
            if not part or len(data) + len(part) > size:
                raise TransferError("L'altro dispositivo ha inviato dati non validi.")
            data += part
            if progress:
                progress(len(data), size)
        if not hmac.compare_digest(hashlib.sha256(data).hexdigest(), digest):
            raise TransferError("L'archivio ricevuto è incompleto: il tuo è rimasto com'era.")
        try:
            result = apply(bytes(data))
        except Exception:
            self._quietly(_ERROR)
            raise
        self._quietly(_APPLIED)                       # l'archivio è già a posto: se l'altro è sparito non cambia nulla
        return result

    def _quietly(self, kind: bytes):
        try:
            self._cancelled.clear()
            self._send(kind)
        except (TransferError, ValueError):
            pass

    def say_goodbye(self):
        if self._tx:
            self._quietly(_REJECT)


class Transfer:
    """Tiene aperto il dispositivo finché la schermata è visibile: ascolta, si collega e gestisce un trasferimento per volta.

    `events` riceve (nome, dati): code(session), working(session), progress(int, int), done(session, risultato),
    failed(testo). Tutti arrivano dal thread di rete.
    """

    def __init__(self, name: str, can_send: bool, read_vault, apply_vault, events):
        self.name, self.can_send = name, can_send
        self._read, self._apply, self._events = read_vault, apply_vault, events
        self._gate = threading.Lock()
        self._busy = self._closed = self._stop = False
        self._session: Session | None = None
        self.port = 0
        self._server = self._listen()
        if self._server:
            threading.Thread(target=self._accept, daemon=True).start()

    def _listen(self):
        for port in range(PORT, PORT + PORT_TRIES):
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                s.bind(("0.0.0.0", port))
                s.listen(4)
                self.port = port
                return s
            except OSError:
                s.close()
        return None                                   # si può comunque scegliere l'altro dispositivo da qui

    def _claim(self) -> bool:
        with self._gate:
            if self._busy or self._closed:
                return False
            self._busy, self._stop = True, False
            return True

    def _accept(self):
        while not self._closed:
            try:
                sock, (ip, _) = self._server.accept()
            except OSError:
                return
            if not is_lan(ip):
                sock.close()
                continue
            if not self._claim():
                threading.Thread(target=self._refuse_busy, args=(Session(sock, self.name),), daemon=True).start()
                continue
            threading.Thread(target=self._run, args=(Session(sock, self.name), None), daemon=True).start()

    @staticmethod
    def _refuse_busy(s: Session):
        try:
            s._recv_frame(MAX_HELLO, HANDSHAKE_S)
            s.refuse("busy")
        except TransferError:
            pass
        s.close()

    def connect(self, addresses: tuple, name: str, action: str) -> bool:
        if not self._claim():
            return False

        def go():
            sock = None
            for address in addresses[:4]:
                try:
                    sock = socket.create_connection(address, CONNECT_S)
                    break
                except OSError:
                    continue
            if sock is None:
                self._release()
                if not self._closed and not self._stop:
                    self._events("failed", f"Non riesco a raggiungere {name}. Prova a scegliere questo dispositivo da {name}: "
                                 "a volte il firewall lascia passare solo in un verso.")
                return
            self._run(Session(sock, self.name), action)
        threading.Thread(target=go, daemon=True).start()
        return True

    def _release(self):
        with self._gate:
            self._busy, self._session = False, None

    def _run(self, s: Session, action: str | None):
        shown = action is not None                    # un collegamento in arrivo che fallisce subito non disturba l'utente
        event = None
        try:
            with self._gate:
                self._session = s
                if self._closed or self._stop:
                    raise Cancelled()
            if action:
                s.start(action)
            else:
                s.answer(self.can_send)
            shown = True
            self._events("code", s)
            s.wait_confirmations()
            self._events("working", s)
            progress = lambda got, total: self._events("progress", got, total)      # noqa: E731
            if s.sending:
                s.send_file(self._read(), progress)
                result = None
            else:
                result = s.receive_file(self._apply, progress)
            event = ("done", s, result)
        except Cancelled:
            s.say_goodbye()
        except TransferError as exc:
            s.say_goodbye()
            event = ("failed", str(exc)) if shown else None
        except Exception as exc:  # noqa: BLE001 - archivio non valido o disco pieno: il testo è già per l'utente se è VaultError
            s.say_goodbye()
            from vault import VaultError
            event = ("failed", str(exc) if isinstance(exc, VaultError) else "Non riesco a leggere o scrivere l'archivio.")
        self._release()
        if event and (not self._closed or event[0] == "done"):
            self._events(*event)
        s.close()

    def cancel(self):
        with self._gate:
            s, self._stop = self._session, True       # vale anche mentre ci si sta ancora collegando
        if s:
            s.cancel()

    def close(self):
        with self._gate:
            self._closed = True
            s = self._session
        if self._server:
            self._server.close()
        if s:
            s.cancel()
