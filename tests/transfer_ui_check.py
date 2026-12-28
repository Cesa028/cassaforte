"""Verifica della finestra «Trasferisci»: il PC (interfaccia vera) e un secondo dispositivo simulato, trovato in rete.

    python tests/transfer_ui_check.py <cartella-screenshot>
"""
import os
import sys
import tempfile
import time

os.environ["CASSAFORTE_HOME"] = tempfile.mkdtemp(prefix="cassaforte-test-")
OUT = sys.argv[1] if len(sys.argv) > 1 else os.environ["CASSAFORTE_HOME"]
os.makedirs(OUT, exist_ok=True)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from PySide6.QtWidgets import QApplication, QPushButton

import common
from discovery import Discovery
from transfer import Transfer
from transfer_ui import TransferDialog
from ui import Window
from vault import Vault, new_entry

app = QApplication([])
settings = common.Settings()
settings["show_icons"] = False
vault = Vault(common.VAULT_PATH)
win = Window(app, settings, vault)
win.resize(1100, 700)
win.show()
win._recovery_prompt = lambda: None
results = []
MASTER = "frase-molto-lunga-123"


def wait(cond, timeout=12.0):
    t = time.time()
    while time.time() - t < timeout:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def check(name, ok):
    results.append(bool(ok))
    print(("OK   " if ok else "FAIL ") + name, flush=True)


def shot(widget, name):
    for th in ("dark", "light"):
        settings["theme"] = th
        win.restyle()
        t = time.time()
        while time.time() - t < .15:
            app.processEvents()
        widget.grab().save(os.path.join(OUT, f"{name}-{th}.png"))


# l'altro dispositivo: un archivio suo e gli stessi moduli, senza interfaccia
other = Vault(os.path.join(tempfile.mkdtemp(prefix="cassaforte-test-"), "altro.vault"))
other.create(MASTER)
other.add(new_entry(title="Dal telefono", username="u", password="p"))
events = []
peer = Transfer("Telefono di <b>Prova</b>", True, other.file_bytes, other.replace_with, lambda *e: events.append(e))
announce = Discovery("Telefono di <b>Prova</b>", peer.port, True, lambda _: None)


def row_button(dlg, text):
    return next((b for b in dlg.card.findChildren(QPushButton) if b.isVisible() and b.text() == text), None)


def exchange(dlg, action, name=None, merge=False):
    """Sceglie il dispositivo trovato in rete, confronta i codici e conferma da tutte e due le parti."""
    events.clear()
    check(f"{action}: il dispositivo compare in rete", wait(lambda: row_button(dlg, action)))
    if name:
        shot(dlg, name + "-elenco")
    row_button(dlg, action).click()
    check(f"{action}: codice mostrato", wait(lambda: dlg.pages.currentWidget() is dlg.compare and any(e[0] == "code" for e in events)))
    s = next(e[1] for e in events if e[0] == "code")
    check(f"{action}: stesso codice sui due dispositivi", dlg.code.text().replace(" ", "") == s.code)
    if name:
        shot(dlg, name + "-codice")
    check(f"{action}: la scelta appare solo se serve", dlg.choice.isVisible() == (action == "Ricevi" and vault.exists))
    (dlg.merge if merge else dlg.replace).setChecked(True)
    before = vault.file_bytes() if vault.exists else None
    dlg.yes.click()
    wait(lambda: False, .6)
    check(f"{action}: con una sola conferma non parte nulla", (vault.file_bytes() if vault.exists else None) == before
          and not any(e[0] == "done" for e in events))
    if name:
        shot(dlg, name + "-attesa")
    s.confirm()
    check(f"{action}: completato", wait(lambda: any(e[0] == "done" for e in events)))


def open_dialog():
    d = TransferDialog(win, win)
    d.open()
    return d


# 1) computer nuovo: solo «Ricevi», poi si apre con la master dell'altro
shot(win, "20-primo-avvio")
check("primo avvio propone di ricevere l'archivio", win.lockpage.receive.isVisible())
d = open_dialog()
check("senza archivio non si può inviare", wait(lambda: row_button(d, "Ricevi")) and row_button(d, "Invia") is None)
exchange(d, "Ricevi", "21-ricevi")
check("applicato: chiede la master password", wait(lambda: win.lockpage.mode == "unlock" and not d.isVisible()) and not vault.unlocked)
win.lockpage.pw.setText(MASTER)
win.lockpage.go.click()
check("si apre con la master dell'altro dispositivo", wait(lambda: vault.unlocked and win.stack.currentWidget() is win.main))
check("le voci sono arrivate", [e["title"] for e in vault.entries] == ["Dal telefono"] and win.main.list.count() == 1)

# 2) seconda volta: resta aperto e l'elenco si aggiorna da solo
other.add(new_entry(title="Nuova dal telefono"))
d = open_dialog()
exchange(d, "Ricevi", "22-aggiorna")
check("stessa master: resta aperto con le voci nuove", wait(lambda: win.main.list.count() == 2) and vault.unlocked)
check("la copia sostituita resta da parte", os.path.isfile(vault.replaced_path))

# 3) invio
vault.add(new_entry(title="Dal PC"))
d = open_dialog()
exchange(d, "Invia")
check("l'altro dispositivo ha le voci del PC", len(other.entries) == 3 and other.unlocked)
check("esito mostrato", wait(lambda: d.pages.currentWidget() is d.status and d.st_btn.text() == "Chiudi"))
shot(d, "23-fatto")
d.st_btn.click()

# 3b) unione: stessa master, poi un archivio con un'altra master
other.add(new_entry(title="Solo telefono"))
vault.add(new_entry(title="Solo PC"))
d = open_dialog()
exchange(d, "Ricevi", "26-unisci", merge=True)
check("unione: ci sono le voci di tutti e due", wait(lambda: not d.isVisible())
      and {"Solo telefono", "Solo PC"} <= {e["title"] for e in vault.entries} and win.main.list.count() == len(vault.entries))
other.change_master("un'altra master password")
other.entries[0]["accounts"][0].update(password="più recente", changed=time.time() + 5)
other.save()
d = open_dialog()
exchange(d, "Ricevi", merge=True)
check("unione con altra master: la chiede", wait(lambda: d.pages.currentWidget() is d.ask) and vault.unlocked)
shot(d, "27-master")
d.pw.setText("sbagliata")
d.go.click()
check("master sbagliata: si può riprovare", wait(lambda: d.go.isEnabled() and "errata" in d.pw_error.text()))
d.pw.setText("un'altra master password")
d.go.click()
check("password più recente applicata", wait(lambda: not d.isVisible()) and vault.entries[0]["accounts"][0]["password"] == "più recente")
check("la master di qui non cambia", vault.verify(MASTER))

# 4) annulla, indirizzo sbagliato, blocco durante il confronto
d = open_dialog()
wait(lambda: row_button(d, "Invia"))
events.clear()
row_button(d, "Invia").click()
wait(lambda: d.pages.currentWidget() is d.compare)
d.no.click()
check("«No» annulla su tutti e due", wait(lambda: any(e[0] == "failed" for e in events)) and d.pages.currentWidget() is d.find)
d.show_manual.click()
d.address.setText("8.8.8.8")
d._manual("send")
check("indirizzo non locale rifiutato", "rete di casa" in d.error.text())
shot(d, "24-errore")
d.address.setText(f"127.0.0.1:{peer.port}")
d._manual("send")
check("indirizzo scritto a mano", wait(lambda: d.pages.currentWidget() is d.compare))
events.clear()
win.lock()
check("il blocco chiude e annulla", not d.isVisible() and wait(lambda: any(e[0] == "failed" for e in events)))
check("schermata di blocco con il ripristino", win.lockpage.replaced.isVisible())
shot(win, "25-blocco")

announce.close()
peer.close()
win.close()
print(f"\n{sum(results)}/{len(results)} controlli superati")
sys.exit(0 if all(results) else 1)
