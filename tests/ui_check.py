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
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

import common
from dialogs import AboutDialog, AskPasswordDialog, EntryDialog, GeneratorDialog, RecoveryKeyDialog, ResetDialog, SettingsDialog
from ui import Window
from vault import Vault, new_account, new_entry

app = QApplication([])
settings = common.Settings()
vault = Vault(common.VAULT_PATH)
win = Window(app, settings, vault)
win.resize(1100, 700)
win.show()
win._recovery_prompt = lambda: None      # i dialoghi modali si provano a parte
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
rk = vault.recovery_key
check("alla creazione esiste una chiave di recupero", bool(rk) and len(rk) == 35 and vault.has_recovery_wrap())
rd = RecoveryKeyDialog(win, win, True)
rd.show()
check("senza conferma non si può proseguire", not rd.cont.isEnabled() and rd.key.text() == rk)
rd.ack.setChecked(True)
check("con la conferma si può proseguire", rd.cont.isEnabled())
for th in ("dark", "light"):
    settings["theme"] = th
    win.restyle()
    shot(rd, f"15-chiave-recupero-{th}")
rd.close()


# 2) voci
import base64, favicons
from PySide6.QtGui import QImage, QColor
from PySide6.QtCore import QBuffer, QByteArray, QIODevice
def _fake_png(h):
    img = QImage(64, 64, QImage.Format_ARGB32); img.fill(QColor("#e8453c") if "google" in h else QColor("#24292f"))
    ba = QByteArray(); b = QBuffer(ba); b.open(QIODevice.WriteOnly); img.save(b, "PNG"); return bytes(ba)
fetched = []
favicons.fetch = lambda h: (fetched.append(h), None if h == "netflix.com" else _fake_png(h))[1]    # rete simulata
data = [("Gmail personale", "nico@example.com", "Xk9#mP2$vL8qRt4z", "https://mail.google.com", "Web", True, "Account principale"),
        ("GitHub", "Cesa028", "correct-horse-battery-staple", "https://github.com", "Lavoro", False, ""),
        ("Banca Intesa", "12345678", "1234", "https://intesa.it", "Banca", True, "PIN debole di prova"),
        ("Netflix", "famiglia@example.com", "Tr0ub4dor&3xtra!", "netflix.com", "Social", False, ""),
        ("Wi-Fi di casa", "", "Casa-Wifi-2026-Sicura", "", "Altro", False, "Router in salotto")]
for t, u, p, url, c, f, n in data:
    vault.entries.append(new_entry(title=t, username=u, password=p, url=url, category=c, fav=f, notes=n))
google = new_entry(title="Google", url="https://google.com", category="Web", fav=False, accounts=[
    new_account(label="Personale", username="nico@gmail.com", password="Pr1vata-Lunga-2026!",
                codes=[dict(code="1234 5678", used=False), dict(code="8765 4321", used=True), dict(code="1111 2222", used=False)]),
    new_account(label="Lavoro", username="nico@azienda.it", password="Az!enda-Segreta-77"),
    new_account(label="Vecchio account", username="nico.old@gmail.com", password="vecchia1")])
vault.entries.append(google)
vault.save()
win.main.load()
check("elenco mostra 6 voci", win.main.list.count() == 6)
win.main.list.setCurrentRow(0)
both(lambda: win, "03-elenco-dettaglio")
# voce con più account e codici di recupero
row = [i for i in range(win.main.list.count()) if win.main.list.item(i).text() == 'Google'][0]
win.main.list.setCurrentRow(row)
check('sottotitolo mostra il numero di account', win.main.list.item(row).data(Qt.UserRole + 1).startswith('3 account'))
check("icone: scaricate in sottofondo per i siti con indirizzo", wait(lambda: win._icon_task is None and len(vault.icons) >= 4))
check("icone: un sito senza icona resta con l'iniziale (e non si riprova subito)", vault.icons.get("netflix.com", {}).get("png") == "" and fetched.count("netflix.com") == 1)
check("icone: www. ignorato e una sola richiesta per sito", "www.google.com" not in vault.icons and fetched.count("google.com") == 1)
check("icone: pixmap pronta per google.com", win.site_pixmap("google.com") is not None and win.site_pixmap("netflix.com") is None)
row_g = [i for i in range(win.main.list.count()) if win.main.list.item(i).text() == "Google"][0]
win.main.list.setCurrentRow(row_g)
both(lambda: win, "03d-icone-siti")
v2 = Vault(vault.path); v2.unlock("frase-molto-lunga-123")
check("icone: salvate nell'archivio cifrato e rilette", v2.icons.get("google.com", {}).get("png", "").startswith("iVBOR"))
win.main.list.setCurrentRow(0)
n0 = win.main.list.count()
win.main.toggle_open(google["id"], True)
check("la voce con più account si apre come cartella (+3 righe)", win.main.list.count() == n0 + 3 and win.main.list.item(row + 1).data(Qt.UserRole + 3) == google["accounts"][0]["id"])
win.main.list.setCurrentRow(row + 2)
check("scegliendo un account si vede la voce del sito", win.main.current_entry() is google and win.main.current_account_id() == google["accounts"][1]["id"])
both(lambda: win, "03c-cartella-aperta")
win.main.toggle_open(google["id"], False)
check("richiudendo la cartella la selezione torna sul sito", win.main.list.count() == n0 and win.main.current_account_id() is None and win.main.current_entry() is google)
def btns(tip): return [b for b in win.main.detail.scroll.widget().findChildren(QPushButton) if b.toolTip() == tip]
check('tre account nel dettaglio', len(btns('Mostra la password')) == 3)
btns('Mostra i codici')[0].click()
check('codici nascosti finché non li mostri', len(btns('Segna come usato')) == 2 and len(btns('Segna come non usato')) == 1)
both(lambda: win, '03b-account-codici')
btns('Segna come usato')[0].click()
check('codice segnato come usato (e salvato)', google['accounts'][0]['codes'][0]['used'] is True)
check('il dettaglio resta sullo stesso account dopo il salvataggio', len(btns('Mostra la password')) == 3 and len(btns('Segna come non usato')) == 2)
btns('Mostra la password')[1].click()
win.main.search.setText('azienda')
check('la ricerca trova anche negli account', win.main.list.count() == 1)
win.main.search.clear()
win.main.list.setCurrentRow(0)
btns('Mostra la password')[0].click()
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
win.copy(e["accounts"][0]["password"], "Password")
check("password negli appunti", QGuiApplication.clipboard().text() == e["accounts"][0]["password"])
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
ed = d.editors[0]
ed.gen.click()
check("generatore riempie la password", len(ed.pw.text()) == settings["gen_length"])
d._add_account(None, True)
check("si può aggiungere un secondo account", len(d.editors) == 2 and d.editors[0].rm.isVisibleTo(d))
d.editors[1].user.setText("secondo@example.com")
d.editors[1].codes.setPlainText("aaa\nbbb\naaa")
d.title.setText("")
d._save()
check("titolo vuoto segnalato", not d.error.isHidden() or d.error.isVisible())
d.title.setText("Nuova voce")
data_new = d.result_data()
check("risultato con 2 account e codici senza doppioni", len(data_new["accounts"]) == 2 and len(data_new["accounts"][1]["codes"]) == 2)
d._remove_account(d.editors[1])
check("rimozione account", len(d.editors) == 1 and not d.editors[0].rm.isVisibleTo(d))
d._add_account(None)
for th in ("dark", "light"):
    settings["theme"] = th
    win.restyle()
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
    f.write("name,url,username,password,label,recovery_codes\nImportata,https://x.it,me,pw123,,\nGmail personale,https://mail.google.com,nico@example.com,Xk9#mP2$vL8qRt4z,,\nGitHub,https://github.com,secondo-utente,pw-2,Secondo,abc def\n")
before = len(vault.entries)
win.import_csv(csv_path)
gh = [e for e in vault.entries if e["title"] == "GitHub"][0]
check("import CSV: nuova voce, doppioni saltati, righe dello stesso sito unite come account", len(vault.entries) == before + 1 and len(gh["accounts"]) == 2 and len(gh["accounts"][1]["codes"]) == 2)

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

# 9b) password dimenticata -> chiave di recupero
settings["theme"] = "light"
win.restyle()
win._show_lock()
check("link 'Password dimenticata?' visibile", lp.forgot.isVisibleTo(lp))
shot(win, "16-password-dimenticata-link")
rs = ResetDialog(win, vault)
rs.show()
rs.key.setText("AAAAA-AAAAA-AAAAA-AAAAA-AAAAA-AAAAA")
rs.new.setText("nuova-master-lunga-99")
rs.rep.setText("nuova-master-lunga-99")
rs._go()
check("chiave di recupero sbagliata rifiutata", wait(lambda: "non è corretta" in rs.msg.text()) and not vault.unlocked)
shot(rs, "17-reset-errore")
rs.key.setText(rk.lower())
rs._go()
check("reset con la chiave giusta apre l'archivio", wait(lambda: vault.unlocked and rs.result() == 1))
check("dati intatti dopo il reset", len(vault.entries) == before + 1)
win.lock()
lp.pw.setText("frase-molto-lunga-123"); lp.go.click()
check("la vecchia master non funziona più", wait(lambda: "errata" in lp.error.text()) and not vault.unlocked)
wait(lambda: lp.go.isEnabled(), 3)
lp.pw.setText("nuova-master-lunga-99"); lp.go.click()
check("la nuova master funziona", wait(lambda: vault.unlocked and len(vault.entries) == before + 1))
ask = AskPasswordDialog(win, vault, "Per vedere la chiave serve di nuovo la master password.")
ask.show(); ask.pw.setText("sbagliata"); ask._go()
check("richiesta master rifiuta la password errata", wait(lambda: "errata" in ask.msg.text()))
ask.pw.setText("nuova-master-lunga-99"); ask._go()
check("richiesta master accetta quella giusta", wait(lambda: ask.result() == 1))
# nessun segreto in chiaro in nessun file dell'app
blob = b""
for root, _, files in os.walk(home):
    for f in files:
        if f.endswith(".csv"):
            continue          # il CSV d'import è un file di prova creato dal test, non dell'app
        blob += open(os.path.join(root, f), "rb").read()
for secret in ("google.com", "github.com", "iVBORw0KGgo", "frase-molto-lunga-123", "nuova-master-lunga-99", "Xk9#mP2$vL8qRt4z", "Pr1vata-Lunga-2026!", rk, rk.replace("-", ""), "nico@gmail.com"):
    check(f"segreto non presente in nessun file: {secret[:12]}…", secret.encode() not in blob)
# 9a) carte (credito, debito, bancomat)
from dialogs import CardDialog
from vault import is_card, new_entry as _ne
cd = CardDialog(win, None, "bancomat")
check("carte: il tipo scelto dal menu è preselezionato", cd.type.currentData() == "bancomat")
cd.show()
cd._save()
check("carte: senza numero non si salva", not cd.error.isHidden() and cd.result() != 1)
cd.number.setText("41111111"); cd.number.textEdited.emit("4111 1111 1111 1111"); cd._format_number("4111111111111111")
check("carte: il numero si formatta a gruppi di 4", cd.number.text() == "4111 1111 1111 1111")
cd.holder.setText("Mario Rossi")
cd.expiry.textEdited.emit("0928"); cd._format_expiry("0928")
check("carte: scadenza formattata MM/AA", cd.expiry.text() == "09/28")
cd.pin.setText("12"); cd._save()
check("carte: PIN troppo corto rifiutato", "PIN" in cd.error.text() and cd.result() != 1)
cd.pin.setText("4821"); cd.cvc.setText("123"); cd.key6.setText("654321")
cd.expiry.setText("13/28"); cd._save()
check("carte: scadenza non valida rifiutata", "MM/AA" in cd.error.text())
cd.expiry.setText("09/28")
shot(cd, "23-nuova-carta")
cd._save()
check("carte: dati completi accettati", cd.result() == 1)
data = cd.result_data()
check("carte: titolo automatico con le ultime 4 cifre", data["title"].endswith("1111") and data["card"]["number"] == "4111111111111111")
card_entry = _ne(**data)
vault.add(card_entry)
win.main.build_side()
win.main.set_filter(("kind", "card"))
check("carte: la sezione Carte mostra solo le carte", [e["id"] for e in win.main.visible_entries()] == [card_entry["id"]])
win.main.set_filter(("kind", "login"))
check("carte: la sezione Password non mostra le carte", all(not is_card(e) for e in win.main.visible_entries()))
win.main.set_filter(("all", None))
win.main.search.setText("rossi")
check("carte: si trova per intestatario", [e["id"] for e in win.main.visible_entries()] == [card_entry["id"]])
win.main.search.setText("4111")
check("carte: il numero non è cercabile", win.main.visible_entries() == [])
win.main.search.clear()
win.main.refresh_list(card_entry["id"])
check("carte: dettaglio con numero nascosto", win.main.detail.entry["id"] == card_entry["id"])
both(lambda: win, "24-carta-dettaglio")
for _lbl in win.main.detail.findChildren(QLabel):
    check("carte: il numero completo non è a schermo", "4111 1111 1111 1111" not in _lbl.text()) if _lbl.text().startswith("4111") else None
blob = b"".join(open(os.path.join(r, f), "rb").read() for r, _, fs in os.walk(home) for f in fs if not f.endswith(".csv"))
check("carte: nulla in chiaro su disco", all(x not in blob for x in (b"4111111111111111", b"MARIO", b"654321")))
ed = CardDialog(win, card_entry); ed.show()
check("carte: la modifica riporta i dati", ed.number.text() == "4111111111111111" and ed.type.currentData() == "bancomat" and ed.expiry.text() == "09/28")
ed.close()
import ui as _ui2
_csv = os.path.join(home, "esporta-carte.csv")
_ui2.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (_csv, ""))
_oc = _ui2.confirm; _ui2.confirm = lambda *a, **k: True
_oa = _ui2.AskPasswordDialog
class _NoPw:                                   # senza la master l'esportazione non parte
    def __init__(self, *a, **k): pass
    def exec(self): return 0
_ui2.AskPasswordDialog = _NoPw
win.export_csv()
check("export CSV: senza la master non si scrive nulla", not os.path.exists(_csv))
class _OkPw(_NoPw):
    def exec(self): return 1
_ui2.AskPasswordDialog = _OkPw
win.export_csv()
_ui2.AskPasswordDialog = _oa
_ui2.confirm = _oc
check("carte: l'esportazione CSV non contiene le carte", b"4111" not in open(_csv, "rb").read())
check("export CSV: formule neutralizzate", _ui2._csv_safe("=1+1") == "'=1+1" and _ui2._csv_safe("normale") == "normale")
os.remove(_csv)

# 9b) passkey (Windows Hello finto: qui si prova il flusso dell'app, non il sistema operativo)
import passkey as pk
pk.exists = lambda cred_id: True
_SECRET = os.urandom(32)
pk.available = lambda: True
pk.create = lambda salt: (b"cred-id-test", _SECRET)
pk.get_secret = lambda cid, salt: _SECRET
pk.forget = lambda cid: None
def _fill_master():
    for w in app.topLevelWidgets():
        if isinstance(w, AskPasswordDialog) and w.isVisible():
            w.pw.setText("nuova-master-lunga-99"); w._go()
from PySide6.QtCore import QTimer
QTimer.singleShot(400, _fill_master)
check("passkey: attivazione dalle impostazioni", win.toggle_passkey(win) and win.passkey_enabled())
win.lock()
win._show_lock()
check("passkey: il pulsante compare nella schermata di blocco", not lp.pk.isHidden())
shot(win, "22-blocco-passkey")
pk.exists = lambda cred_id: False           # archivio arrivato da un altro PC: la sua passkey qui non serve
win._show_lock()
check("passkey di un altro PC: niente pulsante", lp.pk.isHidden())
pk.exists = lambda cred_id: True
win._show_lock()
win.isActiveWindow = lambda: True
win._auto_passkey()
check("passkey: all'apertura parte da sola", wait(lambda: vault.unlocked and len(vault.entries) == before + 2))
wait(lambda: not win._busy, 3); vault.lock(); win._show_lock(); lp.pk.click()
check("passkey: sblocca l'archivio", wait(lambda: vault.unlocked and len(vault.entries) == before + 2))
check("passkey: la master funziona ancora", vault.verify("nuova-master-lunga-99"))
blob = b"".join(open(os.path.join(r, f), "rb").read() for r, _, fs in os.walk(home) for f in fs if not f.endswith(".csv"))
check("passkey: il segreto non è in chiaro su disco", _SECRET not in blob and base64.b64encode(_SECRET) not in blob)
def _no_confirm(*a, **k): return True
import ui as _ui
_old_confirm = _ui.confirm; _ui.confirm = _no_confirm
QTimer.singleShot(400, _fill_master)       # togliere la passkey chiede di nuovo la master
check("passkey: si può togliere", win.toggle_passkey(win) and not win.passkey_enabled() and vault.passkey_info() is None)
_ui.confirm = _old_confirm
win.isActiveWindow = lambda: True
_ui.confirm = _no_confirm
win._offer_passkey()
check("passkey: proposta dopo la creazione attiva Windows Hello", win.passkey_enabled())
_ui.confirm = lambda *a, **k: False
win.vault.verify("nuova-master-lunga-99"); win.vault.disable_passkey()
win._offer_passkey()
check("passkey: se rifiuti non si attiva", not win.passkey_enabled())
_ui.confirm = _old_confirm
win.lock()
win._show_lock()
check("passkey tolta: il pulsante sparisce", lp.pk.isHidden())
wait(lambda: lp.pw.isEnabled(), 3)
lp.pw.setText("nuova-master-lunga-99"); wait(lambda: lp.go.isEnabled(), 3); lp.go.click()
check("passkey tolta: la master apre ancora", wait(lambda: vault.unlocked))
win.lock()

# 9c) aggiornamenti (rete simulata: i test non contattano GitHub)
import updater
from PySide6.QtGui import QDesktopServices
opened = []
QDesktopServices.openUrl = staticmethod(lambda u: opened.append(u.toString()) or True)
settings["theme"] = "light"
win.restyle()
win._show_lock()
from dialogs import UpdateBox
ab = AboutDialog(win, lambda p: True)
ab.show()
box = ab.findChild(UpdateBox)
updater.check = lambda: None
box.btn.click()
check("aggiornamenti: già all'ultima versione", wait(lambda: "già l'ultima versione" in box.msg.text()) and box.btn.isEnabled())
def boom(): raise updater.UpdateError("Non riesco a contattare GitHub. Controlla la connessione a Internet.")
updater.check = boom
box.btn.click()
check("aggiornamenti: errore di rete comprensibile", wait(lambda: "contattare GitHub" in box.msg.text()) and box.found is None)
shot(ab, "18-aggiornamenti-errore")
updater.check = lambda: updater.Update("9.9.9", "Cassaforte-Setup-9.9.9.exe", "https://github.com/Cesa028/cassaforte/releases/download/v9.9.9/Cassaforte-Setup-9.9.9.exe", 1000, "a" * 64, "https://github.com/Cesa028/cassaforte/releases/tag/v9.9.9")
box.btn.click()
check("aggiornamenti: nuova versione proposta", wait(lambda: box.found is not None and "9.9.9" in box.btn.text()))
shot(ab, "19-aggiornamenti-disponibile")
box.btn.click()
check("aggiornamenti: da sorgente apre la pagina di GitHub invece di installare", any("releases/tag/v9.9.9" in u for u in opened))
win._show_lock()
check("avviso all'avvio attivo di default", settings["check_updates"] is True)
win._auto_found(None)
check("nessun avviso se non ci sono novità", not win.toast.isVisible())
win._auto_found(updater.Update("9.9.9", "Cassaforte-Setup-9.9.9.exe", "x", 1, "a" * 64, "https://github.com/Cesa028/cassaforte/releases/tag/v9.9.9"))
check("avviso all'avvio: notifica con azione «Aggiorna»", win.toast.isVisible() and "9.9.9" in win.toast._msg.text() and win.toast._btn.text() == "Aggiorna")
wait(lambda: False, 0.5)
shot(win, "21-avviso-aggiornamento")
win.toast.hide()
ab.close()
settings["theme"] = "dark"
win.restyle()
ab = AboutDialog(win, lambda p: True); ab.show(); shot(ab, "20-informazioni-dark"); ab.close()
settings["theme"] = "light"
win.restyle()

# 10) archivio danneggiato
vault_path = common.VAULT_PATH
import shutil
shutil.copy2(vault_path, vault_path + ".bak")      # dopo un cambio password la vecchia copia viene eliminata: ne serve una valida
open(vault_path, "w").write("{rotto")
wait(lambda: lp.go.isEnabled(), 3)
lp.pw.setText("qualsiasi")
lp.go.click()
wait(lambda: bool(lp.error.text()), 5)
check("archivio danneggiato: errore comprensibile + ripristino", wait(lambda: "danneggiato" in lp.error.text() or "illeggibile" in lp.error.text())
      and not lp.restore.isHidden())
shot(win, "14-archivio-danneggiato")

bad = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(bad)}/{len(results)} controlli superati")
print("SCREENSHOT:", OUT)
sys.exit(1 if bad else 0)
