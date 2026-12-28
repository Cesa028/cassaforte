"""Finestra «Trasferisci tra dispositivi»: elenco dei dispositivi in rete, conferma del codice, scelta tra unire e
sostituire (la fa chi riceve), avanzamento ed esito."""
from __future__ import annotations

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QProgressBar, QRadioButton, QStackedWidget, QVBoxLayout,
                               QWidget)

from discovery import Discovery
from transfer import PORT, RECEIVE, SEND, Transfer, device_name, local_addresses, parse_address
from vault import VaultError
from widgets import BaseDialog, GlassFrame, PasswordEdit, button, label, run_bg


class _Bridge(QObject):
    """Porta gli eventi dai thread di rete a quello dell'interfaccia."""
    event = Signal(tuple)
    devices = Signal(list)


def _plain(text, name=None, wrap=True):
    """Etichetta con testo che può contenere il nome scelto dall'altro dispositivo: mai interpretato come HTML."""
    l = label("", name, wrap)
    l.setTextFormat(Qt.PlainText)
    l.setText(text)
    return l


class TransferDialog(BaseDialog):
    def __init__(self, parent, window):
        super().__init__(parent, "Trasferisci tra dispositivi", 540)
        self.w, self.session = window, None
        self.can_send = window.vault.exists
        self._ended = False
        self._merge = False                           # scelta di chi riceve: unire o sostituire
        self._received = b""                          # archivio da unire, in attesa della sua master password
        self.name = device_name()
        self._bridge = _Bridge()
        self._bridge.event.connect(self._event)
        self._bridge.devices.connect(self._show_devices)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        self.pages = QStackedWidget()
        lay.addWidget(self.pages)
        self.find = self._find_page()
        self.compare = self._compare_page()
        self.status = self._status_page()
        self.ask = self._ask_page()
        for p in (self.find, self.compare, self.status, self.ask):
            self.pages.addWidget(p)

        self.transfer = Transfer(self.name, self.can_send, window.vault.file_bytes, self._apply,
                                 lambda *e: self._bridge.event.emit(e))
        ips = local_addresses()
        port = "" if self.transfer.port in (0, PORT) else f":{self.transfer.port}"
        self.me.setText(f"Questo computer: {self.name}" + (f" ({ips[0]}{port})" if ips and self.transfer.port else ""))
        self.discovery = Discovery(self.name, self.transfer.port, self.can_send, self._bridge.devices.emit)
        self._show_devices([])

    # ---- pagine ----
    @staticmethod
    def _page():
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(14)
        return page, v

    def _find_page(self):
        page, v = self._page()
        v.addWidget(label("Trasferisci tra dispositivi", "h1"))
        v.addWidget(label("Apri «Trasferisci tra dispositivi» anche sull'altro PC o telefono, collegato alla stessa rete. "
                          "Poi sceglilo qui sotto.", "muted", True))
        self.error = _plain("", "err")
        self.error.hide()
        v.addWidget(self.error)
        self.card = GlassFrame()
        self.rows = QVBoxLayout(self.card)
        self.rows.setContentsMargins(16, 12, 12, 12)
        self.rows.setSpacing(10)
        v.addWidget(self.card)
        self.manual = QWidget()
        m = QHBoxLayout(self.manual)
        m.setContentsMargins(0, 0, 0, 0)
        self.address = QLineEdit()
        self.address.setPlaceholderText("Indirizzo, per esempio 192.168.1.20")
        self.address.setAccessibleName("Indirizzo dell'altro dispositivo")
        m.addWidget(self.address, 1)
        for b in self._actions(self._manual, True):
            m.addWidget(b)
        self.manual.hide()
        self.show_manual = button("Non lo vedi? Scrivi il suo indirizzo", name="linkbtn")
        self.show_manual.clicked.connect(lambda: (self.show_manual.hide(), self.manual.show(), self.address.setFocus(), self._fit()))
        v.addWidget(self.show_manual, 0, Qt.AlignLeft)
        v.addWidget(self.manual)
        self.me = _plain("", "small")
        v.addWidget(self.me)
        v.addWidget(label("Se Windows chiede di consentire l'accesso alla rete, accetta. La master password non viene mai inviata.",
                          "small", True))
        close = button("Chiudi")
        close.clicked.connect(self.reject)
        v.addWidget(close, 0, Qt.AlignRight)
        return page

    def _compare_page(self):
        page, v = self._page()
        v.addWidget(label("È lo stesso codice?", "h1"))
        self.what = _plain("", "muted")
        v.addWidget(self.what)
        card = GlassFrame()
        c = QVBoxLayout(card)
        c.setContentsMargins(16, 22, 16, 22)
        self.code = QLabel()
        self.code.setAlignment(Qt.AlignCenter)
        f = self.code.font()
        f.setPointSize(34)
        f.setBold(True)
        self.code.setFont(f)
        self.code.setStyleSheet("font-size: 34pt; font-weight: 700;")
        c.addWidget(self.code)
        v.addWidget(card)
        self.choice = QWidget()
        ch = QVBoxLayout(self.choice)
        ch.setContentsMargins(0, 0, 0, 0)
        ch.setSpacing(4)
        self.merge = QRadioButton("Aggiungi solo le novità")
        self.replace = QRadioButton("Sostituisci tutto")
        ch.addWidget(self.merge)
        ch.addWidget(label("Tieni il tuo archivio e aggiungi quello che manca. Se una password è diversa, resta la più recente.", "small", True))
        ch.addSpacing(8)
        ch.addWidget(self.replace)
        ch.addWidget(label("Usi solo l'archivio ricevuto, con la sua master password.", "small", True))
        self.merge.setChecked(True)
        v.addWidget(self.choice)
        self.warn = _plain("", "muted")
        v.addWidget(self.warn)
        row = QHBoxLayout()
        row.addStretch(1)
        self.no = button("No, annulla")
        self.no.clicked.connect(lambda: (self.transfer.cancel(), self._back("")))
        self.yes = button("Sì, è uguale", "check", "primary", color="on_accent")
        self.yes.clicked.connect(self._confirm)
        row.addWidget(self.no)
        row.addWidget(self.yes)
        v.addLayout(row)
        return page

    def _status_page(self):
        page, v = self._page()
        self.st_title = _plain("", "h1")
        self.st_text = _plain("", "muted")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setAccessibleName("Avanzamento del trasferimento")
        self.st_btn = button("Annulla")
        self.st_btn.clicked.connect(self._status_button)
        v.addWidget(self.st_title)
        v.addWidget(self.st_text)
        v.addWidget(self.bar)
        v.addStretch(1)
        v.addWidget(self.st_btn, 0, Qt.AlignRight)
        return page

    def _ask_page(self):
        page, v = self._page()
        v.addWidget(label("Master password dell'altro archivio", "h1"))
        self.ask_text = _plain("", "muted")
        v.addWidget(self.ask_text)
        self.pw = PasswordEdit("Master password", "Master password dell'archivio ricevuto")
        self.pw.returnPressed.connect(self._merge_received)
        v.addWidget(self.pw)
        self.pw_error = label("", "err", True)
        v.addWidget(self.pw_error)
        v.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        no = button("Annulla")
        no.clicked.connect(self.reject)
        self.go = button("Aggiungi le novità", "check", "primary", color="on_accent")
        self.go.clicked.connect(self._merge_received)
        row.addWidget(no)
        row.addWidget(self.go)
        v.addLayout(row)
        return page

    # ---- applicazione ----
    def _apply(self, data):
        """Dal thread di rete. Con «unisci»: (aggiunte, aggiornate), o None se serve la master password dell'altro archivio."""
        if not self._merge:
            self.w.vault.replace_with(data)
            return "replaced"
        result = self.w.vault.merge_with(data)
        if result is None:
            self._received = data
        return result

    def _merge_received(self):
        master, data = self.pw.text(), self._received
        if not master or not self.go.isEnabled():
            return
        self.go.setEnabled(False)
        self.pw_error.setText("")
        run_bg(lambda: self.w.vault.merge_with(data, master), self._merged, self._merge_failed)

    def _merged(self, result):
        if self._ended and self.isVisible():
            self.accept()
        self.w.transfer_applied(self.session.peer, result)      # anche se la finestra è stata chiusa: l'archivio è cambiato

    def _merge_failed(self, exc):
        if not self.isVisible():
            return
        self.go.setEnabled(True)
        self.pw_error.setText(str(exc) if isinstance(exc, VaultError) else "Non riesco a leggere o scrivere l'archivio.")
        self.pw.selectAll()
        self.pw.setFocus()

    # ---- elenco ----
    def _actions(self, go, has_vault):
        out = []
        if self.can_send:
            b = button("Invia", "upload", tip="Manda l'archivio di questo computer all'altro dispositivo")
            b.clicked.connect(lambda: go(SEND))
            out.append(b)
        if has_vault:
            b = button("Ricevi", "download", tip="Prendi l'archivio dell'altro dispositivo: potrai aggiungere solo le novità o sostituire il tuo")
            b.clicked.connect(lambda: go(RECEIVE))
            out.append(b)
        return out

    def _show_devices(self, devices):
        while self.rows.count():
            old = self.rows.takeAt(0).widget()
            if old:
                old.hide()
                old.deleteLater()
        if not devices:
            self.rows.addWidget(label("Sto cercando altri dispositivi…", "muted", True))
        for d in devices:
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(_plain(d.name, "h2"), 1)
            acts = self._actions(lambda action, d=d: self._connect(d.addresses, d.name, action), d.has_vault)
            for b in acts:
                b.setAccessibleName(f"{b.text()}: {d.name}")
                h.addWidget(b)
            if not acts:
                h.addWidget(label("Nessun archivio", "small"))
            self.rows.addWidget(row)
        self._fit()

    def _manual(self, action):
        a = parse_address(self.address.text())
        if a is None:
            return self._back("Serve un indirizzo della rete di casa, per esempio 192.168.1.20.")
        self._connect((a,), a[0], action)

    def _connect(self, addresses, name, action):
        if self.transfer.connect(addresses, name, action):
            self._status(f"Mi collego a {name}…", "", "Annulla")

    # ---- passaggi ----
    def _fit(self):
        QTimer.singleShot(0, lambda: self.resize(self.width(), max(self.sizeHint().height(), self.minimumSizeHint().height())))

    def _back(self, error):
        self.session = None
        self.error.setText(error)
        self.error.setVisible(bool(error))
        self.pages.setCurrentWidget(self.find)
        self._fit()

    def _status(self, title, text, btn, value=None):
        self.st_title.setText(title)
        self.st_text.setText(text)
        self.st_text.setVisible(bool(text))
        self.bar.setRange(0, 0 if value is None else 100)
        self.bar.setValue(value or 0)
        self.bar.setVisible(btn == "Annulla")
        self.st_btn.setText(btn)
        self.pages.setCurrentWidget(self.status)

    def _status_button(self):
        if self._ended:
            return self.accept()
        self.transfer.cancel()
        self._back("")

    def _confirm(self):
        if self.session:
            self._merge = self.can_send and not self.session.sending and self.merge.isChecked()
            self.session.confirm()
            self._status(f"Ora conferma su {self.session.peer}", f"Il codice è {self._spaced()}.", "Annulla")

    def _spaced(self):
        return f"{self.session.code[:3]} {self.session.code[3:]}"

    def _event(self, e):
        kind, args = e[0], e[1:]
        if kind == "done":
            s, result = args
            self._ended = True
            if s.sending:
                self._status("Fatto", f"{s.peer} ha ricevuto l'archivio.", "Chiudi")
            elif result is None:
                if self.isVisible():
                    self.ask_text.setText(f"L'archivio di {s.peer} ha una master password diversa. Scrivila per leggere le novità: "
                                          "si usa solo adesso e la tua non cambia.")
                    self.pages.setCurrentWidget(self.ask)
                    self.pw.setFocus()
                    self._fit()
            else:
                self.accept()
                self.w.transfer_applied(s.peer, result)
            return
        if self.result() or self._ended:
            return
        if kind == "code":
            self.session = s = args[0]
            self.code.setText(self._spaced())
            self.code.setAccessibleName("Codice " + " ".join(s.code))
            self.what.setText(f"Confrontalo con quello che appare su {s.peer}. Se è diverso, annulla.")
            self.choice.setVisible(self.can_send and not s.sending)
            if s.sending:
                self.warn.setText(f"{s.peer} riceverà una copia di questo archivio. Se ne ha già uno, si sceglie lì se aggiungere "
                                  "solo le novità o sostituirlo.")
            elif self.can_send:
                self.warn.setText("In tutti e due i casi l'archivio di adesso resta da parte: potrai ripristinarlo dalla schermata di blocco.")
            else:
                self.warn.setText(f"Questo computer riceverà l'archivio di {s.peer}.")
            self.pages.setCurrentWidget(self.compare)
            self.no.setFocus()                        # un Invio distratto non deve confermare
            self._fit()
            self.raise_()
            self.activateWindow()
        elif kind == "working":
            s = args[0]
            self._status(f"Invio a {s.peer}…" if s.sending else f"Ricevo da {s.peer}…", "", "Annulla", 0)
        elif kind == "progress":
            self.bar.setValue(args[0] * 100 // max(args[1], 1))
        elif kind == "failed":
            self._back(args[0])

    def done(self, result):
        self._received = b""
        self.pw.clear()
        self.discovery.close()
        self.transfer.close()
        super().done(result)
