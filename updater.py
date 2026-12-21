"""Aggiornamenti: controlla l'ultima release su GitHub, scarica l'installer, ne verifica l'integrità e lo avvia.

Si connette SOLO quando l'utente preme «Cerca aggiornamenti». Non invia né legge dati dell'archivio:
la richiesta contiene soltanto un User-Agent fisso. L'integrità dell'installer si basa su HTTPS verso GitHub,
sul controllo che indirizzo e nome del file siano esattamente quelli attesi e sull'impronta SHA-256 pubblicata da GitHub.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlsplit

from common import APP_VERSION

REPO = "Cesa028/cassaforte"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
ALLOWED_HOSTS = ("api.github.com", "github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com")
MAX_SIZE = 300 * 1024 * 1024
USER_AGENT = "Cassaforte-updater"
_VERSION = re.compile(r"^v?(\d{1,3})\.(\d{1,3})\.(\d{1,3})$")
_DIGEST = re.compile(r"^sha256:([0-9a-f]{64})$")


class UpdateError(Exception):
    """Errore comprensibile da mostrare all'utente."""


class Cancelled(UpdateError):
    pass


@dataclass(frozen=True)
class Update:
    version: str
    name: str
    url: str
    size: int
    sha256: str
    notes_url: str


def parse_version(text) -> tuple | None:
    m = _VERSION.match(str(text or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def _host_ok(url: str, allow_http=False) -> bool:
    p = urlsplit(url)
    if p.scheme != "https" and not (allow_http and p.scheme == "http"):
        return False
    h = (p.hostname or "").lower()
    return h in ALLOWED_HOSTS or (allow_http and p.scheme == "http")


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    """Segue i reindirizzamenti di GitHub, ma solo verso HTTPS su host di GitHub."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _host_ok(newurl):
            raise UpdateError("Indirizzo di download non attendibile.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url: str, allow_http=False, timeout=15):
    if not _host_ok(url, allow_http):
        raise UpdateError("Indirizzo di download non attendibile.")
    opener = urllib.request.build_opener(_SafeRedirect)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/octet-stream, application/json"})
    try:
        return opener.open(req, timeout=timeout)
    except urllib.error.HTTPError as exc:
        raise UpdateError("GitHub ha risposto con un errore (%s). Riprova più tardi." % exc.code) from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise UpdateError("Non riesco a contattare GitHub. Controlla la connessione a Internet.") from exc


def _get_json(url: str) -> dict:
    with _open(url) as r:
        raw = r.read(2_000_000)
    try:
        doc = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        raise UpdateError("La risposta di GitHub non è valida.") from exc
    if not isinstance(doc, dict):
        raise UpdateError("La risposta di GitHub non è valida.")
    return doc


def pick_update(doc: dict, current: str = APP_VERSION) -> Update | None:
    """Dal JSON di una release ricava l'aggiornamento, oppure None se non è più nuova. Controlla tutto ciò che si scarica."""
    if doc.get("draft") or doc.get("prerelease"):
        return None
    tag = str(doc.get("tag_name", ""))
    new, cur = parse_version(tag), parse_version(current)
    if new is None or cur is None:
        raise UpdateError("Numero di versione non riconosciuto.")
    if new <= cur:
        return None
    ver = ".".join(map(str, new))
    name = f"Cassaforte-Setup-{ver}.exe"
    expected = f"https://github.com/{REPO}/releases/download/{tag}/{name}"
    for a in doc.get("assets") or []:
        if a.get("name") != name:
            continue
        size, m = a.get("size"), _DIGEST.match(str(a.get("digest", "")))
        if a.get("browser_download_url") != expected or not isinstance(size, int) or not 0 < size <= MAX_SIZE or not m:
            raise UpdateError("La release non contiene un installer verificabile: scaricalo dal sito del progetto.")
        return Update(ver, name, expected, size, m.group(1), doc.get("html_url") or RELEASES_PAGE)
    raise UpdateError("La nuova versione non ha un installer per Windows.")


def check(current: str = APP_VERSION, fetch=_get_json) -> Update | None:
    return pick_update(fetch(API_LATEST), current)


def download(u: Update, dest_dir: str | None = None, progress=None, cancelled=None, allow_http=False) -> str:
    """Scarica l'installer e controlla dimensione e SHA-256. Restituisce il percorso del file verificato."""
    dest_dir = dest_dir or tempfile.mkdtemp(prefix="cassaforte-update-")
    path = os.path.join(dest_dir, u.name)
    part = path + ".part"
    h, got = hashlib.sha256(), 0
    try:
        with _open(u.url, allow_http, timeout=30) as r, open(part, "wb") as f:
            while chunk := r.read(256 * 1024):
                if cancelled and cancelled():
                    raise Cancelled("Scaricamento annullato.")
                got += len(chunk)
                if got > u.size:
                    raise UpdateError("Il file scaricato è più grande del previsto: non lo installo.")
                f.write(chunk)
                h.update(chunk)
                if progress:
                    progress(got, u.size)
        if got != u.size or not hmac.compare_digest(h.hexdigest(), u.sha256):
            raise UpdateError("Il file scaricato è incompleto o alterato: non lo installo.")
        os.replace(part, path)
        return path
    except OSError as exc:
        raise UpdateError("Non riesco a scaricare l'aggiornamento (%s)." % (exc.strerror or exc)) from exc
    finally:
        if os.path.exists(part):
            try:
                os.remove(part)
            except OSError:
                pass


def install_dir() -> str | None:
    """Cartella dell'app se è quella compilata (exe), altrimenti None (avvio da sorgente)."""
    return os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, "frozen", False) else None


def can_write(folder: str | None) -> bool:
    if not folder:
        return False
    try:
        with tempfile.NamedTemporaryFile(dir=folder):
            return True
    except OSError:
        return False


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def launch_installer(setup: str, target_dir: str, sha256: str | None = None):
    """Avvia l'installer in silenzio sulla cartella dell'app; chiude l'app e la riapre a fine installazione."""
    if not re.fullmatch(r"Cassaforte-Setup-\d+\.\d+\.\d+\.exe", os.path.basename(setup)) or not os.path.isfile(setup):
        raise UpdateError("File di aggiornamento non valido.")
    try:
        if sha256 and not hmac.compare_digest(_sha256_file(setup), sha256):      # di nuovo, subito prima di avviarlo
            raise UpdateError("Il file di aggiornamento è cambiato dopo il download: non lo avvio.")
    except OSError as exc:
        raise UpdateError("Non riesco a leggere l'aggiornamento (%s)." % (exc.strerror or exc)) from exc
    args = [setup, "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS", f"/DIR={target_dir}", "/RELAUNCH=1"]
    flags = getattr(subprocess, "DETACHED_PROCESS", 8) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
    try:
        subprocess.Popen(args, close_fds=True, creationflags=flags)
    except OSError as exc:
        raise UpdateError("Non riesco ad avviare l'installer (%s)." % (exc.strerror or exc)) from exc
