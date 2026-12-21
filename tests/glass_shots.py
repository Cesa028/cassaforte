"""Prova del vetro su schermo VERO (serve Windows 11, non è headless): python tests/glass_shots.py <cartella>.
Usa sempre una CASSAFORTE_HOME temporanea e salva schermate del desktop con la finestra in primo piano."""
import os, sys, tempfile, time
home = tempfile.mkdtemp(prefix="cassaforte-glass-")
os.environ["CASSAFORTE_HOME"] = home
OUT = sys.argv[1]
os.makedirs(OUT, exist_ok=True)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from PySide6.QtWidgets import QApplication
import common, theme
from ui import Window
from vault import Vault, new_account, new_entry, new_card
app = QApplication([])
settings = common.Settings()
vault = Vault(common.VAULT_PATH)
vault.create("frase-molto-lunga-123")
vault.add(new_entry(title="GitHub", url="https://github.com", category="Lavoro", accounts=[new_account(username="mario", password="Xk9#mP2$vL8qRt4z")]))
vault.add(new_entry(title="Netflix", url="https://netflix.com", category="Svago", fav=True, accounts=[new_account(username="famiglia@example.com", password="Pr1vata-Lunga-2026!")]))
vault.add(new_entry(kind="card", title="Visa Intesa", accounts=[], card=new_card(type="credit", number="4111111111111111", holder="MARIO ROSSI", expiry="09/28", cvc="123")))
win = Window(app, settings, vault)
win.resize(1100, 700)
win.move(160, 80)
from PySide6.QtCore import Qt
win.setWindowFlag(Qt.WindowStaysOnTopHint, True)     # davanti a tutto, così lo scatto non include altre finestre
win.show()
win._recovery_prompt = lambda: None
def wait(s):
    t = time.time()
    while time.time() - t < s:
        app.processEvents(); time.sleep(0.02)
def shot(name):
    wait(1.2)
    win.activateWindow(); wait(0.5)
    g = win.frameGeometry()          # solo l'area della finestra, mai il resto del desktop
    scr = app.primaryScreen().grabWindow(0, g.x(), g.y(), g.width(), g.height())
    scr.save(os.path.join(OUT, name + ".png"))
print("glass attivo:", theme.GLASS)
for th in ("dark", "light"):
    settings["theme"] = th
    win.restyle()
    win.lock() if vault.unlocked else None
    win._show_lock()
    shot(f"glass-blocco-{th}")
    vault.unlock("frase-molto-lunga-123")
    win._unlocked(None)
    win.main.refresh_list(vault.entries[0]["id"])
    shot(f"glass-elenco-{th}")
    win.lock()
print("fatto", home)
