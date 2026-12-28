"""Unione di due archivi. Gli stessi casi sono in MergeTest.kt dell'app Android."""
import json
import os

import pytest

from merge import merge_entries
from vault import Vault, VaultError, WrongPassword, new_account, new_card, new_entry

MASTER = "frase-molto-lunga-123"


def site(user="io", pw="p", t=100, url="https://sito.it", **kw):
    return new_entry(**{"title": "Sito", "url": url, "created": t, "modified": t, "accounts": [new_account(username=user, password=pw)], **kw})


def logins(entries):
    return [(a["username"], a["password"]) for e in entries for a in e["accounts"]]


def test_newer_password_wins_in_both_directions():
    old, new = site(pw="vecchia", t=100), site("IO ", "nuova", t=200, url="www.sito.it/login")
    out, added, updated = merge_entries([old], [new])
    assert (added, updated) == (0, 1) and len(out) == 1 and out[0]["accounts"][0]["password"] == "nuova"
    assert merge_entries([new], [old]) == ([{**new, "accounts": [{**new["accounts"][0], "changed": 200}]}], 0, 0)
    assert old["accounts"][0]["password"] == "vecchia"                    # gli originali non cambiano


def test_only_new_things_are_added():
    mine = [site(), site(title="Mio", url="https://mio.it")]
    out, added, updated = merge_entries(mine, [site("altro", "x"), site(title="Nuovo", url="https://nuovo.it")])
    assert (added, updated) == (2, 0)
    assert [e["title"] for e in out] == ["Sito", "Mio", "Nuovo"] and logins(out)[:2] == [("io", "p"), ("altro", "x")]


def test_merging_twice_changes_nothing():
    mine, theirs = [site(pw="a", t=5, notes="mie")], [site(pw="b", t=9, notes="sue"), site("z", "z", t=1), site(pw="c", t=3)]
    out, *_ = merge_entries(mine, theirs)
    assert merge_entries(out, theirs) == (out, 0, 0)
    assert "mie" in out[0]["notes"] and "sue" in out[0]["notes"]


def test_star_does_not_make_an_old_password_win(tmp_path):
    v = Vault(str(tmp_path / "a"))
    v.create(MASTER)
    v.add(site(pw="vecchia", t=100))
    v.entries[0]["fav"] = True
    v.update(v.entries[0])                                                # voce modificata adesso, password no
    out, _, updated = merge_entries(v.entries, [site(pw="nuova", t=200)])
    assert updated == 1 and out[0]["accounts"][0]["password"] == "nuova" and out[0]["fav"]


def test_note_newer_but_password_older():
    a = site(pw="nuova", t=300)
    b = json.loads(json.dumps(a))
    a["accounts"][0]["changed"] = 300
    b.update(notes="nota", modified=400)
    b["accounts"][0].update(password="vecchia", changed=100)
    out, _, _ = merge_entries([a], [b])
    assert out[0]["notes"] == "nota" and out[0]["accounts"][0]["password"] == "nuova"


def test_doubts_never_lose_a_password():
    # due account con lo stesso utente da una parte: non si sa quale aggiornare
    two = site(accounts=[new_account(username="io", password="1"), new_account(username="io", password="2")])
    out, added, _ = merge_entries([two], [site(pw="3", t=999)])
    assert added == 1 and {p for _, p in logins(out)} == {"1", "2", "3"}
    # due voci ricevute per lo stesso account: una aggiorna, l'altra si aggiunge
    out, _, _ = merge_entries([site(pw="0", t=1)], [site(pw="1", t=5), site(pw="2", t=9)])
    assert {p for _, p in logins(out)} == {"1", "2"}
    # voci separate e nuove restano separate; una password vuota non cancella quella che c'è
    assert merge_entries([], [site(pw="1"), site(pw="2")])[1] == 2
    assert logins(merge_entries([site(pw="c'è", t=1)], [site(pw="", t=9)])[0]) == [("io", "c'è")]


def test_same_ids_match_before_equal_credentials():
    a, b = new_account(id="1", username="x", password="p2", changed=9), new_account(id="2", username="x", password="p1", changed=20)
    mine = site(accounts=[a, b])
    theirs = {**mine, "accounts": [{**a, "password": "p1", "changed": 1}, b]}
    assert logins(merge_entries([mine], [theirs])[0]) == [("x", "p2"), ("x", "p1")]


def test_sites_without_address_match_by_name():
    out, added, updated = merge_entries([site(url="", title="Wi-Fi")], [site(url="", title="wi-fi", pw="n", t=200), site(url="", title="Altro")])
    assert (added, updated, len(out)) == (1, 1, 2)


def test_codes_are_joined():
    code = lambda c, u=False: dict(code=c, used=u)                        # noqa: E731
    a = site(accounts=[new_account(username="io", password="p", codes=[code("1"), code("2", True)])])
    b = site(accounts=[new_account(username="io", password="p", codes=[code("1", True), code("3")])])
    assert merge_entries([a], [b])[0][0]["accounts"][0]["codes"] == [code("1", True), code("2", True), code("3")]


def test_cards_match_by_number():
    def card(n, pin, t):
        return new_entry(kind="card", title="Carta", modified=t, card=new_card(number=n, pin=pin))
    out, added, updated = merge_entries([card("4111 1111", "1", 100)], [card("41111111", "2", 200), card("5555", "3", 50)])
    assert (added, updated) == (1, 1) and [e["card"]["pin"] for e in out] == ["2", "3"]
    assert merge_entries(out, [card("41111111", "9", 1)])[1:] == (0, 0)


@pytest.fixture
def two(tmp_path):
    a, b = Vault(str(tmp_path / "a")), Vault(str(tmp_path / "b"))
    a.create(MASTER)
    b.create("un'altra master password")
    a.add(site(pw="vecchia", t=100))
    b.add(site(pw="nuova", t=200))
    b.add(site(title="Due", url="due.it"))
    b.icons = {"due.it": {"png": "eA==", "t": 1}}
    b.save()
    return a, b


def test_vault_with_another_master_asks_for_it(two):
    a, b = two
    before, rk = a.file_bytes(), a.recovery_key
    assert a.merge_with(b.file_bytes()) is None
    with pytest.raises(WrongPassword):
        a.merge_with(b.file_bytes(), "sbagliata")
    assert a.file_bytes() == before and not os.path.exists(a.replaced_path)
    assert a.merge_with(b.file_bytes(), "un'altra master password") == (1, 1)
    a.lock()
    a.unlock(MASTER)                                                      # la master resta quella di qui
    assert logins(a.entries) == [("io", "nuova"), ("io", "p")] and a.recovery_key == rk and "due.it" in a.icons
    assert a.merge_with(b.file_bytes(), "un'altra master password") == (0, 0)
    a.restore_replaced()
    a.unlock(MASTER)
    assert logins(a.entries) == [("io", "vecchia")]


def test_same_master_merges_without_asking(two, tmp_path):
    a, _ = two
    c = Vault(str(tmp_path / "c"))
    c.replace_with(a.file_bytes())
    c.unlock(MASTER)
    c.add(site(title="Tre", url="tre.it"))
    a.add(site(title="Quattro", url="quattro.it"))
    assert a.merge_with(c.file_bytes()) == (1, 0) and c.merge_with(a.file_bytes()) == (1, 0)
    assert {e["title"] for e in a.entries} == {e["title"] for e in c.entries} == {"Sito", "Tre", "Quattro"}


def test_failed_save_and_locked_vault(two, monkeypatch):
    a, b = two
    before = a.file_bytes()
    monkeypatch.setattr(a, "_write", lambda _: (_ for _ in ()).throw(OSError("disco pieno")))
    with pytest.raises(OSError):
        a.merge_with(b.file_bytes(), "un'altra master password")
    assert logins(a.entries) == [("io", "vecchia")] and a.file_bytes() == before
    a.lock()
    with pytest.raises(VaultError):
        a.merge_with(b.file_bytes())
