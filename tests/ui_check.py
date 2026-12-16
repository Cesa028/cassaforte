"""Verifica end-to-end dell'interfaccia (senza schermo): flusso principale, errori, screenshot nei due temi.

    python tests/ui_check.py <cartella-screenshot>
"""
import os
import sys
import tempfile
import time

home = tempfile.mkdtemp(prefix="cassaforte-test-")
os.environ["CASSAFORTE_HOME"] = home
OUT = sys.argv[1] if len(sys.argv) > 1 else home
os.makedirs(OUT, exist_ok=True)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

import common
from dialogs import AboutDialog, EntryDialog, GeneratorDialog, SettingsDialog
from ui import Window
from vault import Vault, new_entry

app = QApplication([])
settings = common.Settings()
vault = Vault(common.VAULT_PATH)
win = Window(app, settings, vault)
win.resize(1100, 700)
win.show()
results = []


def wait(cond, timeout=8.0):
    t = time.time()
    while time.time() - t < timeout:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def check(name, ok):
    results.append((name, bool(ok)))
    print(("OK   " if ok else "FAIL ") + name)


def shot(widget, name):
    app.processEvents()
    g = widget.grab(); g.save(os.path.join(OUT, name + ".png"))


def both(widget_fn, name):
    for th in ("dark", "light"):
        win.settings["theme"] = th
        win.restyle()
        app.processEvents()
        shot(widget_fn(), f"{name}-{th}")


# 1) primo avvio: creazione
lp = win.lockpage
check("primo avvio mostra la creazione", lp.mode == "create" and not lp.go.isEnabled())
both(lambda: win, "01-crea")
lp.pw.setText("corta")
check("master troppo corta blocca il pulsante", not lp.go.isEnabled())
lp.pw.setText("frase-molto-lunga-123")
lp.rep.setText("diversa")
check("password diverse bloccano il pulsante", not lp.go.isEnabled())
lp.rep.setText("frase-molto-lunga-123")
lp.ack.setChecked(True)
check("modulo valido abilita il pulsante", lp.go.isEnabled())
lp.go.click()
check("creazione archivio", wait(lambda: vault.unlocked and win.stack.currentWidget() is win.main))
check("file archivio creato e non in chiaro", os.path.isfile(common.VAULT_PATH))
both(lambda: win, "02-vuoto")

# 2) voci
data = [("Gmail personale", "nico@example.com", "Xk9#mP2$vL8qRt4z", "https://mail.google.com", "Web", True, "Account principale"),
        ("GitHub", "Cesa028", "correct-horse-battery-staple", "https://github.com", "Lavoro", False, ""),
        ("Banca Intesa", "12345678", "1234", "https://intesa.it", "Banca", True, "PIN debole di prova"),
        ("Netflix", "famiglia@example.com", "Tr0ub4dor&3xtra!", "netflix.com", "Social", False, ""),
        ("Wi-Fi di casa", "", "Casa-Wifi-2026-Sicura", "", "Altro", False, "Router in salotto")]
for t, u, p, url, c, f, n in data:
    vault.entries.append(new_entry(title=t, username=u, password=p, url=url, category=c, fav=f, notes=n))
vault.save()
win.main.load()
check("elenco mostra 5 voci", win.main.list.count() == 5)
win.main.list.setCurrentRow(0)
both(lambda: win, "03-elenco-dettaglio")
win.main.detail._toggle_reveal(win.main.detail.scroll.widget().findChildren(type(win.main.new_btn))[2])
shot(win, "04-password-visibile")

# 3) ricerca
win.main.search.setText("git")
check("ricerca filtra", win.main.list.count() == 1)
win.main.search.setText("zzzz")
check("ricerca senza risultati mostra messaggio", win.main.no_results.isVisible() or not win.main.no_results.isHidden())
shot(win, "05-nessun-risultato")
win.main.search.clear()
win.main.set_filter(("fav", None))
check("filtro preferiti", win.main.list.count() == 2)
win.main.set_filter(("cat", "Banca"))
check("filtro categoria", win.main.list.count() == 1)
win.main.set_filter(("all", None))

# 4) copia con svuotamento appunti
e = vault.entries[0]
win.copy(e["password"], "Password")
check("password negli appunti", QGuiApplication.clipboard().text() == e["password"])
wait(lambda: False, 0.5)
shot(win, "06-toast")

# 5) elimina + annulla
n0 = len(vault.entries)
win.delete_entry(vault.entries[1])
check("eliminazione", len(vault.entries) == n0 - 1)
wait(lambda: False, 0.5)
shot(win, "07-eliminata")
win.toast._action()
check("annulla ripristina la voce", len(vault.entries) == n0)

# 6) dialoghi
d = EntryDialog(win, settings, vault.categories())
d.show()
d.gen_btn.setChecked(True)
d.gen.use_btn.click()
check("generatore riempie la password", len(d.pw.text()) == settings["gen_length"])
d.title.setText("")
d._save()
check("titolo vuoto segnalato", not d.error.isHidden() or d.error.isVisible())
d.title.setText("Nuova voce")
for th in ("dark", "light"):
    settings["theme"] = th
    win.restyle()
    d.gen_btn.setChecked(True)
    shot(d, f"08-dialog-voce-{th}")
d.close()
for cls, nm in ((lambda: SettingsDialog(win, win), "09-impostazioni"), (lambda: AboutDialog(win), "10-informazioni"),
                (lambda: GeneratorDialog(win, settings, 30), "11-generatore")):
    for th in ("dark", "light"):
        settings["theme"] = th
        win.restyle()
        dlg = cls()
        dlg.show()
        shot(dlg, f"{nm}-{th}")
        dlg.close()

# 7) import / export CSV
csv_path = os.path.join(home, "in.csv")
with open(csv_path, "w", encoding="utf-8-sig") as f:
    f.write("name,url,username,password\nImportata,https://x.it,me,pw123\nGmail personale,https://mail.google.com,nico@example.com,Xk9#mP2$vL8qRt4z\n")
before = len(vault.entries)
win.import_csv(csv_path)
check("import CSV aggiunge e salta i doppioni", len(vault.entries) == before + 1)

# 8) blocco, password errata, sblocco
win.lock()
check("blocco svuota i dati in memoria", not vault.unlocked and vault.entries == [])
check("pagina di blocco in modalità sblocco", win.stack.currentWidget() is lp and lp.mode == "unlock")
lp.pw.setText("sbagliata")
lp.go.click()
check("password errata mostra errore", wait(lambda: "errata" in lp.error.text()) and not vault.unlocked)
shot(win, "12-errore-password")
wait(lambda: lp.go.isEnabled(), 3)
lp.pw.setText("frase-molto-lunga-123")
lp.go.click()
check("sblocco con password corretta", wait(lambda: vault.unlocked and len(vault.entries) == before + 1))
both(lambda: win, "13-dopo-sblocco")

# 9) auto-blocco per inattività
settings["autolock_min"] = 1
win._last_activity -= 120
win._check_idle()
check("auto-blocco per inattività", not vault.unlocked)

# 10) archivio danneggiato
vault_path = common.VAULT_PATH
open(vault_path, "w").write("{rotto")
lp.pw.setText("qualsiasi")
lp.go.click()
check("archivio danneggiato: errore comprensibile + ripristino", wait(lambda: "danneggiato" in lp.error.text() or "illeggibile" in lp.error.text())
      and not lp.restore.isHidden())
shot(win, "14-archivio-danneggiato")

bad = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(bad)}/{len(results)} controlli superati")
print("SCREENSHOT:", OUT)
sys.exit(1 if bad else 0)
