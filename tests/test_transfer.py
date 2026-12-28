"""Trasferimento tra due dispositivi, in locale: protocollo, conferme, errori e sostituzione dell'archivio."""
import json
import os
import queue
import socket
import threading

import pytest

import transfer
from transfer import RECEIVE, SEND, Session, Transfer
from vault import CorruptVault, Vault, new_entry


class Side:
    """Un dispositivo finto: raccoglie gli eventi e conferma il codice quando glielo si chiede."""

    def __init__(self, name, data=b"", apply=None, can_send=True):
        self.q, self.got = queue.Queue(), []
        self.t = Transfer(name, can_send, lambda: data, apply or (lambda d: self.got.append(d) or True), lambda *e: self.q.put(e))

    def next(self, kind, timeout=15):
        while True:
            e = self.q.get(timeout=timeout)
            if e[0] == kind:
                return e
            assert e[0] in ("working", "progress"), e


@pytest.fixture
def pair():
    made = []

    def make(**kw):
        a, b = Side("Telefono", **kw.get("a", {})), Side("PC", **kw.get("b", {}))
        made.extend((a, b))
        return a, b
    yield make
    for s in made:
        s.t.close()


def link(a, b, action):
    assert a.t.connect((("127.0.0.1", b.t.port),), "PC", action)
    return a.next("code")[1], b.next("code")[1]


@pytest.mark.parametrize("action", (SEND, RECEIVE))
def test_transfer_both_ways(pair, action):
    data = os.urandom(700_000)                                 # più blocchi
    a, b = pair(a=dict(data=data), b=dict(data=data))
    sa, sb = link(a, b, action)
    assert sa.code == sb.code and len(sa.code) == 6 and (sa.peer, sb.peer) == ("PC", "Telefono")
    assert sa.sending == (action == SEND) and sb.sending != sa.sending
    sa.confirm()
    sb.confirm()
    a.next("done"), b.next("done")
    assert (b if action == SEND else a).got == [data] and not (a if action == SEND else b).got


@pytest.mark.parametrize("who", (0, 1))
def test_nothing_moves_without_both_confirmations(pair, who):
    a, b = pair(a=dict(data=b"x"))
    s = link(a, b, SEND)
    s[who].confirm()
    with pytest.raises(queue.Empty):
        (a, b)[who].q.get(timeout=1)
    s[1 - who].cancel()
    assert "annullato" in (a, b)[who].next("failed")[1]
    assert not b.got


def test_refusals(pair):
    a, b = pair(b=dict(can_send=False))
    a.t.connect((("127.0.0.1", b.t.port),), "PC", RECEIVE)
    assert "archivio da inviare" in a.next("failed")[1]
    link(a, b, SEND)
    c = Side("Terzo")
    try:
        c.t.connect((("127.0.0.1", b.t.port),), "PC", SEND)
        assert "già facendo" in c.next("failed")[1]
    finally:
        c.t.close()


def test_receiver_error_is_reported(pair):
    def broken(_):
        raise CorruptVault("Il file dell'archivio è illeggibile o danneggiato.")
    a, b = pair(a=dict(data=b"non un archivio"), b=dict(apply=broken))
    for s in link(a, b, SEND):
        s.confirm()
    assert "illeggibile" in b.next("failed")[1] and "rimasto com'era" in a.next("failed")[1]


def test_close_stops_everything(pair):
    a, b = pair(a=dict(data=b"x"))
    link(a, b, SEND)
    b.t.close()
    assert "annullato" in a.next("failed")[1]
    assert b.t._server.fileno() == -1                          # non ascolta più


def _handshake(tamper_reveal=False):
    x, y = socket.socketpair()
    a, b = Session(x, "A"), Session(y, "B")
    if tamper_reveal:
        good = a._new_key
        send, sent = a._send_frame, []

        def swap(frame):
            sent.append(frame)
            if len(sent) == 2:                                 # la chiave rivelata non è quella dell'impegno
                doc = json.loads(frame)
                doc["key"] = transfer._b64(good()[1])
                frame = json.dumps(doc).encode()
            send(frame)
        a._send_frame = swap
    err = []

    def run():
        try:
            a.start(SEND)
        except transfer.TransferError as exc:
            err.append(exc)
    t = threading.Thread(target=run)
    t.start()
    try:
        b.answer(True)
    finally:
        t.join()
    return a, b


def test_key_swapped_after_commitment_is_refused():
    with pytest.raises(transfer.TransferError, match="non è sicuro"):
        _handshake(tamper_reveal=True)


def test_man_in_the_middle_sees_different_codes():
    """Un intruso può fare due accordi separati, ma i codici sui due schermi non coincidono."""
    a, m1 = _handshake()
    m2, b = _handshake()
    assert a.code == m1.code and m2.code == b.code and a.code != b.code


def test_tampered_record_is_refused():
    a, b = _handshake()
    frame = transfer.AESGCM(a._tx).encrypt(bytes(12), b"C", transfer.AAD)
    b.sock.settimeout(1)
    a._send_frame(frame[:-1] + bytes([frame[-1] ^ 1]))
    with pytest.raises(transfer.TransferError, match="non è sicuro"):
        b._recv(b"C")


def test_oversized_and_garbage_input():
    for raw in (b"\xff\xff\xff\xff", b"\x00\x00\x00\x02{]", b"\x00\x00\x00\x02[]", b"GET / HTTP/1.1\r\n\r\n"):
        x, y = socket.socketpair()
        x.sendall(raw)
        with pytest.raises(transfer.TransferError):
            Session(y, "B").answer(True)
        x.close(), y.close()


def test_vectors():
    """Gli stessi valori sono controllati dall'app Android (TransferTest.kt): se cambiano, le due app non si parlano più."""
    t = transfer.hashlib.sha256(transfer.join("Cassaforte-transfer-v1", b"uno", b"due", b"tre")).digest()
    a, b = transfer.session_keys(bytes(range(48)), t)
    assert transfer.commitment(b"chiave", b"n" * 32).hex() == "b2b6df325e18fcb823634dd36a41cea6971e0eb0dc9d5b5a423f274380811239"
    assert transfer.short_code(t) == "393843"
    assert (a.hex(), b.hex()) == ("861159892d76e40a8a74fbd6d604ef77e32c2be0990868266a74a1747b826279", "ab705ea7586a9c56539ac1484d25850978922cb3a1eb38551a5a3ac1fa92dc31")


def test_addresses_and_names():
    assert transfer.parse_address(" 192.168.1.20 ") == ("192.168.1.20", transfer.PORT)
    assert transfer.parse_address("10.0.0.5:47821") == ("10.0.0.5", 47821)
    for bad in ("8.8.8.8", "100.64.0.1", "192.168.1", "192.168.1.2:", "192.168.1.2:99999", "ciao", "", "169.254.1.1"):
        assert transfer.parse_address(bad) is None
    assert transfer.clean_name("Pixel\n<b>\u202e") == "Pixel<b>" and transfer.clean_name("\x00") == "Dispositivo"


# ---- sostituzione dell'archivio ----
MASTER = "frase-molto-lunga-123"


@pytest.fixture
def two(tmp_path):
    """Lo stesso archivio su due dispositivi, tutti e due aperti."""
    a = Vault(str(tmp_path / "a.vault"))
    a.create(MASTER)
    a.add(new_entry(title="Uno", username="u", password="p"))
    b = Vault(str(tmp_path / "b.vault"))
    assert b.replace_with(a.file_bytes()) is False             # primo trasferimento: qui non c'era niente
    b.unlock(MASTER)
    return a, b


def test_first_transfer_keeps_old_archive(tmp_path, two):
    a, _ = two
    c = Vault(str(tmp_path / "c.vault"))
    c.create("un'altra master password")
    c.add(new_entry(title="Vecchia"))
    assert c.replace_with(a.file_bytes()) is False and not c.unlocked and c.entries == []
    c.unlock(MASTER)
    assert [e["title"] for e in c.entries] == ["Uno"]
    c.restore_replaced()
    assert not c.unlocked and not os.path.exists(c.replaced_path)
    c.unlock("un'altra master password")
    assert [e["title"] for e in c.entries] == ["Vecchia"]


def test_same_archive_stays_open(two):
    a, b = two
    b.add(new_entry(title="Due"))
    assert a.replace_with(b.file_bytes()) is True and a.unlocked
    assert [e["title"] for e in a.entries] == ["Uno", "Due"]
    a.add(new_entry(title="Tre"))                              # e si continua a salvare
    a.lock()
    a.unlock(MASTER)
    assert len(a.entries) == 3 and a.verify(MASTER)


def test_new_recovery_key_elsewhere_stays_open(two):
    a, b = two
    rk = b.new_recovery_key()                                  # chiave dati nuova, stessa master
    assert a.replace_with(b.file_bytes()) is True and a.recovery_key == rk
    a.reset_with_recovery(rk, "nuova-master-lunga")


def test_master_changed_elsewhere_must_be_typed(two):
    a, b = two
    b.change_master("nuova-master-lunga")
    assert a.replace_with(b.file_bytes()) is False and not a.unlocked
    a.unlock("nuova-master-lunga")


def test_passkey_survives_a_trip_through_android(two):
    a, b = two
    secret = os.urandom(32)
    a.enable_passkey(b"id", b"s" * 32, secret)
    doc = json.loads(a.file_bytes())
    del doc["wraps"]["passkey"]                                # Android non riscrive questo avvolgimento
    assert a.replace_with(json.dumps(doc).encode()) is True
    a.lock()
    a.unlock_passkey(secret)
    # aperto con la passkey la master non c'è: basta la stessa chiave dati
    assert a.replace_with(json.dumps(doc).encode()) is True and a.passkey


@pytest.mark.parametrize("bad", (b"", b"{}", b"[]", b"\xff\xfe", b'{"format": 1}', b'{"format": 2, "wraps": {"master": {}}}'))
def test_invalid_file_changes_nothing(two, bad):
    a, _ = two
    before = a.file_bytes()
    with pytest.raises(CorruptVault):
        a.replace_with(bad)
    assert a.file_bytes() == before and a.unlocked and not os.path.exists(a.replaced_path)
