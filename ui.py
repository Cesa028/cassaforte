"""Cassaforte - schermate principali: blocco/creazione, elenco, dettaglio e finestra."""
from __future__ import annotations

import csv
import os
import shutil
import time

from PySide6.QtCore import QByteArray, QEvent, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QFontMetrics, QGuiApplication, QKeySequence, QPainter,
                           QPixmap, QShortcut)
from PySide6.QtWidgets import (QApplication, QCheckBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPushButton, QScrollArea,
                               QStackedLayout, QStackedWidget, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

import icons
import theme
from common import APP_NAME, APPDATA, Settings, log, safe_url
from dialogs import AboutDialog, ChangeMasterDialog, EntryDialog, GeneratorDialog, SettingsDialog, confirm, message
from theme import P, qcolor
from vault import CorruptVault, Vault, VaultError, WrongPassword, new_entry
from widgets import (PasswordEdit, StrengthBar, Toast, button, clear_secret_clipboard, copy_secret, icon_button,
                     label, run_bg)

AVATARS = ("#0071e3", "#5e5ce6", "#af52de", "#d6336c", "#c93400", "#248a3d", "#0a8aa8", "#6e6e73")
MIN_MASTER = 10
WARN = QMessageBox.Warning


def avatar_color(title: str) -> QColor:
    return QColor(AVATARS[sum(ord(c) for c in title) % len(AVATARS)])


def avatar_pixmap(title: str, size: int, dpr=2.0) -> QPixmap:
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.fill(Qt.transparent)
    pm.setDevicePixelRatio(dpr)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(avatar_color(title))
    p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.3, size * 0.3)
    f = QFont("Segoe UI Variable Display")
    f.setPixelSize(int(size * 0.46))
    f.setWeight(QFont.DemiBold)
    p.setFont(f)
    p.setPen(QColor("#ffffff"))
    p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, (title.strip()[:1] or "?").upper())
    p.end()
    return pm


def fmt_time(ts):
    return time.strftime("%d/%m/%Y %H:%M", time.localtime(ts))


# --------------------------------------------------------------------------- #
# Schermata di creazione / sblocco
# --------------------------------------------------------------------------- #
class LockPage(QWidget):
    submitted = Signal(str)
    restore_requested = Signal()

    def __init__(self):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.card = QFrame()
        self.card.setObjectName("card")
        self.card.setFixedWidth(420)
        row.addWidget(self.card)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(2)

        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(32, 32, 32, 28)
        lay.setSpacing(12)
        self.logo = QLabel()
        self.logo.setPixmap(icons.app_icon_pixmap(240).scaled(72, 72, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self.logo.setAlignment(Qt.AlignCenter)
        self.title = label("", "h1")
        self.title.setAlignment(Qt.AlignCenter)
        self.sub = label("", "muted", True)
        self.sub.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.logo)
        lay.addWidget(self.title)
        lay.addWidget(self.sub)
        lay.addSpacing(6)
        self.pw = PasswordEdit("Master password", "Master password")
        self.rep = PasswordEdit("Ripeti la master password", "Ripeti la master password")
        self.bar = StrengthBar()
        self.ack = QCheckBox("Ho capito: non si può recuperare")
        self.hint = label("", "small", True)
        self.error = label("", "err", True)
        self.error.setAlignment(Qt.AlignCenter)
        self.go = button("", "lock", "primary", color="on_accent")
        self.restore = button("Ripristina dall'ultima copia", "undo", name="linkbtn")
        for w in (self.pw, self.rep, self.bar, self.ack, self.hint, self.error, self.go, self.restore):
            lay.addWidget(w)
        self.restore.hide()
        self.pw.textChanged.connect(self._validate)
        self.rep.textChanged.connect(self._validate)
        self.pw.textChanged.connect(self.bar.set_password)
        self.ack.toggled.connect(self._validate)
        self.pw.returnPressed.connect(self._enter)
        self.rep.returnPressed.connect(self._enter)
        self.go.clicked.connect(self._submit)
        self.restore.clicked.connect(self.restore_requested)
        self.mode = "unlock"
        self.set_mode("unlock")

    def set_mode(self, mode):
        self.mode = mode
        create = mode == "create"
        self.title.setText("Crea la tua cassaforte" if create else "Archivio bloccato")
        self.sub.setText("Scegli una master password: è l'unica che dovrai ricordare. Se la dimentichi, i dati "
                         "non si possono recuperare." if create else "Inserisci la master password per aprire le tue password.")
        for w in (self.rep, self.bar, self.ack):
            w.setVisible(create)
        self.go.setIcon(icons.icon("lock" if create else "key", "on_accent"))
        self.reset()

    def reset(self):
        for w in (self.pw, self.rep):
            w.clear()
            w.hide_text()
        self.ack.setChecked(False)
        self.error.setText("")
        self.restore.hide()
        self.set_busy(False)
        self.pw.setFocus()

    def _validate(self):
        self.error.setText("")
        if self.mode == "unlock":
            self.go.setEnabled(bool(self.pw.text()))
            self.hint.setText("")
            return
        n, ok = len(self.pw.text()), True
        if n < MIN_MASTER:
            msg, ok = f"Usa almeno {MIN_MASTER} caratteri (ne mancano {MIN_MASTER - n}). Meglio una frase lunga.", False
        elif self.pw.text() != self.rep.text():
            msg, ok = "Le due password devono coincidere.", False
        elif not self.ack.isChecked():
            msg, ok = "Spunta la casella per confermare di aver capito l'avviso.", False
        else:
            msg = "Tutto pronto."
        self.hint.setText(msg)
        self.hint.setObjectName("small" if not ok else "ok")
        self.hint.style().unpolish(self.hint)
        self.hint.style().polish(self.hint)
        self.go.setEnabled(ok)

    def _enter(self):
        if self.go.isEnabled():
            self._submit()

    def _submit(self):
        self.submitted.emit(self.pw.text())

    def set_busy(self, busy):
        for w in (self.pw, self.rep, self.ack):
            w.setEnabled(not busy)
        if busy:
            self.go.setEnabled(False)
            self.go.setText("Un attimo…")
        else:
            self.go.setText("Crea cassaforte" if self.mode == "create" else "Sblocca")
            self._validate()

    def show_error(self, text, can_restore=False):
        self.error.setText(text)
        self.restore.setVisible(can_restore)
        self.pw.selectAll()
        self.pw.setFocus()


# --------------------------------------------------------------------------- #
# Barra laterale
# --------------------------------------------------------------------------- #
class NavButton(QPushButton):
    def __init__(self, icon_name, text, count=None, checkable=True, tip=""):
        super().__init__()
        self.setObjectName("nav")
        self.setCheckable(checkable)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(38)
        self.setAccessibleName(text if count is None else f"{text}, {count}")
        if tip:
            self.setToolTip(tip)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 0, 12, 0)
        lay.setSpacing(10)
        self._icon_name = icon_name
        self.ic = QLabel()
        self.tx = QLabel(text)
        self.tx.setTextFormat(Qt.PlainText)
        self.ct = QLabel("" if count is None else str(count))
        self.ct.setObjectName("small")
        for w in (self.ic, self.tx, self.ct):
            w.setAttribute(Qt.WA_TransparentForMouseEvents)
        lay.addWidget(self.ic)
        lay.addWidget(self.tx, 1)
        lay.addWidget(self.ct)
        self.toggled.connect(lambda _: self._paint_icon())
        self._paint_icon()

    def _paint_icon(self):
        on = self.isChecked()
        self.ic.setPixmap(icons.pixmap(self._icon_name, "#ffffff" if on else "accent_text", 18))
        self.tx.setStyleSheet(f"color: {P.on_accent}; font-weight: 600;" if on else "")
        self.ct.setStyleSheet(f"color: {P.on_accent};" if on else "")


# --------------------------------------------------------------------------- #
# Elenco
# --------------------------------------------------------------------------- #
class EntryDelegate(QStyledItemDelegate):
    H = 62

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), self.H)

    def paint(self, p, option, index):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(option.rect).adjusted(8, 3, -8, -3)
        selected = bool(option.state & QStyle.State_Selected)
        if selected:
            p.setBrush(qcolor(P.accent))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(r, theme.R_LG, theme.R_LG)
        elif option.state & QStyle.State_MouseOver:
            p.setBrush(qcolor(P.surf2))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(r, theme.R_LG, theme.R_LG)
        title = index.data(Qt.DisplayRole) or ""
        user = index.data(Qt.UserRole + 1) or ""
        fav = index.data(Qt.UserRole + 2)
        p.drawPixmap(int(r.left() + 10), int(r.top() + (r.height() - 38) / 2), avatar_pixmap(title, 38))
        x = r.left() + 58
        right = r.right() - (34 if fav else 12)
        f = QFont(option.font)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(qcolor(P.on_accent if selected else P.text))
        p.drawText(QRectF(x, r.top() + 9, right - x, 20), Qt.AlignVCenter | Qt.AlignLeft,
                   QFontMetrics(f).elidedText(title, Qt.ElideRight, int(right - x)))
        f2 = QFont(option.font)
        f2.setPointSizeF(theme.FS_SMALL + 0.5)
        p.setFont(f2)
        p.setPen(QColor(255, 255, 255, 215) if selected else qcolor(P.muted))
        p.drawText(QRectF(x, r.top() + 29, right - x, 20), Qt.AlignVCenter | Qt.AlignLeft,
                   QFontMetrics(f2).elidedText(user, Qt.ElideRight, int(right - x)))
        if fav:
            p.drawPixmap(int(r.right() - 28), int(r.top() + (r.height() - 15) / 2), icons.pixmap("star-fill", "#ffffff" if selected else "warn", 15))
        p.restore()


# --------------------------------------------------------------------------- #
# Dettaglio
# --------------------------------------------------------------------------- #
class DetailPanel(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.entry = None
        self.revealed = False
        self.pw_label = None
        self.stack = QStackedLayout(self)
        self.stack.addWidget(self._empty_vault())
        self.stack.addWidget(self._none_selected())
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.stack.addWidget(self.scroll)

    @staticmethod
    def _centered(*widgets):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addStretch(1)
        for x in widgets:
            lay.addWidget(x, 0, Qt.AlignCenter)
        lay.addStretch(1)
        lay.setSpacing(10)
        return w

    def _empty_vault(self):
        ic = QLabel()
        t = label("Il tuo archivio è vuoto", "h1")
        d = label("Aggiungi la prima password: resterà cifrata e salvata solo su questo computer.", "muted", True)
        d.setAlignment(Qt.AlignCenter)
        d.setMaximumWidth(340)
        add = button("Aggiungi la prima password", "plus", "primary", color="on_accent")
        add.clicked.connect(self.win.add_entry)
        imp = button("Importa da un file CSV", "upload", name="linkbtn")
        imp.clicked.connect(self.win.import_csv)
        self._ev_icon = ic
        w = self._centered(ic, t, d, add, imp)
        self.repaint_icons_for = None
        return w

    def _none_selected(self):
        ic = QLabel()
        t = label("Seleziona una voce per vedere i dettagli", "muted")
        self._ns_icon = ic
        return self._centered(ic, t)

    def repaint_icons(self):
        self._ev_icon.setPixmap(icons.pixmap("shield", "accent_text", 56, 1.6))
        self._ns_icon.setPixmap(icons.pixmap("key", "dim", 44, 1.6))

    def show_state(self, total, entry):
        self.repaint_icons()
        self.entry = entry
        self.revealed = False
        if total == 0:
            self.stack.setCurrentIndex(0)
        elif entry is None:
            self.stack.setCurrentIndex(1)
        else:
            self._build(entry)
            self.stack.setCurrentIndex(2)

    def _field(self, title, value_widget, *buttons):
        f = QFrame()
        f.setObjectName("card")
        h = QHBoxLayout(f)
        h.setContentsMargins(16, 12, 10, 12)
        v = QVBoxLayout()
        v.setSpacing(4)
        v.addWidget(label(title, "small"))
        v.addWidget(value_widget)
        h.addLayout(v, 1)
        for b in buttons:
            h.addWidget(b, 0, Qt.AlignVCenter)
        return f, v

    @staticmethod
    def _value(text, mono=False):
        l = label(text, "mono" if mono else None, True)
        l.setTextFormat(Qt.PlainText)
        l.setTextInteractionFlags(Qt.TextSelectableByMouse)
        return l

    def _build(self, e):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(32, 28, 32, 28)
        lay.setSpacing(12)
        head = QHBoxLayout()
        head.setSpacing(14)
        av = QLabel()
        av.setPixmap(avatar_pixmap(e["title"], 56))
        head.addWidget(av)
        tv = QVBoxLayout()
        tv.setSpacing(2)
        t = label(e["title"], "h1")
        t.setTextFormat(Qt.PlainText)
        t.setWordWrap(True)
        tv.addWidget(t)
        cat_lbl = label(e.get("category") or "Senza categoria", "small")
        cat_lbl.setTextFormat(Qt.PlainText)
        tv.addWidget(cat_lbl)
        head.addLayout(tv, 1)
        fav = bool(e.get("fav"))
        star = icon_button("star-fill" if fav else "star", "Rimuovi dai preferiti" if fav else "Aggiungi ai preferiti",
                           "warn" if fav else "text2")
        star.clicked.connect(lambda: self.win.toggle_fav(e))
        edit = button("Modifica", "pencil", tip="Modifica (Ctrl+E)")
        edit.clicked.connect(lambda: self.win.edit_entry(e))
        delete = button("Elimina", "trash", "dangerghost", "Elimina (Canc)", color="danger_text")
        delete.clicked.connect(lambda: self.win.delete_entry(e))
        head.addWidget(star, 0, Qt.AlignTop)
        lay.addLayout(head)
        acts = QHBoxLayout()
        acts.setSpacing(8)
        acts.addWidget(edit)
        acts.addWidget(delete)
        acts.addStretch(1)
        lay.addLayout(acts)
        lay.addSpacing(4)

        if e.get("username"):
            cp = icon_button("copy", "Copia il nome utente (Ctrl+B)")
            cp.clicked.connect(lambda: self.win.copy(e["username"], "Nome utente", secret=False))
            lay.addWidget(self._field("NOME UTENTE", self._value(e["username"]), cp)[0])

        self.pw_label = self._value("", True)
        eye = icon_button("eye", "Mostra la password")
        cpw = icon_button("copy", "Copia la password (Ctrl+Maiusc+C)")
        eye.clicked.connect(lambda: self._toggle_reveal(eye))
        cpw.clicked.connect(lambda: self.win.copy(e["password"], "Password"))
        self._set_pw_text()
        pwf, pv = self._field("PASSWORD", self.pw_label, eye, cpw)
        if e.get("password"):
            bar = StrengthBar()
            bar.set_password(e["password"])
            pv.addWidget(bar)
        lay.addWidget(pwf)

        if e.get("url"):
            op = icon_button("external", "Apri il sito nel browser")
            op.clicked.connect(lambda: self.win.open_url(e["url"]))
            cu = icon_button("copy", "Copia l'indirizzo")
            cu.clicked.connect(lambda: self.win.copy(e["url"], "Indirizzo", secret=False))
            lay.addWidget(self._field("SITO WEB", self._value(e["url"]), op, cu)[0])
        if e.get("notes"):
            lay.addWidget(self._field("NOTE", self._value(e["notes"]))[0])
        lay.addWidget(label(f"Creata il {fmt_time(e['created'])}  ·  Modificata il {fmt_time(e['modified'])}", "small"))
        lay.addStretch(1)
        self.scroll.setWidget(w)

    def _set_pw_text(self):
        pw = (self.entry or {}).get("password", "")
        self.pw_label.setText(pw if self.revealed else ("•" * 12 if pw else "Nessuna password"))

    def _toggle_reveal(self, btn):
        self.revealed = not self.revealed
        btn.setIcon(icons.icon("eye-off" if self.revealed else "eye", "text2"))
        btn.setToolTip("Nascondi la password" if self.revealed else "Mostra la password")
        self._set_pw_text()


# --------------------------------------------------------------------------- #
# Pagina principale
# --------------------------------------------------------------------------- #
class MainPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.filter = ("all", None)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.side = QWidget()
        self.side.setObjectName("sidebar")
        self.side.setAttribute(Qt.WA_StyledBackground, True)
        self.side.setFixedWidth(224)
        self.side_lay = QVBoxLayout(self.side)
        self.side_lay.setContentsMargins(12, 16, 12, 12)
        self.side_lay.setSpacing(2)
        lay.addWidget(self.side)

        col = QWidget()
        col.setObjectName("listcol")
        col.setAttribute(Qt.WA_StyledBackground, True)
        col.setMinimumWidth(300)
        col.setMaximumWidth(380)
        cl = QVBoxLayout(col)
        cl.setContentsMargins(12, 16, 12, 8)
        cl.setSpacing(10)
        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Cerca  (Ctrl+F)")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Cerca nelle voci")
        self.search.addAction(icons.icon("search", "muted"), QLineEdit.LeadingPosition)
        self.new_btn = button("Nuova", "plus", "primary", "Nuova voce (Ctrl+N)", color="on_accent")
        top.addWidget(self.search, 1)
        top.addWidget(self.new_btn)
        cl.addLayout(top)
        self.count = label("", "small")
        cl.addWidget(self.count)
        self.list = QListWidget()
        self.list.setObjectName("entries")
        self.list.setItemDelegate(EntryDelegate(self.list))
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.list.setAccessibleName("Elenco delle voci")
        cl.addWidget(self.list, 1)
        self.no_results = label("", "muted", True)
        self.no_results.setAlignment(Qt.AlignCenter)
        cl.addWidget(self.no_results)
        lay.addWidget(col)

        self.detail = DetailPanel(win)
        lay.addWidget(self.detail, 1)

        self.search.textChanged.connect(self.refresh_list)
        self.list.currentItemChanged.connect(self._selected)
        self.new_btn.clicked.connect(win.add_entry)

    @staticmethod
    def _clear_layout(lay):
        """Svuota un layout staccando subito i widget (niente residui visibili prima del deleteLater)."""
        while lay.count():
            it = lay.takeAt(0)
            if (w := it.widget()):
                w.hide()
                w.setParent(None)
                w.deleteLater()
            elif it.layout():
                MainPage._clear_layout(it.layout())

    def build_side(self):
        self._clear_layout(self.side_lay)
        ents = self.win.vault.entries
        head = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(icons.app_icon_pixmap(96).scaled(28, 28, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        head.addSpacing(6)
        head.addWidget(logo)
        head.addWidget(label(APP_NAME, "h2"), 1)
        self.side_lay.addLayout(head)
        self.side_lay.addSpacing(14)

        def add(icon_name, text, key, count):
            b = NavButton(icon_name, text, count)
            b.setChecked(self.filter == key)
            b.clicked.connect(lambda _=False, k=key: self.set_filter(k))
            self.side_lay.addWidget(b)

        add("grid", "Tutte le voci", ("all", None), len(ents))
        add("star", "Preferiti", ("fav", None), sum(1 for e in ents if e.get("fav")))
        cats = self.win.vault.categories()
        if cats:
            self.side_lay.addSpacing(12)
            self.side_lay.addWidget(label("  CATEGORIE", "small"))
            for c in cats:
                add("tag", c, ("cat", c), sum(1 for e in ents if e.get("category") == c))
        self.side_lay.addStretch(1)
        for icon_name, text, fn, tip in (("dice", "Generatore", self.win.open_generator, "Generatore (Ctrl+G)"),
                                         ("settings", "Impostazioni", self.win.open_settings, "Impostazioni (Ctrl+,)"),
                                         ("info", "Informazioni", self.win.open_about, "Informazioni su Cassaforte")):
            b = NavButton(icon_name, text, None, False, tip)
            b.clicked.connect(fn)
            self.side_lay.addWidget(b)
        self.side_lay.addSpacing(6)
        lock = button("Blocca", "lock", tip="Blocca l'archivio (Ctrl+L)")
        lock.clicked.connect(self.win.lock)
        self.side_lay.addWidget(lock)

    def set_filter(self, key):
        self.filter = key
        self.build_side()
        self.refresh_list()

    def visible_entries(self):
        q = self.search.text().strip().lower()
        kind, val = self.filter
        out = []
        for e in self.win.vault.entries:
            if kind == "fav" and not e.get("fav"):
                continue
            if kind == "cat" and e.get("category") != val:
                continue
            if q and not any(q in str(e.get(k, "")).lower() for k in ("title", "username", "url", "notes", "category")):
                continue
            out.append(e)
        return sorted(out, key=lambda e: e["title"].lower())

    def refresh_list(self, select_id=None):
        keep = select_id if isinstance(select_id, str) else (self.current_entry() or {}).get("id")
        self.list.blockSignals(True)
        self.list.clear()
        items = self.visible_entries()
        target = None
        for e in items:
            it = QListWidgetItem(e["title"])
            it.setData(Qt.UserRole, e["id"])
            it.setData(Qt.UserRole + 1, e.get("username", ""))
            it.setData(Qt.UserRole + 2, bool(e.get("fav")))
            it.setToolTip(e["title"])
            self.list.addItem(it)
            if e["id"] == keep:
                target = it
        self.list.setCurrentItem(target)
        self.list.blockSignals(False)
        total = len(self.win.vault.entries)
        self.count.setText(f"{len(items)} {'voce' if len(items) == 1 else 'voci'}" if total else "")
        self.search.setEnabled(total > 0)
        self._selected()
        if total and not items:
            q = self.search.text().strip()
            self.no_results.setText(f"Nessun risultato per «{q}».\nProva con un'altra parola." if q
                                    else "Non ci sono voci in questa sezione.")
            self.no_results.show()
        else:
            self.no_results.hide()

    def current_entry(self):
        it = self.list.currentItem()
        if not it:
            return None
        return next((e for e in self.win.vault.entries if e["id"] == it.data(Qt.UserRole)), None)

    def _selected(self, *_):
        it = self.list.currentItem()
        if it and not it.isSelected():
            it.setSelected(True)
        self.detail.show_state(len(self.win.vault.entries), self.current_entry())

    def load(self):
        self.filter = ("all", None)
        self.search.clear()
        self.build_side()
        self.refresh_list()

    def clear(self):
        self.search.clear()
        self.list.clear()
        old = self.detail.scroll.takeWidget()      # elimina davvero i widget che mostrano la password
        if old:
            old.deleteLater()
        self.detail.entry = None
        self.detail.pw_label = None


# --------------------------------------------------------------------------- #
# Finestra
# --------------------------------------------------------------------------- #
class Window(QMainWindow):
    def __init__(self, app: QApplication, settings: Settings, vault: Vault):
        super().__init__()
        self.app, self.settings, self.vault = app, settings, vault
        self._busy = False
        self._last_activity = time.monotonic()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(icons.app_icon())
        self.setMinimumSize(900, 560)
        self.resize(1100, 700)
        if settings["geometry"]:
            self.restoreGeometry(QByteArray.fromBase64(settings["geometry"].encode()))

        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)
        self.lockpage = LockPage()
        self.main = MainPage(self)
        self.stack.addWidget(self.lockpage)
        self.stack.addWidget(self.main)
        self.toast = Toast(self.stack)
        self.lockpage.submitted.connect(self._submit)
        self.lockpage.restore_requested.connect(self._restore_backup)

        for seq, fn in (("Ctrl+N", self.add_entry), ("Ctrl+F", self._focus_search), ("Ctrl+L", self.lock),
                        ("Ctrl+E", self._edit_current), ("Ctrl+B", self._copy_user), ("Ctrl+Shift+C", self._copy_pw),
                        ("Ctrl+G", self.open_generator), ("Ctrl+,", self.open_settings), ("Esc", self._escape),
                        ("Del", self._delete_current)):
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.WindowShortcut)
            sc.activated.connect(fn)

        self.idle = QTimer(self)
        self.idle.timeout.connect(self._check_idle)
        self.idle.start(5000)
        app.installEventFilter(self)
        QGuiApplication.styleHints().colorSchemeChanged.connect(
            lambda *_: self.restyle() if self.settings["theme"] == "system" else None)
        self.restyle()
        self._show_lock()

    # ---- tema ----
    def restyle(self):
        theme.apply(self.settings["theme"])
        assets = os.path.join(APPDATA, "assets")
        icons.write_assets(assets)
        self.app.setPalette(theme.app_palette())
        self.app.setStyleSheet(theme.stylesheet(assets.replace("\\", "/")))
        theme.titlebar(self)
        if self.vault.unlocked:
            self.main.build_side()
            self.main._selected()
        self.lockpage.go.setIcon(icons.icon("lock" if self.lockpage.mode == "create" else "key", "on_accent"))
        for w in self.app.allWidgets():
            w.update()

    def showEvent(self, e):
        super().showEvent(e)
        theme.titlebar(self)

    def settings_changed(self):
        self._last_activity = time.monotonic()

    # ---- blocco / sblocco ----
    def _show_lock(self):
        self.lockpage.set_mode("unlock" if self.vault.exists else "create")
        self.stack.setCurrentWidget(self.lockpage)

    def _submit(self, master):
        if self._busy:
            return
        self._busy = True
        self.lockpage.set_busy(True)
        create = self.lockpage.mode == "create"
        run_bg(lambda: (self.vault.create(master) if create else self.vault.unlock(master)),
               self._unlocked, self._unlock_failed)

    def _unlocked(self, _):
        self._busy = False
        self._last_activity = time.monotonic()
        self.lockpage.reset()
        self.main.load()
        self.stack.setCurrentWidget(self.main)
        self.toast.raise_()
        self.main.list.setFocus()

    def _unlock_failed(self, exc):
        self._busy = False
        self.lockpage.set_busy(False)
        if isinstance(exc, WrongPassword):
            self.lockpage.show_error("Master password errata. Riprova.")
            self.lockpage.go.setEnabled(False)
            QTimer.singleShot(1200, self.lockpage._validate)   # piccolo ritardo contro i tentativi a raffica
            QTimer.singleShot(1200, lambda: self.lockpage.error.setText("Master password errata. Riprova."))
        elif isinstance(exc, CorruptVault):
            log.error("archivio danneggiato: %s", exc)
            self.lockpage.show_error(f"{exc} Puoi provare a ripristinare l'ultima copia di sicurezza.",
                                     os.path.isfile(self.vault.backup_path))
        else:
            log.error("errore sblocco: %r", exc)
            self.lockpage.show_error("Non sono riuscito ad aprire l'archivio. I dettagli sono nel file di log.")

    def _restore_backup(self):
        if confirm(self, "Ripristina copia di sicurezza", "Sostituire l'archivio con l'ultima copia di sicurezza?",
                   "Ripristina", True, "Le modifiche fatte dopo quella copia andranno perse."):
            try:
                self.vault.restore_backup()
                self.lockpage.reset()
                self.toast.show_message("Copia ripristinata. Inserisci la master password.", "info")
            except OSError as exc:
                log.error("ripristino: %r", exc)
                self.lockpage.show_error(f"Ripristino non riuscito: {exc.strerror or exc}")

    def lock(self):
        if not self.vault.unlocked:
            return
        for d in self.app.topLevelWidgets():
            if d is not self and d.isVisible() and hasattr(d, "reject"):
                d.reject()
        clear_secret_clipboard(self.settings["clip_clear_s"])
        self.vault.lock()
        self.main.clear()
        self._show_lock()
        self.toast.hide()

    def _check_idle(self):
        mins = self.settings["autolock_min"]
        if self.vault.unlocked and mins and time.monotonic() - self._last_activity > mins * 60:
            self.lock()
            self.toast.show_message("Archivio bloccato per inattività.", "info")

    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.MouseMove, QEvent.MouseButtonPress, QEvent.KeyPress, QEvent.Wheel):
            self._last_activity = time.monotonic()
        return False

    def changeEvent(self, e):
        if e.type() == QEvent.WindowStateChange and self.isMinimized() and self.settings["lock_on_minimize"]:
            self.lock()
        super().changeEvent(e)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.toast.reposition()

    def closeEvent(self, e):
        self.settings["geometry"] = bytes(self.saveGeometry().toBase64()).decode()
        self.settings.save()
        clear_secret_clipboard(self.settings["clip_clear_s"])
        self.vault.lock()
        super().closeEvent(e)

    # ---- scorciatoie ----
    def _focus_search(self):
        if self.vault.unlocked:
            self.main.search.setFocus()
            self.main.search.selectAll()

    def _escape(self):
        if self.vault.unlocked and self.main.search.text():
            self.main.search.clear()

    def _current(self):
        return self.main.current_entry() if self.vault.unlocked else None

    def _edit_current(self):
        if e := self._current():
            self.edit_entry(e)

    def _delete_current(self):
        if (e := self._current()) and not self.main.search.hasFocus():
            self.delete_entry(e)

    def _copy_user(self):
        if (e := self._current()) and e.get("username"):
            self.copy(e["username"], "Nome utente", secret=False)

    def _copy_pw(self):
        if (e := self._current()) and e.get("password"):
            self.copy(e["password"], "Password")

    # ---- azioni sulle voci ----
    def _save_failed(self, exc):
        log.error("salvataggio archivio: %r", exc)
        message(self, "Salvataggio non riuscito", "Non sono riuscito a salvare l'archivio.",
                f"Controlla lo spazio sul disco e i permessi della cartella dei dati. Dettaglio: {exc}", WARN)

    def add_entry(self):
        if not self.vault.unlocked:
            return
        dlg = EntryDialog(self, self.settings, self.vault.categories())
        if dlg.exec():
            e = new_entry(**dlg.result_data())
            try:
                self.vault.add(e)
            except (OSError, VaultError) as exc:
                if e in self.vault.entries:
                    self.vault.entries.remove(e)
                return self._save_failed(exc)
            self.main.build_side()
            self.main.refresh_list(e["id"])
            self.toast.show_message("Voce salvata.")

    def edit_entry(self, e):
        dlg = EntryDialog(self, self.settings, self.vault.categories(), e)
        if dlg.exec():
            old = dict(e)
            e.update(dlg.result_data())
            try:
                self.vault.update(e)
            except (OSError, VaultError) as exc:
                e.clear()
                e.update(old)
                return self._save_failed(exc)
            self.main.build_side()
            self.main.refresh_list(e["id"])
            self.toast.show_message("Modifiche salvate.")

    def toggle_fav(self, e):
        e["fav"] = not e.get("fav")
        try:
            self.vault.update(e)
        except (OSError, VaultError) as exc:
            e["fav"] = not e["fav"]
            return self._save_failed(exc)
        self.main.build_side()
        self.main.refresh_list(e["id"])

    def delete_entry(self, e):
        try:
            idx = self.vault.remove(e)
        except (OSError, VaultError) as exc:
            return self._save_failed(exc)
        self.main.build_side()
        self.main.refresh_list()

        def undo():
            try:
                self.vault.insert(min(idx, len(self.vault.entries)), e)
            except (OSError, VaultError) as exc:
                return self._save_failed(exc)
            self.main.build_side()
            self.main.refresh_list(e["id"])
        self.toast.show_message(f"«{e['title']}» eliminata.", "info", "Annulla", undo, 8000)

    def copy(self, text, what, secret=True):
        s = self.settings["clip_clear_s"] if secret else 0
        copy_secret(text, s)
        extra = f" Sparirà dagli appunti tra {s} s." if s else ""
        self.toast.show_message(f"{what} copiato.{extra}" if what != "Password" else f"Password copiata.{extra}")

    def open_url(self, url):
        safe = safe_url(url)
        if not safe:
            return self.toast.show_message("Indirizzo non valido: si aprono solo siti http o https.", "err")
        QDesktopServices.openUrl(QUrl(safe))

    # ---- dialoghi ----
    def open_generator(self):
        GeneratorDialog(self, self.settings, self.settings["clip_clear_s"]).exec()

    def open_settings(self):
        if self.vault.unlocked:
            SettingsDialog(self, self).exec()

    def open_about(self):
        AboutDialog(self).exec()

    def change_master(self):
        if ChangeMasterDialog(self, self.vault).exec():
            self.toast.show_message("Master password cambiata.")

    # ---- dati ----
    def export_csv(self):
        if not confirm(self, "Esporta in CSV", "Il file CSV non è cifrato: chiunque lo trovi potrà leggere le tue password.",
                       "Esporta comunque", True, "Conservalo in un posto sicuro e cancellalo appena non ti serve."):
            return
        path, _ = QFileDialog.getSaveFileName(self, "Esporta in CSV", "cassaforte-export.csv", "File CSV (*.csv)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(["name", "url", "username", "password", "notes", "category"])
                for e in self.vault.entries:
                    w.writerow([e["title"], e.get("url", ""), e.get("username", ""), e.get("password", ""),
                                e.get("notes", ""), e.get("category", "")])
        except OSError as exc:
            return message(self, "Esportazione non riuscita", "Non sono riuscito a scrivere il file.",
                           exc.strerror or str(exc), WARN)
        self.toast.show_message(f"Esportate {len(self.vault.entries)} voci.")

    def import_csv(self, path=None):
        if not self.vault.unlocked:
            return
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Importa da CSV", "", "File CSV (*.csv);;Tutti i file (*)")
        if not path:
            return
        names = dict(title=("name", "title", "nome", "titolo"), url=("url", "login_uri", "website", "sito"),
                     username=("username", "login_username", "user", "utente", "email"),
                     password=("password", "login_password"), notes=("notes", "note", "extra"),
                     category=("category", "folder", "grouping", "categoria"))
        try:
            with open(path, encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
            if not rows:
                raise ValueError("Il file è vuoto.")
            head = {k.strip().lower(): k for k in rows[0].keys() if k}
            col = {fld: next((head[n] for n in opts if n in head), None) for fld, opts in names.items()}
            if not col["password"] and not col["title"]:
                raise ValueError("Non riconosco le colonne. Servono almeno «name» e «password».")
        except (OSError, ValueError, csv.Error, UnicodeDecodeError) as exc:
            return message(self, "Importazione non riuscita", "Non riesco a leggere questo file CSV.", str(exc), WARN)
        known = {(e["title"], e.get("username", ""), e.get("password", ""), e.get("url", "")) for e in self.vault.entries}
        added = skipped = 0
        for r in rows:
            vals = {fld: ((r.get(c) or "").strip() if c else "") for fld, c in col.items()}
            vals["title"] = vals["title"] or vals["url"] or vals["username"]
            key = (vals["title"], vals["username"], vals["password"], vals["url"])
            if not vals["title"] or key in known:
                skipped += 1
                continue
            known.add(key)
            self.vault.entries.append(new_entry(**vals))
            added += 1
        try:
            self.vault.save()
        except (OSError, VaultError) as exc:
            return self._save_failed(exc)
        self.main.build_side()
        self.main.refresh_list()
        extra = f" ({skipped} già presenti o vuote)" if skipped else ""
        self.toast.show_message(f"Importate {added} voci{extra}.")

    def backup(self):
        path, _ = QFileDialog.getSaveFileName(self, "Copia di backup", f"cassaforte-backup-{time.strftime('%Y%m%d')}.vault",
                                              "Archivio Cassaforte (*.vault)")
        if not path:
            return
        try:
            shutil.copy2(self.vault.path, path)
        except OSError as exc:
            return message(self, "Backup non riuscito", "Non sono riuscito a copiare l'archivio.",
                           exc.strerror or str(exc), WARN)
        self.toast.show_message("Backup creato. È cifrato come l'archivio originale.")
