"""Icone dei siti: si scaricano dal sito stesso (mai da servizi terzi, che saprebbero quali siti hai) e si salvano CIFRATE nell'archivio.

Protezioni: solo HTTPS; mai verso indirizzi privati o locali (un CSV importato potrebbe contenere indirizzi interni);
dimensioni massime; l'immagine viene sempre ridecodificata e ridimensionata da Qt, non si salva mai il file originale.
"""
from __future__ import annotations

import ipaddress
import re
import socket
import urllib.error
import urllib.request
from urllib.parse import urljoin, urlsplit

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImageReader

from common import safe_url

ICON_PX = 64
MAX_HTML = 300_000
MAX_IMAGE = 500_000
USER_AGENT = "Mozilla/5.0 (compatible; Cassaforte-icons)"
_LINK = re.compile(r"<link\b[^>]*>", re.I)
_ATTR = re.compile(r"""([a-zA-Z-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""")


def host_key(url) -> str | None:
    """Nome di dominio usato come chiave (minuscolo, senza «www.»), oppure None se l'indirizzo non è un sito web valido."""
    u = safe_url(url or "")
    h = urlsplit(u).hostname if u else None
    if not h:
        return None
    h = h.lower()
    return h[4:] if h.startswith("www.") else h


def is_public_host(host: str) -> bool:
    """False per localhost, reti private, link-local e simili (anche se il nome li risolve lì)."""
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return False
    if not infos:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global:
            return False
    return True


def _ok_url(url: str) -> bool:
    p = urlsplit(url)
    return p.scheme == "https" and bool(p.hostname) and p.port in (None, 443) and is_public_host(p.hostname)


class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _ok_url(newurl):
            raise urllib.error.URLError("reindirizzamento non consentito")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _get(url: str, limit: int, timeout=6, truncate=False) -> bytes:
    if not _ok_url(url):
        raise urllib.error.URLError("indirizzo non consentito")
    opener = urllib.request.build_opener(_Redirect)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with opener.open(req, timeout=timeout) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        if truncate:                                   # pagine HTML lunghe: l'icona è dichiarata nell'<head>, all'inizio
            return data[:limit]
        raise ValueError("file troppo grande")
    return data


def find_icon_urls(html: str, base: str) -> list[str]:
    """Indirizzi delle icone dichiarate nella pagina (<link rel="icon" ...>), le migliori per prime."""
    found = []
    for tag in _LINK.findall(html or ""):
        attrs = {m.group(1).lower(): (m.group(2) or m.group(3) or m.group(4) or "") for m in _ATTR.finditer(tag)}
        rel, href = attrs.get("rel", "").lower(), attrs.get("href", "").strip()
        if "icon" not in rel or not href or href.startswith("data:"):
            continue
        if href.lower().split("?")[0].endswith(".svg"):
            continue                                   # Qt non li decodifica senza moduli aggiuntivi
        m = re.match(r"(\d+)x\d+", attrs.get("sizes", ""))
        size = int(m.group(1)) if m else 0
        found.append((0 if "apple" in rel else 1, abs(size - 64) if size else 999, urljoin(base, href)))
    found.sort()
    return [u for _, _, u in found]


_MAGIC = ((b"\x89PNG\r\n\x1a\n", b"png"), (b"\x00\x00\x01\x00", b"ico"), (b"\xff\xd8\xff", b"jpeg"), (b"GIF8", b"gif"))


def to_png(data: bytes) -> bytes | None:
    """Decodifica l'immagine con Qt e la riduce a un PNG quadrato; None se non è un'immagine valida o è troppo piccola."""
    # solo formati semplici, riconosciuti dai primi byte: PDF, SVG, TIFF e simili non passano per i decodificatori di Qt
    fmt = next((n for m, n in _MAGIC if data.startswith(m)), None)
    if fmt is None:
        return None
    reader = QImageReader()
    buf0 = QBuffer()
    buf0.setData(QByteArray(data))
    buf0.open(QIODevice.ReadOnly)
    reader.setDevice(buf0)
    reader.setFormat(QByteArray(fmt))
    reader.setDecideFormatFromContent(False)
    img = reader.read()
    if img.isNull() or img.width() < 16 or img.height() < 16:
        return None
    img = img.scaled(ICON_PX, ICON_PX, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    buf = QByteArray()
    b = QBuffer(buf)
    b.open(QIODevice.WriteOnly)
    img.save(b, "PNG")
    return bytes(buf)


def fetch(host: str) -> bytes | None:
    """PNG dell'icona del sito, oppure None. Mai eccezioni: un sito che non risponde non deve disturbare nessuno."""
    if not host or not _ok_url(f"https://{host}/"):
        return None
    urls: list[str] = []
    try:
        page = _get(f"https://{host}/", MAX_HTML, truncate=True)
        urls = find_icon_urls(page.decode("utf-8", "ignore"), f"https://{host}/")
    except Exception:
        pass
    urls += [f"https://{host}/favicon.ico", f"https://{host}/apple-touch-icon.png"]
    for u in urls[:5]:
        try:
            if (png := to_png(_get(u, MAX_IMAGE))):
                return png
        except Exception:
            continue
    return None
