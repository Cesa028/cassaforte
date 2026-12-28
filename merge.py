"""Unione di due archivi già aperti: aggiunge ciò che manca e, se la stessa password è diversa, tiene la più recente.

Le stesse regole sono in crypto/Merge.kt dell'app Android: vanno cambiate insieme.

  - Voci con lo stesso id (archivi nati uno dall'altro) o dello stesso sito: si uniscono gli account.
  - Account con lo stesso id o lo stesso nome utente: vince la password cambiata per ultima.
  - Carte con lo stesso id o lo stesso numero: vince quella modificata per ultima.
  - Nel dubbio non si perde niente: si aggiunge un account in più invece di sovrascrivere.
Una voce eliminata qui ma ancora presente nell'altro archivio ritorna: l'archivio non ricorda le eliminazioni.
"""
from __future__ import annotations

import copy
import uuid

from common import host_key


def _time(value) -> float:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0


def _modified(e: dict) -> float:
    return _time(e.get("modified"))


def changed_at(account: dict, entry: dict) -> float:
    """Quando sono cambiati utente o password. Le versioni vecchie segnavano solo la data dell'intera voce."""
    return _time(account["changed"]) if "changed" in account else _modified(entry)


def _is_card(e: dict) -> bool:
    return e.get("kind") == "card" and isinstance(e.get("card"), dict)


def _digits(e: dict) -> str:
    return "".join(c for c in str(e["card"].get("number", "")) if c.isdigit())


def _fold(text) -> str:
    return str(text or "").strip().lower()


def _site(e: dict):
    """Ciò che identifica il sito: il dominio, oppure il nome se la voce non ha un indirizzo."""
    if host := host_key(e.get("url")):
        return "host", host
    title = _fold(e.get("title"))
    return ("title", title) if title and not _fold(e.get("url")) else None


def _who(a: dict):
    user = _fold(a.get("username"))
    return ("user", user) if user else ("label", _fold(a.get("label")))


def _credentials(a: dict):
    return a.get("username", ""), a.get("password", "")


def _merge_codes(mine: list, theirs: list) -> list:
    """Tutti i codici, senza doppioni; un codice usato su uno dei due dispositivi è usato."""
    used = {c["code"] for c in theirs if c.get("used")}
    out = [{**c, "used": bool(c.get("used")) or c["code"] in used} for c in mine]
    known = {c["code"] for c in out}
    return out + [dict(c) for c in theirs if c["code"] not in known]


def _merge_card(m: dict, t: dict) -> bool:
    if _modified(t) <= _modified(m) or all(m.get(k) == t.get(k) for k in ("card", "title", "notes", "category")):
        return False
    m.update({k: t[k] for k in ("card", "title", "notes", "category", "modified") if k in t})
    return True


def _merge_login(m: dict, t: dict, originals: set, taken: set) -> tuple[int, bool]:
    """Unisce gli account di `t` nella voce `m`. `originals` = account che c'erano già qui; `taken` = già abbinati."""
    same_entry, newer = m["id"] == t["id"], _modified(t) > _modified(m)
    for a in m["accounts"]:                            # la data della voce sta per cambiare: non deve ringiovanire le password
        a.setdefault("changed", _modified(m))
    added, updated = 0, False
    if same_entry and newer:
        for k in ("title", "url", "notes", "category"):
            if k in t and m.get(k) != t[k]:
                m[k], updated = t[k], True
    elif not same_entry:
        notes, mine = str(t.get("notes") or "").strip(), str(m.get("notes") or "")
        if notes and notes not in mine:
            m["notes"], updated = f"{mine}\n\n{notes}".strip(), True
        if not m.get("category") and t.get("category"):
            m["category"], updated = t["category"], True

    def same_id(ta):
        return [a for a in m["accounts"] if a["id"] == ta["id"]]

    def identical(ta):
        return [a for a in m["accounts"] if _credentials(a) == _credentials(ta) and _who(a) == _who(ta)][:1]

    # prima gli abbinamenti certi, poi quelli per nome utente (un account di qui si abbina così una volta sola)
    for ta in sorted(t["accounts"], key=lambda ta: 0 if same_id(ta) else 1 if identical(ta) else 2):
        found = same_id(ta) or identical(ta) or [a for a in m["accounts"] if a["id"] in originals and a["id"] not in taken
                                                 and _who(a) == _who(ta)]
        if len(found) != 1:                            # nuovo, oppure non si capisce a quale corrisponde
            new = copy.deepcopy(ta)
            new["changed"] = changed_at(ta, t)
            m["accounts"].append(new)
            added += 1
            continue
        a = found[0]
        taken.add(a["id"])
        before = copy.deepcopy(a)
        if _credentials(a) != _credentials(ta) and changed_at(ta, t) > a["changed"] and (ta.get("password") or not a.get("password")):
            a.update(username=ta["username"], password=ta["password"], changed=changed_at(ta, t))
        if not a.get("label") or (same_entry and newer and ta.get("label")):
            a["label"] = ta.get("label", "")
        a["codes"] = _merge_codes(a["codes"], ta["codes"])
        updated = updated or a != before
    if added or updated:
        m["modified"] = max(_modified(m), _modified(t))
    return added, updated


def merge_entries(mine: list[dict], theirs: list[dict]) -> tuple[list[dict], int, int]:
    """(voci unite, quante aggiunte, quante aggiornate). Non modifica le liste ricevute."""
    out = copy.deepcopy(mine)
    base = list(out)                                   # si confronta solo con ciò che c'era già qui, mai con le voci appena aggiunte
    by_id = {e["id"]: e for e in base}
    originals, taken = {a["id"] for e in base for a in e["accounts"]}, set()
    added, updated = 0, set()

    def twin(t):
        m = by_id.get(t["id"])
        return m if m is not None and _is_card(m) == _is_card(t) else None

    def similar(t):
        if _is_card(t):
            n = _digits(t)
            return next((m for m in base if n and _is_card(m) and _digits(m) == n), None)
        site = _site(t)
        same = [m for m in base if site and not _is_card(m) and _site(m) == site]
        people = {_who(a) for a in t["accounts"]}      # tra più voci dello stesso sito, quella con lo stesso utente
        return next((m for m in same if people & {_who(a) for a in m["accounts"]}), same[0] if same else None)

    # prima le voci con lo stesso id: l'abbinamento è certo
    for t in sorted(theirs, key=lambda t: twin(t) is None):
        m = twin(t) or similar(t)
        if m is None:
            new = copy.deepcopy(t)
            if any(e["id"] == new["id"] for e in out):
                new["id"] = uuid.uuid4().hex
            out.append(new)
            added += 1
        elif _is_card(t):
            if _merge_card(m, t):
                updated.add(m["id"])
        else:
            n, up = _merge_login(m, t, originals, taken)
            added += n
            if up:
                updated.add(m["id"])
    return out, added, len(updated)
