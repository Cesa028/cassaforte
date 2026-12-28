"""Rilevazione dei dispositivi con Cassaforte in rete, con il servizio mDNS già incluso in Windows (dnsapi.dll).

Funziona solo mentre è aperta la schermata «Trasferisci». L'annuncio contiene il nome del dispositivo, un identificativo
casuale nuovo ogni volta e se c'è un archivio da inviare: niente altro.
"""
from __future__ import annotations

import ctypes
import os
import socket
import sys
import threading
import time
from ctypes import wintypes as w
from dataclasses import dataclass

from transfer import clean_name, is_lan

SERVICE = "_cassaforte._tcp.local"
PENDING = 9506                       # DNS_REQUEST_PENDING
TYPE_PTR = 12
REFRESH_S = 5
MISSES = 3                           # giri di ricerca senza risposta prima di togliere un dispositivo


@dataclass(frozen=True)
class Device:
    id: str
    name: str
    addresses: tuple                 # ((ip, porta), ...): un PC può avere più schede di rete
    has_vault: bool


class _Instance(ctypes.Structure):
    _fields_ = [("name", w.LPWSTR), ("host", w.LPWSTR), ("ip4", ctypes.POINTER(ctypes.c_ubyte * 4)), ("ip6", ctypes.c_void_p),
                ("port", w.WORD), ("priority", w.WORD), ("weight", w.WORD), ("count", w.DWORD),
                ("keys", ctypes.POINTER(w.LPWSTR)), ("values", ctypes.POINTER(w.LPWSTR)), ("interface", w.DWORD)]


class _Record(ctypes.Structure):     # DNS_RECORDW: serve solo la parte iniziale e il nome dei record PTR
    pass


_Record._fields_ = [("next", ctypes.POINTER(_Record)), ("name", w.LPWSTR), ("type", w.WORD), ("length", w.WORD),
                    ("flags", w.DWORD), ("ttl", w.DWORD), ("reserved", w.DWORD), ("ptr", w.LPWSTR)]


class _Cancel(ctypes.Structure):
    _fields_ = [("reserved", ctypes.c_void_p)]


if sys.platform == "win32":
    _ON_INSTANCE = ctypes.WINFUNCTYPE(None, w.DWORD, ctypes.c_void_p, ctypes.POINTER(_Instance))
    _ON_RECORDS = ctypes.WINFUNCTYPE(None, w.DWORD, ctypes.c_void_p, ctypes.POINTER(_Record))

    class _Register(ctypes.Structure):
        _fields_ = [("version", w.ULONG), ("interface", w.ULONG), ("instance", ctypes.POINTER(_Instance)),
                    ("callback", _ON_INSTANCE), ("context", ctypes.c_void_p), ("credentials", w.HANDLE), ("unicast", w.BOOL)]

    class _Browse(ctypes.Structure):
        _fields_ = [("version", w.ULONG), ("interface", w.ULONG), ("query", w.LPCWSTR), ("callback", _ON_RECORDS),
                    ("context", ctypes.c_void_p)]

    class _Resolve(ctypes.Structure):
        _fields_ = [("version", w.ULONG), ("interface", w.ULONG), ("query", w.LPWSTR), ("callback", _ON_INSTANCE),
                    ("context", ctypes.c_void_p)]

    _dns = ctypes.WinDLL("dnsapi")
    _dns.DnsServiceConstructInstance.restype = ctypes.POINTER(_Instance)
    _dns.DnsServiceConstructInstance.argtypes = [w.LPCWSTR, w.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, w.WORD, w.WORD, w.WORD,
                                                 w.DWORD, ctypes.POINTER(w.LPCWSTR), ctypes.POINTER(w.LPCWSTR)]
    _dns.DnsServiceFreeInstance.argtypes = [ctypes.POINTER(_Instance)]
    _dns.DnsServiceFreeInstance.restype = None
    _dns.DnsServiceRegister.argtypes = [ctypes.POINTER(_Register), ctypes.c_void_p]
    _dns.DnsServiceDeRegister.argtypes = [ctypes.POINTER(_Register), ctypes.c_void_p]
    _dns.DnsServiceBrowse.argtypes = [ctypes.POINTER(_Browse), ctypes.POINTER(_Cancel)]
    _dns.DnsServiceBrowseCancel.argtypes = [ctypes.POINTER(_Cancel)]
    _dns.DnsServiceResolve.argtypes = [ctypes.POINTER(_Resolve), ctypes.POINTER(_Cancel)]
    _dns.DnsRecordListFree = _dns.DnsFree
    _dns.DnsRecordListFree.argtypes = [ctypes.c_void_p, ctypes.c_int]
    _dns.DnsRecordListFree.restype = None

# Windows può usare richieste e funzioni anche dopo l'annullamento: restano in memoria finché il programma è aperto.
_keep: list = []


class Discovery:
    """Annuncia questo dispositivo e cerca gli altri. `changed(lista)` arriva da un thread di Windows."""

    def __init__(self, name: str, port: int, has_vault: bool, changed):
        self.id = os.urandom(8).hex()
        self._changed = changed
        self._lock = threading.Lock()
        self._found: dict[str, list] = {}             # nome del servizio -> [Device, giri a vuoto]
        self._resolving: dict[str, float] = {}        # Windows ripete lo stesso annuncio molte volte al secondo
        self._closed = threading.Event()
        self._registration = None
        if sys.platform != "win32":
            return
        if port:
            self._announce(clean_name(name), port, has_vault)
        threading.Thread(target=self._loop, daemon=True).start()

    def _announce(self, name, port, has_vault):
        props = {"id": self.id, "v": "1", "n": name, "s": "1" if has_vault else "0"}
        keys = (w.LPCWSTR * len(props))(*props)
        values = (w.LPCWSTR * len(props))(*props.values())
        host = os.environ.get("COMPUTERNAME") or socket.gethostname()      # senza modifiche: Windows risponde solo a questo nome
        inst = _dns.DnsServiceConstructInstance(f"Cassaforte-{self.id}.{SERVICE}", f"{host}.local", None, None, port, 0, 0,
                                                len(props), keys, values)
        if not inst:
            return

        def done(_status, _ctx, instance):
            if instance:
                _dns.DnsServiceFreeInstance(instance)
        req = _Register(1, 0, inst, _ON_INSTANCE(done), None, None, False)
        _keep.append((req, inst))
        if _dns.DnsServiceRegister(ctypes.byref(req), None) == PENDING:
            self._registration = req

    def _loop(self):
        while not self._closed.is_set():
            cancel = _Cancel()
            req = _Browse(1, 0, SERVICE, _ON_RECORDS(self._records), None)
            _keep.append((req, cancel))
            started = _dns.DnsServiceBrowse(ctypes.byref(req), ctypes.byref(cancel)) == PENDING
            self._closed.wait(REFRESH_S)
            if started:
                _dns.DnsServiceBrowseCancel(ctypes.byref(cancel))
            with self._lock:
                gone = [k for k, v in self._found.items() if v[1] >= MISSES]
                for k in gone:
                    del self._found[k]
                for v in self._found.values():
                    v[1] += 1
            if gone:
                self._notify()

    def _records(self, _status, _ctx, records):
        names, r = [], records
        while r:
            rec = r.contents
            if rec.type == TYPE_PTR and rec.ptr:
                names.append((rec.ptr, rec.ttl))
            r = rec.next
        if records:
            _dns.DnsRecordListFree(records, 1)
        for full, ttl in names:
            if self._closed.is_set() or self.id in full or not full.lower().endswith(SERVICE):
                continue
            if ttl == 0:
                with self._lock:
                    known = self._found.pop(full, None)
                if known:
                    self._notify()
            else:
                self._resolve(full)

    def _resolve(self, full):
        now = time.monotonic()
        with self._lock:
            if now - self._resolving.get(full, -REFRESH_S) < REFRESH_S - 1:
                return
            self._resolving[full] = now
        def done(status, _ctx, instance):
            if not instance:
                return
            data = self._read(instance.contents) if status == 0 else None
            _dns.DnsServiceFreeInstance(instance)
            if data and not self._closed.is_set():
                threading.Thread(target=self._add, args=(full, *data), daemon=True).start()      # cercare gli indirizzi può richiedere tempo
        cancel = _Cancel()
        req = _Resolve(1, 0, full, _ON_INSTANCE(done), None)
        _keep.append((req, cancel))
        _dns.DnsServiceResolve(ctypes.byref(req), ctypes.byref(cancel))

    def _read(self, inst):
        props = {inst.keys[i]: inst.values[i] or "" for i in range(min(inst.count, 16)) if inst.keys[i]}
        if not props.get("id") or props["id"] == self.id or props.get("v") != "1" or not inst.port:
            return None
        return props, ".".join(map(str, inst.ip4.contents)) if inst.ip4 else "", inst.host or "", inst.port

    def _add(self, full, props, ip, host, port):
        ips = [ip]
        try:                                          # Windows ne riporta uno solo, magari di una scheda non collegata
            ips += [a[4][0] for a in socket.getaddrinfo(host, None, socket.AF_INET)]
        except (OSError, UnicodeError):
            pass
        ips = tuple((i, port) for i in dict.fromkeys(ips) if is_lan(i))
        if not ips or self._closed.is_set():
            return
        device = Device(props["id"][:64], clean_name(props.get("n")), ips, props.get("s") == "1")
        with self._lock:
            before = self._found.get(full)
            self._found[full] = [device, 0]
        if before is None or before[0] != device:
            self._notify()

    def _notify(self):
        if self._closed.is_set():
            return
        with self._lock:
            devices = sorted({v[0].id: v[0] for v in self._found.values()}.values(), key=lambda d: d.name.lower())
        self._changed(devices)

    def close(self):
        self._closed.set()
        if self._registration is not None:
            _dns.DnsServiceDeRegister(ctypes.byref(self._registration), None)
            self._registration = None
