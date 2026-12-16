"""Finestre di dialogo: voce, generatore, impostazioni, cambio master password, informazioni, conferma."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget)

import icons
import theme
from common import (APP_AUTHOR, APP_NAME, APP_URL, APP_VERSION, APPDATA, AUTOLOCK_CHOICES, CLIP_CHOICES,
                    DEFAULT_CATEGORIES, doc_path, open_path)
from widgets import (BaseDialog, GeneratorPanel, PasswordEdit, StrengthBar, button, copy_secret, icon_button, label,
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


class EntryDialog(BaseDialog):
    def __init__(self, parent, settings, categories, entry=None):
        super().__init__(parent, "Modifica voce" if entry else "Nuova voce", 520)
        self.entry = entry or {}
        e = self.entry
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(14)
        lay.addWidget(label(self.windowTitle(), "h1"))

        self.title = QLineEdit(e.get("title", ""))
        self.title.setPlaceholderText("Es. Gmail personale")
        self.title.setAccessibleName("Nome della voce")
        self.user = QLineEdit(e.get("username", ""))
        self.user.setPlaceholderText("Nome utente o email")
        self.user.setAccessibleName("Nome utente")
        self.pw = PasswordEdit("Password", "Password")
        self.pw.setText(e.get("password", ""))
        self.bar = StrengthBar()
        self.url = QLineEdit(e.get("url", ""))
        self.url.setPlaceholderText("https://")
        self.url.setAccessibleName("Indirizzo del sito")
        self.cat = QComboBox()
        self.cat.setEditable(True)
        self.cat.setAccessibleName("Categoria")
        cats = list(dict.fromkeys(list(DEFAULT_CATEGORIES) + list(categories)))
        self.cat.addItems(cats)
        self.cat.setCurrentText(e.get("category", "") or "")
        self.cat.lineEdit().setPlaceholderText("Scegli o scrivi una categoria")
        self.notes = QPlainTextEdit(e.get("notes", ""))
        self.notes.setFixedHeight(78)
        self.notes.setAccessibleName("Note")
        self.fav = QCheckBox("Aggiungi ai preferiti")
        self.fav.setChecked(bool(e.get("fav")))

        lay.addLayout(_field("NOME", self.title))
        lay.addLayout(_field("NOME UTENTE / EMAIL", self.user))

        pw_row = QHBoxLayout()
        pw_row.setSpacing(8)
        pw_row.addWidget(self.pw, 1)
        self.gen_btn = button("Genera", "dice", tip="Apri il generatore di password")
        self.gen_btn.setCheckable(True)
        pw_row.addWidget(self.gen_btn)
        pw_box = QVBoxLayout()
        pw_box.setSpacing(6)
        pw_box.addWidget(label("PASSWORD", "small"))
        pw_box.addLayout(pw_row)
        pw_box.addWidget(self.bar)
        lay.addLayout(pw_box)

        self.gen = GeneratorPanel(settings, "Usa questa password")
        self.gen_frame = QFrame()
        self.gen_frame.setObjectName("card")
        gl = QVBoxLayout(self.gen_frame)
        gl.setContentsMargins(14, 14, 14, 14)
        gl.addWidget(self.gen)
        self.gen_frame.hide()
        lay.addWidget(self.gen_frame)

        lay.addLayout(_field("SITO WEB", self.url))
        lay.addLayout(_field("CATEGORIA", self.cat))
        lay.addLayout(_field("NOTE", self.notes))
        lay.addWidget(self.fav)
        self.error = label("", "err", True)
        self.error.hide()
        lay.addWidget(self.error)
        row, self.ok = _footer(self, "Salva", self._save)
        lay.addLayout(row)

        self.gen_btn.toggled.connect(self.gen_frame.setVisible)
        self.gen_btn.toggled.connect(lambda _: self.adjustSize())
        self.gen.generated.connect(self._use)
        self.pw.textChanged.connect(self.bar.set_password)
        self.bar.set_password(self.pw.text())
        self.title.setFocus()

    def _use(self, pw):
        self.pw.setText(pw)
        self.pw.setEchoMode(QLineEdit.Normal)
        self.gen_btn.setChecked(False)

    def _save(self):
        if not self.title.text().strip():
            self.error.setText("Dai un nome alla voce, così la ritrovi facilmente.")
            self.error.show()
            self.title.setFocus()
            return
        self.accept()

    def result_data(self):
        url = self.url.text().strip()
        return dict(title=self.title.text().strip(), username=self.user.text().strip(), password=self.pw.text(),
                    url=url, notes=self.notes.toPlainText().strip(), category=self.cat.currentText().strip(),
                    fav=self.fav.isChecked())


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
            self.vault.change_master(new)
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


class AboutDialog(BaseDialog):
    def __init__(self, parent):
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
            f = QFrame()
            f.setObjectName("card")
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
        chg = button("Cambia master password…", "key")
        chg.clicked.connect(window.change_master)
        b.addWidget(chg, 0, Qt.AlignLeft)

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
        op = button("Apri cartella dei dati", "folder", name="linkbtn")
        op.clicked.connect(lambda: open_path(APPDATA))
        c.addWidget(op, 0, Qt.AlignLeft)

        close = button("Fatto", name="primary")
        close.setDefault(True)
        close.clicked.connect(self.accept)
        lay.addWidget(close, 0, Qt.AlignRight)

    def _set(self, k, v):
        self.w.settings[k] = v
        self.w.settings.save()
        self.w.settings_changed()

    def _theme(self):
        self._set("theme", self.theme.currentData())
        self.w.restyle()
        theme.titlebar(self)
