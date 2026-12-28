"""Finestre di dialogo: voce, generatore, impostazioni, cambio master password, informazioni, conferma."""
from __future__ import annotations


import base64
import os
import re
import time

from PySide6.QtCore import Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPlainTextEdit, QProgressBar, QScrollArea, QVBoxLayout, QWidget)

import common
import icons
import passkey
import theme
import updater
from generator import generate
from vault import CARD_TYPES, new_account, new_card
from common import (APP_AUTHOR, APP_NAME, APP_URL, APP_VERSION, APPDATA, AUTOLOCK_CHOICES, CLIP_CHOICES,
                    DEFAULT_CATEGORIES, doc_path, open_path)
from widgets import (BaseDialog, GeneratorPanel, GlassFrame, PasswordEdit, StrengthBar, button, copy_secret, icon_button, label,
                     run_bg)


def confirm(parent, title, text, ok_text="Conferma", danger=False, info=None):
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setTextFormat(Qt.PlainText)
    box.setIcon(QMessageBox.Warning if danger else QMessageBox.Question)
    box.setText(text)
    if info:
        box.setInformativeText(info)
    ok = box.addButton(ok_text, QMessageBox.AcceptRole)
    ok.setObjectName("danger" if danger else "primary")
    cancel = box.addButton("Annulla", QMessageBox.RejectRole)
    box.setDefaultButton(cancel)
    box.exec()
    return box.clickedButton() is ok


def message(parent, title, text, info=None, icon=QMessageBox.Information):
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setTextFormat(Qt.PlainText)
    box.setIcon(icon)
    box.setText(text)
    if info:
        box.setInformativeText(info)
    box.addButton("Ho capito", QMessageBox.AcceptRole)
    box.exec()


def _field(text, widget, hint=None):
    box = QVBoxLayout()
    box.setSpacing(6)
    box.addWidget(label(text, "small"))
    box.addWidget(widget)
    if hint:
        box.addWidget(label(hint, "small", True))
    return box


def _footer(dlg, ok_text, ok_slot, danger=False):
    row = QHBoxLayout()
    row.addStretch(1)
    cancel = button("Annulla")
    cancel.clicked.connect(dlg.reject)
    ok = button(ok_text, name="primary")
    ok.setDefault(True)
    ok.clicked.connect(ok_slot)
    row.addWidget(cancel)
    row.addWidget(ok)
    return row, ok


class AccountEditor(GlassFrame):
    """Editor di un account (sottovoce): etichetta, utente, password e codici di recupero."""
    remove_requested = Signal(object)

    def __init__(self, settings, account=None):
        super().__init__()
        self.s = settings
        acc = account or new_account()
        self.account = acc
        self._used = {c["code"] for c in acc.get("codes", []) if c.get("used")}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 16)
        lay.setSpacing(10)
        head = QHBoxLayout()
        self.title = label("Account", "h2")
        head.addWidget(self.title, 1)
        self.rm = icon_button("trash", "Rimuovi questo account", "danger_text")
        head.addWidget(self.rm)
        lay.addLayout(head)

        self.label = QLineEdit(acc.get("label", ""))
        self.label.setPlaceholderText("Facoltativa, es. Personale o Lavoro")
        self.label.setAccessibleName("Etichetta dell'account")
        self.user = QLineEdit(acc.get("username", ""))
        self.user.setPlaceholderText("Nome utente o email")
        self.user.setAccessibleName("Nome utente dell'account")
        self.pw = PasswordEdit("Password", "Password dell'account")
        self.pw.setText(acc.get("password", ""))
        self.bar = StrengthBar()
        self.gen = button("Genera", "dice", tip="Genera una password sicura (le opzioni sono nel Generatore)")
        self.codes = QPlainTextEdit("\n".join(c["code"] for c in acc.get("codes", [])))
        self.codes.setPlaceholderText("Incolla qui i codici di recupero, uno per riga")
        self.codes.setFixedHeight(76)
        self.codes.setAccessibleName("Codici di recupero, uno per riga")

        lay.addLayout(_field("ETICHETTA", self.label))
        lay.addLayout(_field("NOME UTENTE / EMAIL", self.user))
        pw_row = QHBoxLayout()
        pw_row.setSpacing(8)
        pw_row.addWidget(self.pw, 1)
        pw_row.addWidget(self.gen)
        pw_box = QVBoxLayout()
        pw_box.setSpacing(6)
        pw_box.addWidget(label("PASSWORD", "small"))
        pw_box.addLayout(pw_row)
        pw_box.addWidget(self.bar)
        lay.addLayout(pw_box)
        lay.addLayout(_field("CODICI DI RECUPERO", self.codes))

        self.pw.textChanged.connect(self.bar.set_password)
        self.bar.set_password(self.pw.text())
        self.gen.clicked.connect(self._generate)
        self.rm.clicked.connect(lambda: self.remove_requested.emit(self))

    def _generate(self):
        s = self.s
        self.pw.setText(generate(int(s["gen_length"]), s["gen_lower"], s["gen_upper"], s["gen_digits"],
                                 s["gen_symbols"], s["gen_ambiguous"]))
        self.pw.setEchoMode(QLineEdit.Normal)

    def set_index(self, i, n):
        self.title.setText(f"Account {i}" if n > 1 else "Account")
        self.rm.setVisible(n > 1)

    def is_empty(self):
        return not (self.label.text().strip() or self.user.text().strip() or self.pw.text()
                    or self.codes.toPlainText().strip())

    def data(self):
        seen, codes = set(), []
        for line in self.codes.toPlainText().splitlines():
            c = line.strip()
            if c and c not in seen:
                seen.add(c)
                codes.append(dict(code=c, used=c in self._used))     # lo stato "usato" resta se il codice è lo stesso
        out = {**self.account, "label": self.label.text().strip(), "username": self.user.text().strip(),
               "password": self.pw.text(), "codes": codes}
        if any(out[k] != self.account.get(k, "") for k in ("username", "password")):
            out["changed"] = time.time()
        return out


class EntryDialog(BaseDialog):
    def __init__(self, parent, settings, categories, entry=None):
        super().__init__(parent, "Modifica voce" if entry else "Nuova voce", 560)
        e = entry or {}
        self.settings = settings
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        top = QVBoxLayout()
        top.setContentsMargins(24, 22, 24, 8)
        top.addWidget(label(self.windowTitle(), "h1"))
        root.addLayout(top)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(24, 8, 24, 12)
        lay.setSpacing(14)

        self.title = QLineEdit(e.get("title", ""))
        self.title.setPlaceholderText("Es. Gmail")
        self.title.setAccessibleName("Nome della voce")
        self.url = QLineEdit(e.get("url", ""))
        self.url.setPlaceholderText("https://")
        self.url.setAccessibleName("Indirizzo del sito")
        self.cat = QComboBox()
        self.cat.setEditable(True)
        self.cat.setAccessibleName("Categoria")
        self.cat.addItems(list(dict.fromkeys(list(DEFAULT_CATEGORIES) + list(categories))))
        self.cat.setCurrentText(e.get("category", "") or "")
        self.cat.lineEdit().setPlaceholderText("Scegli o scrivi una categoria")
        self.notes = QPlainTextEdit(e.get("notes", ""))
        self.notes.setFixedHeight(64)
        self.notes.setAccessibleName("Note")
        self.fav = QCheckBox("Aggiungi ai preferiti")
        self.fav.setChecked(bool(e.get("fav")))
        lay.addLayout(_field("NOME DEL SITO O SERVIZIO", self.title))
        lay.addLayout(_field("SITO WEB", self.url))
        lay.addLayout(_field("CATEGORIA", self.cat))
        lay.addLayout(_field("NOTE", self.notes))
        lay.addWidget(self.fav)

        lay.addSpacing(6)
        lay.addWidget(label("Account", "h2"))
        lay.addWidget(label("Hai più account per questo sito? Aggiungili qui: ognuno ha le sue credenziali e i suoi "
                            "codici di recupero.", "muted", True))
        self.acc_box = QVBoxLayout()
        self.acc_box.setSpacing(12)
        lay.addLayout(self.acc_box)
        self.editors: list[AccountEditor] = []
        for acc in (e.get("accounts") or [None]):
            self._add_account(acc)
        add = button("Aggiungi un altro account", "plus")
        add.clicked.connect(lambda: self._add_account(None, True))
        self.add_btn = add
        lay.addWidget(add, 0, Qt.AlignLeft)
        lay.addStretch(1)
        scroll.setWidget(body)
        self.scroll = scroll
        root.addWidget(scroll, 1)

        foot = QVBoxLayout()
        foot.setContentsMargins(24, 8, 24, 20)
        foot.setSpacing(8)
        self.error = label("", "err", True)
        self.error.hide()
        foot.addWidget(self.error)
        row, self.ok = _footer(self, "Salva", self._save)
        foot.addLayout(row)
        root.addLayout(foot)

        avail = QGuiApplication.primaryScreen().availableGeometry().height()
        self.resize(580, max(520, min(820, avail - 90)))
        self.title.setFocus()

    def _add_account(self, account, focus=False):
        ed = AccountEditor(self.settings, account)
        ed.remove_requested.connect(self._remove_account)
        self.acc_box.addWidget(ed)
        self.editors.append(ed)
        self._renumber()
        if focus:
            ed.user.setFocus()
            QTimer.singleShot(0, lambda: self.scroll.ensureWidgetVisible(ed, 0, 60))

    def _remove_account(self, ed):
        if len(self.editors) <= 1:
            return
        self.editors.remove(ed)
        self.acc_box.removeWidget(ed)
        ed.setParent(None)
        ed.deleteLater()
        self._renumber()

    def _renumber(self):
        for i, ed in enumerate(self.editors, 1):
            ed.set_index(i, len(self.editors))

    def _save(self):
        if not self.title.text().strip():
            self.error.setText("Dai un nome alla voce, così la ritrovi facilmente.")
            self.error.show()
            self.title.setFocus()
            return
        self.accept()

    def result_data(self):
        return dict(title=self.title.text().strip(), url=self.url.text().strip(), notes=self.notes.toPlainText().strip(),
                    category=self.cat.currentText().strip(), fav=self.fav.isChecked(),
                    accounts=[ed.data() for ed in self.editors if not ed.is_empty()])


class CardDialog(BaseDialog):
    """Aggiunta/modifica di una carta: credito, debito o bancomat. Il numero è l'unico dato obbligatorio."""

    def __init__(self, parent, entry=None, ctype="credit"):
        super().__init__(parent, "Modifica carta" if entry else "Nuova carta", 520)
        e = entry or {}
        c = new_card(**(e.get("card") or {}), **({} if e.get("card") else {"type": ctype}))
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        top = QVBoxLayout()
        top.setContentsMargins(24, 22, 24, 8)
        top.addWidget(label(self.windowTitle(), "h1"))
        root.addLayout(top)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(24, 8, 24, 12)
        lay.setSpacing(14)

        self.type = QComboBox()
        self.type.setAccessibleName("Tipo di carta")
        for key, text in CARD_TYPES.items():
            self.type.addItem(text, key)
        self.type.setCurrentIndex(max(0, self.type.findData(c["type"])))
        self.title = QLineEdit(e.get("title", ""))
        self.title.setPlaceholderText("Es. Visa Intesa (se lasci vuoto lo scelgo io)")
        self.title.setAccessibleName("Nome della carta")
        self.bank = QLineEdit(c["bank"])
        self.bank.setPlaceholderText("Es. Intesa Sanpaolo")
        self.bank.setAccessibleName("Banca o emittente")
        self.number = QLineEdit(c["number"])
        self.number.setPlaceholderText("1234 5678 9012 3456")
        self.number.setAccessibleName("Numero della carta")
        self.number.setMaxLength(23)
        self.number.textEdited.connect(self._format_number)
        self.holder = QLineEdit(c["holder"])
        self.holder.setPlaceholderText("Nome e cognome come sulla carta")
        self.holder.setAccessibleName("Intestatario")
        self.expiry = QLineEdit(c["expiry"])
        self.expiry.setPlaceholderText("MM/AA")
        self.expiry.setMaxLength(5)
        self.expiry.setAccessibleName("Scadenza")
        self.expiry.textEdited.connect(self._format_expiry)
        self.cvc = PasswordEdit("CVC / CVV", "CVC")
        self.cvc.setText(c["cvc"])
        self.cvc.setMaxLength(4)
        self.pin = PasswordEdit("PIN", "PIN")
        self.pin.setText(c["pin"])
        self.pin.setMaxLength(8)
        self.key6 = PasswordEdit("Key6", "Key6")
        self.key6.setText(c["key6"])
        self.notes = QPlainTextEdit(e.get("notes", ""))
        self.notes.setFixedHeight(64)
        self.notes.setAccessibleName("Note")
        self.fav = QCheckBox("Aggiungi ai preferiti")
        self.fav.setChecked(bool(e.get("fav")))

        lay.addLayout(_field("TIPO", self.type))
        lay.addLayout(_field("NOME DELLA CARTA", self.title))
        lay.addLayout(_field("NUMERO DELLA CARTA", self.number))
        lay.addLayout(_field("INTESTATARIO", self.holder))
        row = QHBoxLayout()
        row.setSpacing(14)
        for text, w in (("SCADENZA", self.expiry), ("CVC", self.cvc)):
            row.addLayout(_field(text, w), 1)
        lay.addLayout(row)
        row2 = QHBoxLayout()
        row2.setSpacing(14)
        row2.addLayout(_field("PIN", self.pin), 1)
        row2.addLayout(_field("KEY6", self.key6), 1)
        lay.addLayout(row2)
        lay.addLayout(_field("BANCA O EMITTENTE", self.bank))
        lay.addLayout(_field("NOTE", self.notes))
        lay.addWidget(self.fav)
        lay.addStretch(1)
        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        foot = QVBoxLayout()
        foot.setContentsMargins(24, 8, 24, 20)
        foot.setSpacing(8)
        self.error = label("", "err", True)
        self.error.hide()
        foot.addWidget(self.error)
        frow, self.ok = _footer(self, "Salva", self._save)
        foot.addLayout(frow)
        root.addLayout(foot)
        avail = QGuiApplication.primaryScreen().availableGeometry().height()
        self.resize(540, max(520, min(780, avail - 90)))
        self.number.setFocus()

    def _format_number(self, text):
        digits = re.sub(r"\D", "", text)[:19]
        self.number.setText(" ".join(digits[i:i + 4] for i in range(0, len(digits), 4)))

    def _format_expiry(self, text):
        digits = re.sub(r"\D", "", text)[:4]
        self.expiry.setText(digits if len(digits) < 3 else f"{digits[:2]}/{digits[2:]}")

    def _fail(self, msg, widget):
        self.error.setText(msg)
        self.error.show()
        widget.setFocus()

    def _save(self):
        digits = re.sub(r"\D", "", self.number.text())
        if not 8 <= len(digits) <= 19:
            return self._fail("Inserisci il numero della carta (da 8 a 19 cifre).", self.number)
        exp = self.expiry.text().strip()
        if exp and not re.fullmatch(r"(0[1-9]|1[0-2])/\d\d", exp):
            return self._fail("La scadenza va scritta come MM/AA, per esempio 09/28.", self.expiry)
        for w, lo, hi, nome in ((self.cvc, 3, 4, "Il CVC"), (self.pin, 4, 8, "Il PIN")):
            t = w.text().strip()
            if t and not (t.isdigit() and lo <= len(t) <= hi):
                return self._fail(f"{nome} deve avere da {lo} a {hi} cifre.", w)
        self.accept()

    def result_data(self):
        number = re.sub(r"\D", "", self.number.text())
        ctype = self.type.currentData()
        title = self.title.text().strip() or f"{CARD_TYPES[ctype]} •••• {number[-4:]}"
        card = new_card(type=ctype, bank=self.bank.text().strip(), number=number, holder=self.holder.text().strip(),
                        expiry=self.expiry.text().strip(), cvc=self.cvc.text().strip(), key6=self.key6.text().strip(),
                        pin=self.pin.text().strip())
        return dict(kind="card", title=title, url="", notes=self.notes.toPlainText().strip(), category="",
                    fav=self.fav.isChecked(), accounts=[], card=card)


class RecoveryKeyDialog(BaseDialog):
    """Mostra la chiave di recupero: unico modo per riaprire l'archivio se si dimentica la master password."""

    def __init__(self, parent, window, first_time):
        super().__init__(parent, "Chiave di recupero", 520)
        self.w, self.first_time = window, first_time
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(14)
        lay.addWidget(label("La tua chiave di recupero", "h1"))
        lay.addWidget(label("Se dimentichi la master password, questa chiave è l'unico modo per riaprire l'archivio. "
                            "Non è salvata in chiaro da nessuna parte: conservala fuori da questo computer (su carta, "
                            "su un altro dispositivo, in cassaforte).", "muted", True))
        card = GlassFrame()
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 16, 16, 16)
        self.key = label("", "mono")
        self.key.setTextFormat(Qt.PlainText)
        self.key.setAlignment(Qt.AlignCenter)
        self.key.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.key.setAccessibleName("Chiave di recupero")
        cl.addWidget(self.key)
        lay.addWidget(card)
        row = QHBoxLayout()
        self.copy_btn = button("Copia", "copy", tip="Copia la chiave negli appunti")
        self.save_btn = button("Salva in un file…", "download", tip="Salva la chiave in un file di testo")
        self.copy_btn.clicked.connect(self._copy)
        self.save_btn.clicked.connect(self._save)
        row.addWidget(self.copy_btn)
        row.addWidget(self.save_btn)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(label("Non spedirla per email e non lasciarla in un file sul PC: chiunque la trovi potrebbe aprire "
                            "il tuo archivio. Un file salvato non è cifrato: mettilo su una chiavetta, poi cancellalo "
                            "dal computer.", "small", True))
        self.ack = QCheckBox("L'ho salvata in un posto sicuro")
        foot = QHBoxLayout()
        if first_time:
            lay.addWidget(self.ack)
        else:
            new = button("Genera una nuova chiave", "refresh", "dangerghost", color="danger_text",
                         tip="La chiave attuale smetterà di funzionare")
            new.clicked.connect(self._regen)
            foot.addWidget(new)
        foot.addStretch(1)
        self.cont = button("Continua" if first_time else "Chiudi", name="primary")
        self.cont.setDefault(True)
        self.cont.clicked.connect(self.accept)
        if first_time:
            self.cont.setEnabled(False)
            self.ack.toggled.connect(self.cont.setEnabled)
        foot.addWidget(self.cont)
        lay.addLayout(foot)
        self._refresh()

    def reject(self):
        if self.first_time and not self.ack.isChecked():
            if not confirm(self, "Chiudere senza salvare la chiave?",
                           "Non hai confermato di aver salvato la chiave di recupero.", "Chiudi comunque", True,
                           "Potrai rivederla in Impostazioni > Chiave di recupero.", ):
                return
        super().reject()

    def _refresh(self):
        self.key.setText(self.w.vault.recovery_key or "")

    def _copy(self):
        copy_secret(self.w.vault.recovery_key, self.w.settings["clip_clear_s"])
        self.copy_btn.setText("Copiata")

    def _save(self):
        path, _ = QFileDialog.getSaveFileName(self, "Salva la chiave di recupero", "cassaforte-chiave-di-recupero.txt",
                                              "File di testo (*.txt)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("CASSAFORTE - CHIAVE DI RECUPERO\n\nServe a riaprire l'archivio se dimentichi la master password.\n"
                        "Conservala fuori dal computer e non condividerla.\n\n" + self.w.vault.recovery_key + "\n")
            self.save_btn.setText("Salvata")
        except OSError as exc:
            message(self, "Salvataggio non riuscito", "Non sono riuscito a scrivere il file.", exc.strerror or str(exc),
                    QMessageBox.Warning)

    def _regen(self):
        if not confirm(self, "Genera una nuova chiave", "La chiave di recupero attuale smetterà di funzionare.",
                       "Genera", True, "Dovrai salvare quella nuova."):
            return
        run_bg(self.w.vault.new_recovery_key, lambda _: (self._refresh(), self.copy_btn.setText("Copia"),
                                                         self.save_btn.setText("Salva in un file…")),
               lambda exc: message(self, "Operazione non riuscita", "Non sono riuscito a creare la nuova chiave.",
                                   str(exc), QMessageBox.Warning))


class AskPasswordDialog(BaseDialog):
    """Richiede di nuovo la master password prima di mostrare dati sensibili."""

    def __init__(self, parent, vault, text):
        super().__init__(parent, "Conferma la master password", 420)
        self.vault = vault
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(12)
        lay.addWidget(label("Conferma la master password", "h1"))
        lay.addWidget(label(text, "muted", True))
        self.pw = PasswordEdit("Master password", "Master password")
        lay.addWidget(self.pw)
        self.msg = label("", "err", True)
        lay.addWidget(self.msg)
        row, self.ok = _footer(self, "Continua", self._go)
        lay.addLayout(row)
        self.pw.returnPressed.connect(self._go)
        self.pw.setFocus()

    def _go(self):
        if not self.pw.text():
            return
        self.ok.setEnabled(False)
        pw = self.pw.text()
        run_bg(lambda: self.vault.verify(pw), self._done, lambda exc: self._fail(str(exc)))

    def _done(self, good):
        if good:
            self.accept()
        else:
            self._fail("Master password errata.")

    def _fail(self, text):
        self.msg.setText(text)
        self.ok.setEnabled(True)
        self.pw.selectAll()
        self.pw.setFocus()


class ResetDialog(BaseDialog):
    """Password dimenticata: chiave di recupero + nuova master password."""

    def __init__(self, parent, vault):
        super().__init__(parent, "Reimposta la master password", 480)
        self.vault = vault
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(12)
        lay.addWidget(label("Reimposta la master password", "h1"))
        lay.addWidget(label("Inserisci la chiave di recupero che hai salvato quando hai creato l'archivio, poi scegli una "
                            "nuova master password. Le tue password non vanno perse.", "muted", True))
        self.key = QLineEdit()
        self.key.setPlaceholderText("XXXXX-XXXXX-XXXXX-XXXXX-XXXXX-XXXXX")
        self.key.setMaxLength(48)
        self.key.setAccessibleName("Chiave di recupero")
        self.new = PasswordEdit("Nuova master password", "Nuova master password")
        self.rep = PasswordEdit("Ripeti la nuova master password", "Ripeti la nuova master password")
        self.bar = StrengthBar()
        lay.addLayout(_field("CHIAVE DI RECUPERO", self.key))
        lay.addLayout(_field("NUOVA MASTER PASSWORD", self.new))
        lay.addWidget(self.bar)
        lay.addLayout(_field("RIPETI", self.rep))
        self.msg = label("", "err", True)
        lay.addWidget(self.msg)
        row, self.ok = _footer(self, "Reimposta", self._go)
        lay.addLayout(row)
        self.new.textChanged.connect(self.bar.set_password)
        self.key.setFocus()

    def _go(self):
        if len(self.new.text()) < 10:
            return self._fail("La nuova master password deve avere almeno 10 caratteri.")
        if self.new.text() != self.rep.text():
            return self._fail("Le due password nuove non coincidono.")
        self.ok.setEnabled(False)
        self.ok.setText("Un attimo…")
        key, new = self.key.text(), self.new.text()
        run_bg(lambda: self.vault.reset_with_recovery(key, new), lambda _: self.accept(), self._error)

    def _error(self, exc):
        from vault import WrongRecoveryKey
        if isinstance(exc, WrongRecoveryKey):
            self._fail("La chiave di recupero non è corretta. Controlla di averla scritta per intero.")
        else:
            self._fail(f"Non sono riuscito a reimpostare la password: {exc}")

    def _fail(self, text):
        self.msg.setText(text)
        self.ok.setEnabled(True)
        self.ok.setText("Reimposta")


class GeneratorDialog(BaseDialog):
    def __init__(self, parent, settings, clip_s):
        super().__init__(parent, "Generatore di password", 480)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(14)
        lay.addWidget(label("Generatore di password", "h1"))
        lay.addWidget(label("Le password sono create sul tuo computer con un generatore casuale sicuro.", "muted", True))
        self.panel = GeneratorPanel(settings)
        lay.addWidget(self.panel)
        row = QHBoxLayout()
        row.addStretch(1)
        close = button("Chiudi")
        close.clicked.connect(self.accept)
        cp = button("Copia password", "copy", "primary")
        cp.setDefault(True)
        cp.clicked.connect(lambda: (copy_secret(self.panel.password, clip_s), cp.setText("Copiata")))
        row.addWidget(close)
        row.addWidget(cp)
        lay.addLayout(row)


class ChangeMasterDialog(BaseDialog):
    def __init__(self, parent, vault):
        super().__init__(parent, "Cambia master password", 460)
        self.vault = vault
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(14)
        lay.addWidget(label("Cambia master password", "h1"))
        self.old = PasswordEdit("Master password attuale", "Master password attuale")
        self.new = PasswordEdit("Nuova master password", "Nuova master password")
        self.rep = PasswordEdit("Ripeti la nuova master password", "Ripeti la nuova master password")
        self.bar = StrengthBar()
        lay.addLayout(_field("ATTUALE", self.old))
        lay.addLayout(_field("NUOVA", self.new))
        lay.addWidget(self.bar)
        lay.addLayout(_field("RIPETI", self.rep))
        self.msg = label("", "err", True)
        lay.addWidget(self.msg)
        row, self.ok = _footer(self, "Cambia password", self._go)
        lay.addLayout(row)
        self.new.textChanged.connect(self.bar.set_password)
        self.old.setFocus()

    def _go(self):
        new = self.new.text()
        if len(new) < 10:
            return self._err("La nuova master password deve avere almeno 10 caratteri.")
        if new != self.rep.text():
            return self._err("Le due password nuove non coincidono.")
        self.ok.setEnabled(False)
        self.ok.setText("Verifica in corso…")
        old = self.old.text()

        def work():
            if not self.vault.verify(old):
                return False
            # la passkey si rinnova con un sale nuovo (Windows Hello chiede la conferma); se non va, si toglie
            old_pk = dict(self.vault.passkey) if self.vault.passkey else None
            fresh = None
            if old_pk:
                try:
                    cid = base64.b64decode(old_pk["id"])
                    salt = os.urandom(32)
                    fresh = (cid, salt, passkey.get_secret(cid, salt))
                except Exception:
                    fresh = None
            self.vault.change_master(new, fresh)
            self.passkey_dropped = bool(old_pk) and fresh is None
            if self.passkey_dropped:
                passkey.forget(base64.b64decode(old_pk["id"]))
            return True

        run_bg(work, self._done, lambda exc: (self._err("Non è stato possibile salvare: " + str(exc))))

    def _done(self, ok):
        if ok:
            self.accept()
        else:
            self._err("La master password attuale non è corretta.")

    def _err(self, text):
        self.msg.setText(text)
        self.ok.setEnabled(True)
        self.ok.setText("Cambia password")


class DownloadTask(QThread):
    """Scarica l'installer fuori dal thread dell'interfaccia."""
    progress = Signal(int, int)
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, update):
        super().__init__()
        self.update = update
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            self.done.emit(updater.download(self.update, progress=self.progress.emit, cancelled=lambda: self._cancel))
        except updater.Cancelled:
            self.failed.emit("")
        except updater.UpdateError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:                      # mai un traceback all'utente
            common.log.exception("aggiornamento")
            self.failed.emit(f"Aggiornamento non riuscito ({exc}).")


class UpdateBox(QFrame):
    """«Cerca aggiornamenti»: controlla GitHub solo su richiesta e installa la nuova versione senza passare dal sito."""

    def __init__(self, apply_update, found=None):
        super().__init__()
        self.apply_update = apply_update
        self.found = None
        self.task = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.msg = label("", "small", True)
        self.msg.setAlignment(Qt.AlignCenter)
        self.msg.hide()
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.hide()
        row = QHBoxLayout()
        row.addStretch(1)
        self.btn = button("Cerca aggiornamenti", "refresh", tip="Controlla se su GitHub c'è una versione più recente")
        self.btn.clicked.connect(self._clicked)
        self.cancel = button("Annulla", name="linkbtn")
        self.cancel.clicked.connect(lambda: self.task and self.task.cancel())
        self.cancel.hide()
        self.notes = button("Novità", name="linkbtn")
        self.notes.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self._notes())))
        self.notes.hide()
        for w in (self.btn, self.notes, self.cancel):
            row.addWidget(w)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(self.msg)
        lay.addWidget(self.bar)
        if isinstance(found, updater.Update):        # (da un clic il segnale passa un bool: va ignorato)
            self._checked(found)

    def _say(self, text, error=False):
        self.msg.setObjectName("err" if error else "small")
        self.msg.style().unpolish(self.msg)
        self.msg.style().polish(self.msg)
        self.msg.setText(text)
        self.msg.setVisible(bool(text))
        QTimer.singleShot(0, self._grow)

    def _grow(self):
        """La finestra Informazioni cresce quando compare il messaggio, così niente resta tagliato."""
        w = self.window()
        w.setMinimumHeight(0)
        w.resize(w.width(), max(w.sizeHint().height(), w.minimumSizeHint().height()))

    def _clicked(self):
        if self.found:
            return self._install()
        self.btn.setEnabled(False)
        self._say("Controllo in corso…")
        run_bg(updater.check, self._checked, lambda exc: self._failed(str(exc)))

    def _checked(self, upd):
        self.btn.setEnabled(True)
        if upd is None:
            return self._say(f"Hai già l'ultima versione ({APP_VERSION}).")
        self.found = upd
        self.notes.show()
        self.btn.setText(f"Scarica e installa la {upd.version}")
        self.btn.setIcon(icons.icon("download", "on_accent"))
        self.btn.setObjectName("primary")
        self.btn.style().unpolish(self.btn)
        self.btn.style().polish(self.btn)
        self._say(f"È disponibile la versione {upd.version} (tu hai la {APP_VERSION}). "
                  "L'archivio non viene toccato: i tuoi dati restano dove sono.")

    def _failed(self, text):
        self.btn.setEnabled(True)
        self._say(text or "Operazione non riuscita.", True)

    def _notes(self) -> str:
        """Pagina delle novità: solo https://github.com/..., altrimenti l'elenco delle release."""
        from urllib.parse import urlsplit
        url = self.found.notes_url if self.found else updater.RELEASES_PAGE
        try:
            u = urlsplit(url)
            if u.scheme == "https" and u.hostname == "github.com":
                return url
        except ValueError:
            pass
        return updater.RELEASES_PAGE

    def _install(self):
        folder = updater.install_dir()
        if folder is None or not updater.can_write(folder):
            self._say("Da qui non posso aggiornare da solo: apro la pagina di GitHub per scaricare l'installer.", True)
            QDesktopServices.openUrl(QUrl(self._notes()))
            return
        if not confirm(self, "Aggiorna Cassaforte", f"Scarico e installo la versione {self.found.version}.",
                       "Aggiorna e riavvia", False, "Cassaforte si chiude, si aggiorna e si riapre da sola: dovrai solo "
                       "reinserire la master password. Le tue password e le impostazioni non vengono modificate."):
            return
        self.btn.setEnabled(False)
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.show()
        self.cancel.show()
        self._say("Scarico l'aggiornamento…")
        self.task = DownloadTask(self.found)
        self.task.progress.connect(self._progress)
        self.task.done.connect(self._downloaded)
        self.task.failed.connect(self._dl_failed)
        self.task.finished.connect(self.task.deleteLater)
        self.task.start()

    def _progress(self, got, total):
        self.bar.setValue(int(got * 100 / max(total, 1)))
        self._say(f"Scarico l'aggiornamento… {got / 1_048_576:.0f} di {total / 1_048_576:.0f} MB")

    def _dl_failed(self, text):
        self.bar.hide()
        self.cancel.hide()
        self._failed(text or "Scaricamento annullato.")

    def _downloaded(self, path):
        self.bar.setRange(0, 0)
        self.cancel.hide()
        self._say("Scaricato e verificato. Avvio l'installazione…")
        if not self.apply_update(path, self.found.sha256):
            self._dl_failed("Non sono riuscito ad avviare l'installer.")


class AboutDialog(BaseDialog):
    def __init__(self, parent, apply_update=None, found=None):
        super().__init__(parent, f"Informazioni su {APP_NAME}", 440)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 26, 28, 22)
        lay.setSpacing(8)
        ic = QLabel()
        ic.setPixmap(icons.app_icon_pixmap(160).scaled(72, 72, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        ic.setAlignment(Qt.AlignCenter)
        lay.addWidget(ic)
        t = label(APP_NAME, "h1")
        t.setAlignment(Qt.AlignCenter)
        lay.addWidget(t)
        v = label(f"Versione {APP_VERSION}", "muted")
        v.setAlignment(Qt.AlignCenter)
        lay.addWidget(v)
        lay.addSpacing(6)
        d = label("Il tuo archivio di password, cifrato e salvato solo su questo computer.", "muted", True)
        d.setAlignment(Qt.AlignCenter)
        lay.addWidget(d)
        c = label(f"© 2026 {APP_AUTHOR} — Licenza MIT", "small")
        c.setAlignment(Qt.AlignCenter)
        lay.addWidget(c)
        lay.addSpacing(6)
        credits = label("Realizzato con Qt for Python (PySide6, LGPL), cryptography (Apache-2.0 / BSD) e icone Lucide (ISC). "
                        "I testi completi delle licenze sono nella cartella «licenses».", "small", True)
        credits.setAlignment(Qt.AlignCenter)
        lay.addWidget(credits)
        row = QHBoxLayout()
        row.addStretch(1)
        for text, target in (("Licenza", ("LICENSE.txt",)), ("Componenti di terze parti",
                                                              ("licenses/THIRD-PARTY-NOTICES.txt",))):
            b = button(text, name="linkbtn")
            b.clicked.connect(lambda _=False, t=target: open_path(doc_path(*t)))
            row.addWidget(b)
        site = button("Sito del progetto", name="linkbtn")
        site.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(APP_URL)))
        row.addWidget(site)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addSpacing(4)
        lay.addWidget(UpdateBox(apply_update or (lambda *_a: False), found))
        lay.addSpacing(4)
        close = button("Chiudi", name="primary")
        close.setDefault(True)
        close.clicked.connect(self.accept)
        lay.addWidget(close, 0, Qt.AlignCenter)


class SettingsDialog(BaseDialog):
    def __init__(self, parent, window):
        super().__init__(parent, "Impostazioni", 520)
        self.w = window
        s = window.settings
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(14)
        lay.addWidget(label("Impostazioni", "h1"))

        def card(title):
            f = GlassFrame()
            v = QVBoxLayout(f)
            v.setContentsMargins(16, 14, 16, 14)
            v.setSpacing(10)
            v.addWidget(label(title, "h2"))
            lay.addWidget(f)
            return v

        def row(text, widget):
            h = QHBoxLayout()
            h.addWidget(label(text), 1)
            h.addWidget(widget)
            return h

        a = card("Aspetto")
        self.theme = QComboBox()
        self.theme.setAccessibleName("Tema")
        for k in theme.THEMES:
            self.theme.addItem(theme.THEME_LABELS[k], k)
        self.theme.setCurrentIndex(self.theme.findData(s["theme"]))
        self.theme.currentIndexChanged.connect(self._theme)
        a.addLayout(row("Tema", self.theme))

        b = card("Sicurezza")
        self.lock = QComboBox()
        self.lock.setAccessibleName("Blocco automatico")
        for m, t in AUTOLOCK_CHOICES:
            self.lock.addItem(t, m)
        self.lock.setCurrentIndex(max(self.lock.findData(s["autolock_min"]), 0))
        self.lock.currentIndexChanged.connect(lambda: self._set("autolock_min", self.lock.currentData()))
        b.addLayout(row("Blocca dopo inattività", self.lock))
        self.clip = QComboBox()
        self.clip.setAccessibleName("Svuota gli appunti dopo")
        for sec, t in CLIP_CHOICES:
            self.clip.addItem(t, sec)
        self.clip.setCurrentIndex(max(self.clip.findData(s["clip_clear_s"]), 0))
        self.clip.currentIndexChanged.connect(lambda: self._set("clip_clear_s", self.clip.currentData()))
        b.addLayout(row("Svuota gli appunti dopo", self.clip))
        self.minlock = QCheckBox("Blocca quando riduco la finestra a icona")
        self.minlock.setChecked(bool(s["lock_on_minimize"]))
        self.minlock.toggled.connect(lambda v: self._set("lock_on_minimize", v))
        b.addWidget(self.minlock)
        self.autoupd = QCheckBox("Avvisami quando esce una nuova versione (controlla GitHub all'avvio)")
        self.autoupd.setChecked(bool(s["check_updates"]))
        self.autoupd.toggled.connect(lambda v: self._set("check_updates", v))
        b.addWidget(self.autoupd)
        self.siteicons = QCheckBox("Mostra le icone dei siti (le scarica dai siti che hai salvato)")
        self.siteicons.setChecked(bool(s["show_icons"]))
        self.siteicons.toggled.connect(lambda v: (self._set("show_icons", v), window.refresh_icons()))
        b.addWidget(self.siteicons)
        pr = QHBoxLayout()
        chg = button("Cambia master password…", "key")
        chg.clicked.connect(window.change_master)
        rec = button("Chiave di recupero…", "shield")
        rec.clicked.connect(window.show_recovery)
        pr.addWidget(chg)
        pr.addWidget(rec)
        pr.addStretch(1)
        b.addLayout(pr)
        self.pkbtn = button("", "key")
        self.pkbtn.clicked.connect(self._passkey)
        self._pk_label()
        b.addWidget(self.pkbtn, 0, Qt.AlignLeft)

        c = card("Dati")
        hint = label("L'archivio è cifrato e resta in questo computer. Un file CSV esportato NON è cifrato.", "small", True)
        c.addWidget(hint)
        r = QHBoxLayout()
        for text, ic, fn in (("Importa CSV…", "upload", window.import_csv), ("Esporta CSV…", "download", window.export_csv),
                             ("Copia di backup…", "shield", window.backup)):
            bt = button(text, ic)
            bt.clicked.connect(fn)
            r.addWidget(bt)
        r.addStretch(1)
        c.addLayout(r)
        tr = button("Trasferisci tra dispositivi…", "refresh", tip="Invia o ricevi l'archivio da un altro PC o telefono nella stessa rete")
        tr.clicked.connect(lambda: window.open_transfer(self))
        c.addWidget(tr, 0, Qt.AlignLeft)
        op = button("Apri cartella dei dati", "folder", name="linkbtn")
        op.clicked.connect(lambda: open_path(APPDATA))
        c.addWidget(op, 0, Qt.AlignLeft)

        close = button("Fatto", name="primary")
        close.setDefault(True)
        close.clicked.connect(self.accept)
        lay.addWidget(close, 0, Qt.AlignRight)

    def _pk_label(self):
        self.pkbtn.setText("Togli la passkey…" if self.w.passkey_enabled() else "Sblocca con passkey (Windows Hello)…")

    def _passkey(self):
        self.w.toggle_passkey(self)
        self._pk_label()

    def _set(self, k, v):
        self.w.settings[k] = v
        self.w.settings.save()
        self.w.settings_changed()

    def _theme(self):
        self._set("theme", self.theme.currentData())
        self.w.restyle()
        theme.titlebar(self)
