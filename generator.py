"""Generatore di password e stima della robustezza (nessuna dipendenza da Qt)."""
from __future__ import annotations

import math
import secrets
import string

SYMBOLS = "!@#$%^&*()-_=+[]{};:,.?/"
AMBIGUOUS = set("O0oIl1|`'\"")
COMMON = ("password", "123456", "qwerty", "admin", "letmein", "iloveyou", "abc123", "welcome", "ciao", "juventus",
          "milan", "inter")
LABELS = ("Molto debole", "Debole", "Discreta", "Buona", "Eccellente")


def generate(length=20, lower=True, upper=True, digits=True, symbols=True, avoid_ambiguous=True) -> str:
    sets = []
    if lower:
        sets.append(string.ascii_lowercase)
    if upper:
        sets.append(string.ascii_uppercase)
    if digits:
        sets.append(string.digits)
    if symbols:
        sets.append(SYMBOLS)
    if not sets:
        sets = [string.ascii_lowercase]
    if avoid_ambiguous:
        sets = [("".join(c for c in s if c not in AMBIGUOUS)) for s in sets]
    length = max(length, len(sets))
    pool = "".join(sets)
    chars = [secrets.choice(s) for s in sets]               # almeno un carattere per ogni gruppo
    chars += [secrets.choice(pool) for _ in range(length - len(chars))]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def strength(pw: str):
    """-> (punteggio -1..4, bit di entropia stimati, etichetta)."""
    if not pw:
        return -1, 0.0, ""
    pool = 0
    if any(c.islower() for c in pw):
        pool += 26
    if any(c.isupper() for c in pw):
        pool += 26
    if any(c.isdigit() for c in pw):
        pool += 10
    if any(not c.isalnum() for c in pw):
        pool += 32
    bits = len(pw) * math.log2(max(pool, 2))
    bits *= min(1.0, len(set(pw)) / len(pw) * 1.6)          # penalizza ripetizioni
    low = pw.lower()
    if any(w in low for w in COMMON):
        bits = min(bits, 24)
    score = 0 if bits < 28 else 1 if bits < 40 else 2 if bits < 60 else 3 if bits < 80 else 4
    return score, bits, LABELS[score]
