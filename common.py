"""Cassaforte - costanti, impostazioni e utilità condivise."""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys

APP_NAME = "Cassaforte"
APP_VERSION = "1.8.0"
APP_AUTHOR = "Cesa028"
APP_URL = "https://github.com/Cesa028/cassaforte"
APPDATA = os.environ.get("CASSAFORTE_HOME") or os.path.join(
    os.environ.get("APPDATA", os.path.expanduser("~")), APP_NAME)
os.makedirs(APPDATA, exist_ok=True)
VAULT_PATH = os.path.join(APPDATA, "cassaforte.vault")
CONFIG_PATH = os.path.join(APPDATA, "settings.json")
LOG_PATH = os.path.join(APPDATA, "cassaforte.log")
HERE = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))

logging.basicConfig(filename=LOG_PATH, level=logging.INFO, encoding="utf-8",
                    format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(APP_NAME)

DEFAULT_CATEGORIES = ("Web", "Email", "Banca", "Lavoro", "Social", "Altro")
AUTOLOCK_CHOICES = ((1, "1 minuto"), (2, "2 minuti"), (5, "5 minuti"), (10, "10 minuti"),
                    (15, "15 minuti"), (30, "30 minuti"), (0, "Mai"))
CLIP_CHOICES = ((15, "15 secondi"), (30, "30 secondi"), (60, "1 minuto"), (0, "Mai"))


class Settings(dict):
    DEFAULTS = dict(theme="system", autolock_min=5, clip_clear_s=30, lock_on_minimize=True, geometry="",
                    gen_length=20, gen_upper=True, gen_lower=True, gen_digits=True, gen_symbols=True,
                    gen_ambiguous=True, check_updates=True, show_icons=True)

    def __init__(self):
        super().__init__(self.DEFAULTS)
        try:
            with open(CONFIG_PATH, encoding="utf-8") as f:
                data = json.load(f)
            for k, v in data.items():
                if k in self.DEFAULTS and self._valid(k, v):       # valori fuori scala o di tipo sbagliato si ignorano
                    self[k] = v
        except (OSError, ValueError):
            pass

    @classmethod
    def _valid(cls, k, v) -> bool:
        d = cls.DEFAULTS[k]
        if isinstance(d, bool) or isinstance(v, bool):
            return isinstance(d, bool) and isinstance(v, bool)
        if k == "autolock_min":
            return v in tuple(m for m, _ in AUTOLOCK_CHOICES)
        if k == "clip_clear_s":
            return v in tuple(s for s, _ in CLIP_CHOICES)
        if k == "gen_length":
            return isinstance(v, int) and 8 <= v <= 64
        if k == "theme":
            return v in ("system", "dark", "light")
        return isinstance(v, type(d))

    def save(self):
        try:
            tmp = CONFIG_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self, f, indent=1)
            os.replace(tmp, CONFIG_PATH)
        except OSError:
            log.exception("salvataggio impostazioni")


def safe_url(url: str):
    """Solo http/https: un indirizzo come file:///x.exe o ms-msdt: non deve mai essere aperto dal sistema."""
    import re
    from urllib.parse import urlsplit
    u = "".join(ch for ch in (url or "").strip() if ch >= " ")
    if not u:
        return None
    if "://" not in u:
        if re.match(r"^[a-z][a-z0-9+.-]*:(?!\d)", u, re.I):     # javascript:, mailto:, C:\... non sono siti
            return None
        u = "https://" + u
    try:
        parts = urlsplit(u)
        parts.port                                               # valida la porta
        if parts.scheme not in ("http", "https") or not parts.hostname or "\\" in u:
            return None
    except ValueError:
        return None
    return u


def host_key(url) -> str | None:
    """Nome di dominio usato come chiave (minuscolo, senza «www.»), oppure None se l'indirizzo non è un sito web valido."""
    from urllib.parse import urlsplit
    u = safe_url(url or "")
    h = urlsplit(u).hostname if u else None
    if not h:
        return None
    h = h.lower()
    return h[4:] if h.startswith("www.") else h


def open_path(path):
    if path and os.path.exists(path):
        os.startfile(os.path.abspath(path))


def reveal(path):
    if path and os.path.exists(path):
        subprocess.Popen(["explorer", "/select,", os.path.normpath(os.path.abspath(path))])


def doc_path(*names):
    """Cerca un documento (licenza, notices) accanto all'eseguibile o nel sorgente."""
    for base in (HERE, os.path.join(HERE, "source")):
        for n in names:
            p = os.path.join(base, n)
            if os.path.exists(p):
                return p
    return None
