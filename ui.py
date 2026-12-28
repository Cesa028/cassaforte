"""Cassaforte - schermate principali: blocco/creazione, elenco, dettaglio e finestra."""
from __future__ import annotations

import base64
import csv
import os
import shutil
import time

import shiboken6
from PySide6.QtCore import QByteArray, QEvent, QRectF, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import (QLinearGradient, QPen, QColor, QDesktopServices, QFont, QFontMetrics, QGuiApplication, QKeySequence, QPainter,
                           QImage, QPixmap, QShortcut)
from PySide6.QtWidgets import (QMenu, QApplication, QCheckBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPushButton, QScrollArea,
                               QStackedLayout, QStackedWidget, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

import common
import favicons
import icons
import passkey
import theme
import updater
from common import APP_NAME, APPDATA, Settings, log, safe_url
from dialogs import (AboutDialog, AskPasswordDialog, CardDialog, ChangeMasterDialog, EntryDialog, GeneratorDialog, RecoveryKeyDialog,
                     ResetDialog, SettingsDialog, confirm, message)
from theme import P, qcolor
from vault import (CARD_TYPES, CorruptVault, Vault, VaultError, WrongPassword, card_last4, is_card, new_account,
                   new_entry)
from transfer_ui import TransferDialog
from widgets import (GlassFrame, PasswordEdit, StrengthBar, Toast, button, clear_secret_clipboard, copy_secret, icon_button,
                     label, run_bg)

AVATARS = ("#0071e3", "#5e5ce6", "#af52de", "#d6336c", "#c93400", "#248a3d", "#0a8aa8", "#6e6e73")
MIN_MASTER = 10
WARN = QMessageBox.Warning


def avatar_color(title: str) -> QColor:
    return QColor(AVATARS[sum(ord(c) for c in title) % len(AVATARS)])


def avatar_pixmap(title: str, size: int, icon: QPixmap | None = None, dpr=2.0) -> QPixmap:
    """Iniziale colorata, oppure l'icona del sito su un riquadro bianco (leggibile anche nel tema scuro)."""
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.fill(Qt.transparent)
    pm.setDevicePixelRatio(dpr)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.setPen(Qt.NoPen)
    if icon is not None and not icon.isNull():
        p.setBrush(QColor("#ffffff"))
        p.setPen(QPen(QColor(0, 0, 0, 38), 1))
        p.drawRoundedRect(QRectF(0.5, 0.5, size - 1, size - 1), size * 0.3, size * 0.3)
        inner = size * 0.62
        p.drawPixmap(QRectF((size - inner) / 2, (size - inner) / 2, inner, inner), icon, QRectF(icon.rect()))
        p.end()
        return pm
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


CARD_COLORS = {"credit": ("#2b59c3", "#6a3fd0"), "debit": ("#0f766e", "#14b8a6"), "bancomat": ("#b45309", "#f59e0b")}


def card_pixmap(ctype: str, size: int, dpr=2.0) -> QPixmap:
    """Riquadro colorato col simbolo della carta (un colore per tipo)."""
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.fill(Qt.transparent)
    pm.setDevicePixelRatio(dpr)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    a, b = CARD_COLORS.get(ctype, CARD_COLORS["credit"])
    g = QLinearGradient(0, 0, size, size)
    g.setColorAt(0, QColor(a))
    g.setColorAt(1, QColor(b))
    p.setBrush(g)
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.3, size * 0.3)
    inner = int(size * 0.56)
    p.drawPixmap(int((size - inner) / 2), int((size - inner) / 2), icons.pixmap("credit-card", "#ffffff", inner, 2.0, dpr))
    p.end()
    return pm


def subtitle(e):
    """Riga sotto il nome nell'elenco: primo utente e, se ce ne sono più di uno, il numero di account."""
    if is_card(e):
        c = e["card"]
        return " · ".join(x for x in (CARD_TYPES.get(c.get("type"), "Carta"), f"•••• {card_last4(e)}" if card_last4(e) else "",
                                      c.get("bank", "")) if x)
    acc = e.get("accounts", [])
    if not acc:
        return e.get("url", "")
    first = acc[0].get("username") or acc[0].get("label") or ""
    return f"{len(acc)} account · {first}" if len(acc) > 1 else (first or e.get("url", ""))


def fmt_time(ts):
    return time.strftime("%d/%m/%Y %H:%M", time.localtime(ts))


# --------------------------------------------------------------------------- #
# Schermata di creazione / sblocco
# --------------------------------------------------------------------------- #
class LockPage(QWidget):
    submitted = Signal(str)
    restore_requested = Signal()
    forgot_requested = Signal()
    passkey_requested = Signal()
    transfer_requested = Signal()
    replaced_requested = Signal()

    def __init__(self):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.card = GlassFrame()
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
        self.forgot = button("Password dimenticata?", name="linkbtn")
        self.pk = button("Sblocca con la passkey", "key")
        self.pk.hide()
        self.receive = button("Hai già Cassaforte? Ricevi l'archivio da un altro dispositivo", name="linkbtn")
        self.replaced = button("Ripristina l'archivio sostituito", "undo", name="linkbtn")
        for w in (self.pw, self.rep, self.bar, self.ack, self.hint, self.error, self.go, self.pk, self.restore, self.forgot,
                  self.receive, self.replaced):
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
        self.forgot.clicked.connect(self.forgot_requested)
        self.pk.clicked.connect(self.passkey_requested)
        self.receive.clicked.connect(self.transfer_requested)
        self.replaced.clicked.connect(self.replaced_requested)
        self.mode = "unlock"
        self.set_mode("unlock")

    def set_mode(self, mode, can_recover=False, has_passkey=False, has_replaced=False):
        self.mode = mode
        create = mode == "create"
        self.pk.setVisible(not create and has_passkey)
        self.forgot.setVisible(not create and can_recover)
        self.receive.setVisible(create)
        self.replaced.setVisible(not create and has_replaced)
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
        for w in (self.pw, self.rep, self.ack, self.receive, self.replaced):
            w.setEnabled(not busy)
        self.pk.setEnabled(not busy)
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
        self.ic.setPixmap(icons.pixmap(self._icon_name, "accent_text", 18))
        self.tx.setStyleSheet("font-weight: 600;" if on else "")
        self.ct.setStyleSheet(f"color: {P.accent_text};" if on else "")


# --------------------------------------------------------------------------- #
# Elenco
# --------------------------------------------------------------------------- #
ROLE_ID, ROLE_SUB, ROLE_FAV, ROLE_ACC, ROLE_MULTI, ROLE_OPEN, ROLE_HOST = (Qt.UserRole + i for i in range(7))
ROLE_CARD = Qt.UserRole + 8              # tipo di carta (vuoto per le password)


class EntryDelegate(QStyledItemDelegate):
    """Riga di un sito. I siti con più account si aprono come una cartella: gli account compaiono sotto, rientrati."""
    H, H_CHILD = 62, 46
    toggle = None                      # callback(entry_id), impostata da MainPage
    site_pm = staticmethod(lambda host: None)      # callback(dominio) -> QPixmap | None

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), self.H_CHILD if index.data(ROLE_ACC) else self.H)

    @staticmethod
    def _chev_rect(r):
        return QRectF(r.right() - 34, r.top() + (r.height() - 26) / 2, 26, 26)

    def editorEvent(self, event, model, option, index):
        if (event.type() == QEvent.MouseButtonRelease and index.data(ROLE_MULTI) and not index.data(ROLE_ACC)
                and self.toggle and self._chev_rect(QRectF(option.rect).adjusted(8, 3, -8, -3)).contains(event.position())):
            self.toggle(index.data(ROLE_ID))
            return True
        return False

    def paint(self, p, option, index):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        child = bool(index.data(ROLE_ACC))
        r = QRectF(option.rect).adjusted(8 + (26 if child else 0), 3, -8, -3)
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
        sub = index.data(ROLE_SUB) or ""
        fav = index.data(ROLE_FAV)
        multi = bool(index.data(ROLE_MULTI)) and not child
        f = QFont(option.font)
        f.setWeight(QFont.DemiBold)
        f2 = QFont(option.font)
        f2.setPointSizeF(theme.FS_SMALL + 0.5)
        if child:
            # guida verticale e icona dell'account, per far capire che sta "dentro" il sito
            p.setPen(QPen(qcolor(P.border), 1.5))
            gx = option.rect.left() + 8 + 12
            p.drawLine(int(gx), option.rect.top(), int(gx), option.rect.bottom() - (option.rect.height() // 2 if index.data(Qt.UserRole + 7) else 0))
            p.drawLine(int(gx), int(r.center().y()), int(r.left() - 2), int(r.center().y()))
            p.drawPixmap(int(r.left() + 10), int(r.center().y() - 9), icons.pixmap("user", "#ffffff" if selected else "text2", 18))
            x = r.left() + 38
            right = r.right() - 12
            p.setFont(f)
            p.setPen(qcolor(P.on_accent if selected else P.text))
            p.drawText(QRectF(x, r.top() + 5, right - x, 18), Qt.AlignVCenter | Qt.AlignLeft,
                       QFontMetrics(f).elidedText(title, Qt.ElideRight, int(right - x)))
            p.setFont(f2)
            p.setPen(QColor(255, 255, 255, 215) if selected else qcolor(P.muted))
            p.drawText(QRectF(x, r.top() + 22, right - x, 16), Qt.AlignVCenter | Qt.AlignLeft,
                       QFontMetrics(f2).elidedText(sub, Qt.ElideRight, int(right - x)))
            p.restore()
            return
        ctype = index.data(ROLE_CARD)
        av = card_pixmap(ctype, 38) if ctype else avatar_pixmap(title, 38, self.site_pm(index.data(ROLE_HOST)))
        p.drawPixmap(int(r.left() + 10), int(r.top() + (r.height() - 38) / 2), av)
        x = r.left() + 58
        right = r.right() - (34 if (fav or multi) else 12) - (26 if (fav and multi) else 0)
        p.setFont(f)
        p.setPen(qcolor(P.on_accent if selected else P.text))
        p.drawText(QRectF(x, r.top() + 9, right - x, 20), Qt.AlignVCenter | Qt.AlignLeft,
                   QFontMetrics(f).elidedText(title, Qt.ElideRight, int(right - x)))
        p.setFont(f2)
        p.setPen(QColor(255, 255, 255, 215) if selected else qcolor(P.muted))
        p.drawText(QRectF(x, r.top() + 29, right - x, 20), Qt.AlignVCenter | Qt.AlignLeft,
                   QFontMetrics(f2).elidedText(sub, Qt.ElideRight, int(right - x)))
        edge = r.right() - 8
        if multi:
            cr = self._chev_rect(QRectF(option.rect).adjusted(8, 3, -8, -3))
            name = "chevron-down" if index.data(ROLE_OPEN) else "chevron-right"
            p.drawPixmap(int(cr.left() + 4), int(cr.top() + 4), icons.pixmap(name, "#ffffff" if selected else "text2", 18))
            edge = cr.left() - 2
        if fav:
            p.drawPixmap(int(edge - 20), int(r.top() + (r.height() - 15) / 2), icons.pixmap("star-fill", "#ffffff" if selected else "warn", 15))
        p.restore()


# --------------------------------------------------------------------------- #
# Dettaglio
# --------------------------------------------------------------------------- #
class CardFace(QWidget):
    """Disegno della carta con numero, intestatario e scadenza (numero nascosto finché non si preme l'occhio)."""

    def __init__(self, c, grouped, revealed):
        super().__init__()
        self.c, self.grouped, self.revealed = c, grouped, revealed
        self.setFixedSize(340, 200)
        self.setAccessibleName("Carta")

    def set_revealed(self, on):
        self.revealed = on
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        a, b = CARD_COLORS.get(self.c.get("type"), CARD_COLORS["credit"])
        g = QLinearGradient(0, 0, self.width(), self.height())
        g.setColorAt(0, QColor(a))
        g.setColorAt(1, QColor(b))
        p.setBrush(g)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(0, 0, self.width(), self.height()), 18, 18)
        white = QColor("#ffffff")
        soft = QColor(255, 255, 255, 200)
        f = QFont("Segoe UI Variable Display")
        f.setPixelSize(13)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(soft)
        p.drawText(QRectF(22, 18, 296, 20), Qt.AlignLeft | Qt.AlignVCenter, CARD_TYPES.get(self.c.get("type"), "Carta").upper())
        p.drawPixmap(self.width() - 22 - 26, 16, icons.pixmap("credit-card", "#ffffff", 26, 1.8))
        mono = QFont("Cascadia Mono")
        mono.setStyleHint(QFont.Monospace)
        mono.setPixelSize(20)
        p.setFont(mono)
        p.setPen(white)
        digits = self.grouped.replace(" ", "")
        if self.revealed:
            shown = self.grouped
        else:
            shown = " ".join(("•" * 4 if i + 4 < len(digits) else digits[i:i + 4]) for i in range(0, len(digits), 4))
        p.drawText(QRectF(22, 78, 296, 32), Qt.AlignLeft | Qt.AlignVCenter, shown or "•••• •••• •••• ••••")
        f2 = QFont("Segoe UI Variable Display")
        f2.setPixelSize(10)
        p.setFont(f2)
        p.setPen(soft)
        p.drawText(QRectF(22, 140, 200, 14), Qt.AlignLeft, "INTESTATARIO")
        p.drawText(QRectF(self.width() - 22 - 80, 140, 80, 14), Qt.AlignRight, "SCADENZA")
        f3 = QFont("Segoe UI Variable Display")
        f3.setPixelSize(15)
        f3.setWeight(QFont.DemiBold)
        p.setFont(f3)
        p.setPen(white)
        holder = QFontMetrics(f3).elidedText((self.c.get("holder") or "").upper(), Qt.ElideRight, 210)
        p.drawText(QRectF(22, 156, 220, 22), Qt.AlignLeft | Qt.AlignVCenter, holder)
        p.drawText(QRectF(self.width() - 22 - 80, 156, 80, 22), Qt.AlignRight | Qt.AlignVCenter, self.c.get("expiry") or "")
        p.end()


class DetailPanel(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.entry = None
        self.rev_pw, self.rev_codes = set(), set()      # account con password / codici visibili
        self._entry_id = None
        self._cards = {}
        self.focus_acc = None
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

    def show_state(self, total, entry, account_id=None):
        self.repaint_icons()
        self.focus_acc = account_id
        same = bool(entry) and entry.get("id") == self._entry_id
        if not same:
            self.rev_pw, self.rev_codes = set(), set()
        self._entry_id = (entry or {}).get("id")
        self.entry = entry
        if total == 0:
            self.stack.setCurrentIndex(0)
        elif entry is None:
            self.stack.setCurrentIndex(1)
        else:
            self._build(entry, same)
            self.stack.setCurrentIndex(2)
            if account_id and account_id in self._cards:
                card = self._cards[account_id]
                QTimer.singleShot(0, lambda: shiboken6.isValid(card) and self.scroll.ensureWidgetVisible(card, 0, 40))

    # ---- mattoni ----
    @staticmethod
    def _value(text, mono=False):
        l = label(text, "mono" if mono else None, True)
        l.setTextFormat(Qt.PlainText)
        l.setTextInteractionFlags(Qt.TextSelectableByMouse)
        return l

    @staticmethod
    def _row(title, value_widget, *buttons):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(16, 10, 10, 10)
        v = QVBoxLayout()
        v.setSpacing(4)
        v.addWidget(label(title, "small"))
        v.addWidget(value_widget)
        h.addLayout(v, 1)
        for b in buttons:
            h.addWidget(b, 0, Qt.AlignVCenter)
        return w, v

    @staticmethod
    def _card(*rows):
        f = GlassFrame()
        v = QVBoxLayout(f)
        v.setContentsMargins(0, 4, 0, 4)
        v.setSpacing(0)
        for i, r in enumerate(rows):
            if i:
                sep = QFrame()
                sep.setObjectName("sep")
                v.addWidget(sep)
            v.addWidget(r)
        return f

    def _build(self, e, keep_scroll=False):
        bar = self.scroll.verticalScrollBar()
        keep = bar.value() if keep_scroll else 0
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(32, 28, 32, 28)
        lay.setSpacing(12)
        head = QHBoxLayout()
        head.setSpacing(14)
        av = QLabel()
        card = is_card(e)
        av.setPixmap(card_pixmap(e["card"].get("type"), 56) if card
                     else avatar_pixmap(e["title"], 56, self.win.site_pixmap(favicons.host_key(e.get("url")))))
        head.addWidget(av)
        tv = QVBoxLayout()
        tv.setSpacing(2)
        t = label(e["title"], "h1")
        t.setTextFormat(Qt.PlainText)
        t.setWordWrap(True)
        tv.addWidget(t)
        cat_lbl = label(CARD_TYPES.get(e["card"].get("type"), "Carta") if card else (e.get("category") or "Senza categoria"), "small")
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

        if card:
            self._card_section(lay, e)
        if e.get("url") and not card:
            op = icon_button("external", "Apri il sito nel browser")
            op.clicked.connect(lambda: self.win.open_url(e["url"]))
            cu = icon_button("copy", "Copia l'indirizzo")
            cu.clicked.connect(lambda: self.win.copy(e["url"], "Indirizzo", secret=False))
            lay.addWidget(self._card(self._row("SITO WEB", self._value(e["url"]), op, cu)[0]))

        accounts = [] if card else e.get("accounts", [])
        if not accounts and not card:
            lay.addWidget(label("Nessun account salvato. Premi «Modifica» per aggiungerne uno.", "muted", True))
        self._cards = {}
        for i, a in enumerate(accounts):
            card = self._account_card(e, a, i, len(accounts))
            self._cards[a["id"]] = card
            lay.addWidget(card)

        if e.get("notes"):
            lay.addWidget(self._card(self._row("NOTE", self._value(e["notes"]))[0]))
        lay.addWidget(label(f"Creata il {fmt_time(e['created'])}  ·  Modificata il {fmt_time(e['modified'])}", "small"))
        lay.addStretch(1)
        self.scroll.setWidget(w)
        if keep:
            QTimer.singleShot(0, lambda: bar.setValue(keep))

    def _card_section(self, lay, e):
        c = e["card"]
        rid = e["id"]
        digits = "".join(ch for ch in str(c.get("number", "")) if ch.isdigit())
        grouped = " ".join(digits[i:i + 4] for i in range(0, len(digits), 4))
        face = CardFace(c, grouped, f"{rid}:num" in self.rev_pw)
        lay.addWidget(face, 0, Qt.AlignLeft)
        rows = []

        def plain(title, text, what):
            cp = icon_button("copy", f"Copia: {what.lower()}")
            cp.clicked.connect(lambda _=False: self.win.copy(text, what, secret=False))
            rows.append(self._row(title, self._value(text), cp)[0])

        def secret(title, key, text, what, shown=None):
            k = f"{rid}:{key}"
            lbl = self._value("", True)
            eye = icon_button("eye", "Mostra")
            cp = icon_button("copy", f"Copia: {what.lower()}")

            def paint():
                on = k in self.rev_pw
                lbl.setText((shown if shown is not None else text) if on else "•" * min(len(text), 16 if key == "num" else 8))
                eye.setIcon(icons.icon("eye-off" if on else "eye", "text2"))
                eye.setToolTip("Nascondi" if on else "Mostra")
                if key == "num":
                    face.set_revealed(on)

            def toggle():
                self.rev_pw.symmetric_difference_update({k})
                paint()
            eye.clicked.connect(toggle)
            cp.clicked.connect(lambda _=False: self.win.copy(text, what))
            paint()
            rows.append(self._row(title, lbl, eye, cp)[0])

        if digits:
            secret("NUMERO DELLA CARTA", "num", digits, "Numero della carta", grouped)
        if c.get("holder"):
            plain("INTESTATARIO", c["holder"], "Intestatario")
        if c.get("expiry"):
            plain("SCADENZA", c["expiry"], "Scadenza")
        if c.get("cvc"):
            secret("CVC", "cvc", c["cvc"], "CVC")
        if c.get("pin"):
            secret("PIN", "pin", c["pin"], "PIN")
        if c.get("key6"):
            secret("KEY6", "key6", c["key6"], "Key6")
        if c.get("bank"):
            plain("BANCA O EMITTENTE", c["bank"], "Emittente")
        if rows:
            lay.addWidget(self._card(*rows))

    def _account_card(self, e, a, i, n):
        head = QWidget()
        hl = QHBoxLayout(head)
        hl.setContentsMargins(16, 8, 16, 6)
        t = label(a.get("label") or (f"Account {i + 1}" if n > 1 else "Account"), "h2")
        t.setTextFormat(Qt.PlainText)
        hl.addWidget(t, 1)
        rows = [head]
        if a.get("username"):
            cp = icon_button("copy", "Copia il nome utente (Ctrl+B)" if i == 0 else "Copia il nome utente")
            cp.clicked.connect(lambda _=False, u=a["username"]: self.win.copy(u, "Nome utente", secret=False))
            rows.append(self._row("NOME UTENTE", self._value(a["username"]), cp)[0])
        if a.get("password"):
            rows.append(self._password_row(a, i))
        if a.get("codes"):
            rows.append(self._codes_row(e, a))
        if len(rows) == 1:
            rows.append(self._row("DETTAGLI", self._value("Nessuna credenziale salvata.")))
            rows[-1] = rows[-1][0]
        return self._card(*rows)

    def _password_row(self, a, i):
        lbl = self._value("", True)
        eye = icon_button("eye", "Mostra la password")
        cpw = icon_button("copy", "Copia la password (Ctrl+Maiusc+C)" if i == 0 else "Copia la password")

        def paint():
            on = a["id"] in self.rev_pw
            lbl.setText(a["password"] if on else "•" * 12)
            eye.setIcon(icons.icon("eye-off" if on else "eye", "text2"))
            eye.setToolTip("Nascondi la password" if on else "Mostra la password")

        def toggle():
            self.rev_pw.symmetric_difference_update({a["id"]})
            paint()

        eye.clicked.connect(toggle)
        cpw.clicked.connect(lambda: self.win.copy(a["password"], "Password"))
        paint()
        row, v = self._row("PASSWORD", lbl, eye, cpw)
        strength_bar = StrengthBar()
        strength_bar.set_password(a["password"])
        v.addWidget(strength_bar)
        return row

    def _codes_row(self, e, a):
        host = QWidget()
        hl = QVBoxLayout(host)
        hl.setContentsMargins(16, 10, 10, 10)
        hl.setSpacing(6)

        def render():
            MainPage._clear_layout(hl)
            codes = a["codes"]
            free = [c for c in codes if not c["used"]]
            shown = a["id"] in self.rev_codes
            top = QHBoxLayout()
            top.addWidget(label(f"CODICI DI RECUPERO · {len(free)} su {len(codes)} disponibili", "small"), 1)
            eye = icon_button("eye-off" if shown else "eye", "Nascondi i codici" if shown else "Mostra i codici")
            eye.clicked.connect(lambda: (self.rev_codes.symmetric_difference_update({a["id"]}), render()))
            cpall = icon_button("copy", "Copia i codici non ancora usati")
            cpall.setEnabled(bool(free))
            cpall.clicked.connect(lambda: self.win.copy("\n".join(c["code"] for c in free), "Codici",
                                                        done="Codici non usati copiati."))
            top.addWidget(eye)
            top.addWidget(cpall)
            hl.addLayout(top)
            if not shown:
                hl.addWidget(label("•••••••• ••••••••  Premi l'occhio per vedere i codici.", "muted"))
                return
            for c in codes:
                row = QHBoxLayout()
                lbl = label(c["code"] + ("   (usato)" if c["used"] else ""), "mono_used" if c["used"] else "mono")
                lbl.setTextFormat(Qt.PlainText)
                lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
                row.addWidget(lbl, 1)
                cc = icon_button("copy", "Copia questo codice")
                cc.clicked.connect(lambda _=False, code=c["code"]: self.win.copy(code, "Codice"))
                used = icon_button("undo" if c["used"] else "check",
                                   "Segna come non usato" if c["used"] else "Segna come usato")
                used.clicked.connect(lambda _=False, c=c: toggle_used(c))
                row.addWidget(cc)
                row.addWidget(used)
                hl.addLayout(row)

        def toggle_used(c):
            c["used"] = not c["used"]
            if self.win.save_entry(e):
                render()
            else:
                c["used"] = not c["used"]

        render()
        return host


# --------------------------------------------------------------------------- #
# Pagina principale
# --------------------------------------------------------------------------- #
class IconTask(QThread):
    """Scarica le icone fuori dal thread dell'interfaccia; non tocca mai l'archivio (lo fa il thread principale)."""
    got = Signal(str, object)

    def __init__(self, hosts):
        super().__init__()
        self.hosts = hosts

    def run(self):
        for h in self.hosts:
            if self.isInterruptionRequested():
                return
            self.got.emit(h, favicons.fetch(h))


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
        self.delegate = EntryDelegate(self.list)
        self.delegate.toggle = self.toggle_open
        self.delegate.site_pm = win.site_pixmap
        self.list.setItemDelegate(self.delegate)
        self.open_ids: set[str] = set()                  # siti-cartella aperti
        self.list.installEventFilter(self)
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
        self.new_btn.clicked.connect(self.new_menu)

    def new_menu(self):
        """«Nuova»: sceglie che cosa aggiungere (una password o una carta)."""
        if not self.win.vault.unlocked:
            return
        menu = QMenu(self)
        first = menu.addAction(icons.icon("key", "text"), "Password o accesso a un sito")
        first.triggered.connect(lambda: self.win.add_entry())
        menu.addSeparator()
        for key, text in CARD_TYPES.items():
            act = menu.addAction(icons.icon("credit-card", "text"), text)
            act.triggered.connect(lambda _=False, k=key: self.win.add_entry(k))
        pos = self.new_btn.mapToGlobal(self.new_btn.rect().bottomLeft())
        menu.exec(pos)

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
        self.side_lay.addSpacing(12)
        self.side_lay.addWidget(label("  SEZIONI", "small"))
        add("key", "Password", ("kind", "login"), sum(1 for e in ents if not is_card(e)))
        add("credit-card", "Carte", ("kind", "card"), sum(1 for e in ents if is_card(e)))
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
            if kind == "kind" and (is_card(e) != (val == "card")):
                continue
            hay = [str(e.get(k, "")) for k in ("title", "url", "notes", "category")]
            if is_card(e):
                hay += [str(e["card"].get(k, "")) for k in ("holder", "bank")] + [CARD_TYPES.get(e["card"].get("type"), "")]
            hay += [str(a.get(k, "")) for a in e.get("accounts", []) for k in ("label", "username")]
            if q and not any(q in h.lower() for h in hay):
                continue
            out.append(e)
        return sorted(out, key=lambda e: e["title"].lower())

    def refresh_list(self, select_id=None, select_acc=None):
        cur = self.list.currentItem()
        keep = select_id if isinstance(select_id, str) else (cur.data(ROLE_ID) if cur else None)
        keep_acc = select_acc if select_acc else (cur.data(ROLE_ACC) if cur and select_id is None else None)
        self.list.blockSignals(True)
        self.list.clear()
        items = self.visible_entries()
        q = self.search.text().strip()
        target = None
        for e in items:
            accs = e.get("accounts", [])
            multi = len(accs) > 1
            opened = multi and (e["id"] in self.open_ids or (q and e["id"] == select_id))
            it = QListWidgetItem(e["title"])
            it.setData(ROLE_ID, e["id"])
            it.setData(ROLE_SUB, subtitle(e))
            it.setData(ROLE_FAV, bool(e.get("fav")))
            it.setData(ROLE_MULTI, multi)
            it.setData(ROLE_HOST, favicons.host_key(e.get("url")))
            it.setData(ROLE_CARD, e["card"].get("type") if is_card(e) else None)
            it.setData(ROLE_OPEN, bool(opened))
            it.setToolTip(e["title"] + (" (premi la freccia per aprire gli account)" if multi and not opened else ""))
            self.list.addItem(it)
            if e["id"] == keep and not keep_acc:
                target = it
            if opened:
                for i, a in enumerate(accs):
                    ch = QListWidgetItem(a.get("label") or a.get("username") or f"Account {i + 1}")
                    ch.setData(ROLE_ID, e["id"])
                    ch.setData(ROLE_ACC, a["id"])
                    ch.setData(ROLE_SUB, a.get("username", "") if a.get("label") else "Account")
                    ch.setData(Qt.UserRole + 7, i == len(accs) - 1)       # ultimo figlio: la guida si ferma a metà riga
                    self.list.addItem(ch)
                    if e["id"] == keep and keep_acc == a["id"]:
                        target = ch
        self.list.setCurrentItem(target)
        self.list.blockSignals(False)
        total = len(self.win.vault.entries)
        self.count.setText(f"{len(items)} {'voce' if len(items) == 1 else 'voci'}" if total else "")
        self.search.setEnabled(total > 0)
        self._selected()
        if total and not items:
            self.no_results.setText(f"Nessun risultato per «{q}».\nProva con un'altra parola." if q
                                    else "Non ci sono voci in questa sezione.")
            self.no_results.show()
        else:
            self.no_results.hide()
        self.win.refresh_icons()

    def toggle_open(self, entry_id, state=None):
        want = (entry_id not in self.open_ids) if state is None else state
        (self.open_ids.add if want else self.open_ids.discard)(entry_id)
        cur = self.list.currentItem()
        if not want and cur is not None and cur.data(ROLE_ID) == entry_id:
            self.refresh_list(entry_id)          # richiudendo, la selezione torna sul sito
        else:
            self.refresh_list()

    def eventFilter(self, obj, ev):
        # frecce destra/sinistra aprono e chiudono la cartella, come in Esplora file
        if obj is self.list and ev.type() == QEvent.KeyPress and ev.key() in (Qt.Key_Right, Qt.Key_Left):
            it = self.list.currentItem()
            if it is not None and it.data(ROLE_MULTI):
                if ev.key() == Qt.Key_Right and not it.data(ROLE_OPEN):
                    self.toggle_open(it.data(ROLE_ID), True)
                    return True
                if ev.key() == Qt.Key_Left and it.data(ROLE_OPEN):
                    self.toggle_open(it.data(ROLE_ID), False)
                    return True
            elif it is not None and it.data(ROLE_ACC) and ev.key() == Qt.Key_Left:
                self.toggle_open(it.data(ROLE_ID), False)
                return True
        return super().eventFilter(obj, ev)

    def current_entry(self):
        it = self.list.currentItem()
        if not it:
            return None
        return next((e for e in self.win.vault.entries if e["id"] == it.data(ROLE_ID)), None)

    def current_account_id(self):
        it = self.list.currentItem()
        return it.data(ROLE_ACC) if it else None

    def _selected(self, *_):
        it = self.list.currentItem()
        if it and not it.isSelected():
            it.setSelected(True)
        self.detail.show_state(len(self.win.vault.entries), self.current_entry(), self.current_account_id())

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
        self.detail._entry_id = None
        self.detail.rev_pw.clear()
        self.detail.rev_codes.clear()


# --------------------------------------------------------------------------- #
# Finestra
# --------------------------------------------------------------------------- #
def _csv_safe(v: str) -> str:
    """Un campo di testo che inizia con = + - @ sarebbe una formula in Excel: si neutralizza (non per le password)."""
    v = str(v)
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


class Window(QMainWindow):
    def __init__(self, app: QApplication, settings: Settings, vault: Vault):
        super().__init__()
        self.app, self.settings, self.vault = app, settings, vault
        theme.GLASS = theme.detect_glass()
        if theme.GLASS:
            self.setAttribute(Qt.WA_TranslucentBackground)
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
        self.lockpage.forgot_requested.connect(self._forgot)
        self.lockpage.passkey_requested.connect(self._unlock_passkey)
        self.lockpage.transfer_requested.connect(self.open_transfer)
        self.lockpage.replaced_requested.connect(self._restore_replaced)
        self._creating = False

        for seq, fn in (("Ctrl+N", self.main.new_menu), ("Ctrl+F", self._focus_search), ("Ctrl+L", self.lock),
                        ("Ctrl+E", self._edit_current), ("Ctrl+B", self._copy_user), ("Ctrl+Shift+C", self._copy_pw),
                        ("Ctrl+G", self.open_generator), ("Ctrl+,", self.open_settings), ("Esc", self._escape),
                        ("Del", self._delete_current)):
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.WindowShortcut)
            sc.activated.connect(fn)

        self._icon_pm, self._icon_task, self._icons_changed = {}, None, False
        self.idle = QTimer(self)
        self.idle.timeout.connect(self._check_idle)
        self.idle.start(5000)
        app.installEventFilter(self)
        QGuiApplication.styleHints().colorSchemeChanged.connect(
            lambda *_: self.restyle() if self.settings["theme"] == "system" else None)
        self.restyle()
        self._show_lock()
        QTimer.singleShot(700, self._auto_passkey)
        QTimer.singleShot(3000, self._auto_check)       # a finestra già aperta, senza rallentare l'avvio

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
        if theme.GLASS and not theme.backdrop(self):
            theme.GLASS = False          # Windows ha rifiutato l'effetto: si torna alle superfici opache
            self.setAttribute(Qt.WA_TranslucentBackground, False)
            self.restyle()

    def settings_changed(self):
        self._last_activity = time.monotonic()

    # ---- blocco / sblocco ----
    def _show_lock(self):
        info = self.vault.passkey_info() if self.vault.exists else None
        self.lockpage.set_mode("unlock" if self.vault.exists else "create",
                               self.vault.exists and self.vault.has_recovery_wrap(),
                               info is not None and passkey.available() and passkey.exists(info[0]),
                               os.path.isfile(self.vault.replaced_path))
        self.stack.setCurrentWidget(self.lockpage)

    def _submit(self, master):
        if self._busy:
            return
        self._busy = True
        self.lockpage.set_busy(True)
        create = self.lockpage.mode == "create"
        self._creating = create
        run_bg(lambda: (self.vault.create(master) if create else self.vault.unlock(master)),
               self._unlocked, self._unlock_failed)

    def _unlock_passkey(self):
        info = self.vault.passkey_info()
        if self._busy or info is None:
            return
        self._busy = True
        self._creating = False
        self.lockpage.set_busy(True)
        self.lockpage.error.setText("")
        cid, salt = info

        def work():
            self.vault.unlock_passkey(passkey.get_secret(cid, salt))
        run_bg(work, self._unlocked, self._unlock_failed)

    def _unlocked(self, _):
        self._busy = False
        self._last_activity = time.monotonic()
        self.lockpage.reset()
        self.main.load()
        self.stack.setCurrentWidget(self.main)
        self.toast.raise_()
        self.main.list.setFocus()
        QTimer.singleShot(300, self._recovery_prompt)

    def _unlock_failed(self, exc):
        self._busy = False
        self.lockpage.set_busy(False)
        if isinstance(exc, passkey.PasskeyCancelled):
            return
        if isinstance(exc, passkey.PasskeyError):
            self.lockpage.show_error(str(exc))
        elif isinstance(exc, WrongPassword) and self.vault.passkey_info() is not None and not self.lockpage.pw.text():
            self.lockpage.show_error("La passkey non è più valida. Usa la master password.")
        elif isinstance(exc, WrongPassword):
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

    def _forgot(self):
        if ResetDialog(self, self.vault).exec() and self.vault.unlocked:
            self._creating = False
            self._unlocked(None)
            self.toast.show_message("Master password reimpostata.")

    def _recovery_prompt(self):
        """Dopo la creazione mostra la chiave di recupero; per archivi vecchi offre di crearne una."""
        if not self.vault.unlocked:
            return
        if self._creating:
            self._creating = False
            RecoveryKeyDialog(self, self, True).exec()
            QTimer.singleShot(200, self._offer_passkey)
        elif self.vault.recovery_key is None and self.vault.has_master_key and confirm(
                self, "Crea la chiave di recupero", "Questo archivio non ha ancora una chiave di recupero.", "Crea ora",
                False, "Senza, se dimentichi la master password i dati non si possono recuperare."):
            self._make_recovery_key(True)

    def _offer_passkey(self):
        """Subito dopo la creazione dell'archivio: propone lo sblocco con Windows Hello (una volta sola)."""
        if not self.vault.unlocked or self.passkey_enabled() or not passkey.available():
            return
        if confirm(self, "Sblocca con Windows Hello", "Vuoi aprire Cassaforte con impronta, volto o PIN di Windows?",
                   "Attiva", False, "La master password resta valida come alternativa. Puoi cambiare idea in Impostazioni."):
            self.toggle_passkey(self, reconfirm=False)
        else:
            self.toast.show_message("Puoi attivarlo quando vuoi da Impostazioni.", "info")

    def _auto_passkey(self):
        """Se c'è una passkey, apre da sola la finestra di Windows Hello (non dopo un blocco manuale)."""
        lp = self.lockpage
        if (self.stack.currentWidget() is lp and lp.mode == "unlock" and not lp.pk.isHidden() and not self._busy
                and not self.isMinimized() and self.isActiveWindow()):
            self._unlock_passkey()

    def _make_recovery_key(self, first_time):
        run_bg(self.vault.new_recovery_key, lambda _: RecoveryKeyDialog(self, self, first_time).exec(),
               lambda exc: message(self, "Operazione non riuscita", "Non sono riuscito a creare la chiave.", str(exc), WARN))

    def passkey_enabled(self) -> bool:
        return self.vault.unlocked and self.vault.passkey is not None

    def toggle_passkey(self, parent, reconfirm=True) -> bool:
        """Attiva o toglie lo sblocco con passkey. True se qualcosa è cambiato."""
        if not self.vault.unlocked:
            return False
        if self.passkey_enabled():
            if not confirm(parent, "Togli la passkey", "Togliere lo sblocco con passkey?", "Togli", True,
                           "Resterà solo la master password (e la chiave di recupero)."):
                return False
            if not AskPasswordDialog(parent, self.vault, "Per togliere la passkey serve di nuovo la master password.").exec():
                return False
            info = self.vault.passkey_info()
            self.vault.disable_passkey()
            if info:
                passkey.forget(info[0])
            self.toast.show_message("Passkey rimossa.")
            return True
        if not passkey.available():
            message(parent, "Passkey non disponibile", "Questo computer non supporta le passkey.",
                    "Servono Windows 10/11 con Windows Hello configurato.", WARN)
            return False
        if reconfirm and not AskPasswordDialog(parent, self.vault, "Per attivare la passkey serve di nuovo la master password.").exec():
            return False
        salt = os.urandom(32)
        try:
            self.setEnabled(False)
            cid, secret = passkey.create(salt)
        except passkey.PasskeyCancelled:
            return False
        except passkey.PasskeyError as exc:
            message(parent, "Passkey non attivata", str(exc), "", WARN)
            return False
        finally:
            self.setEnabled(True)
        try:
            self.vault.enable_passkey(cid, salt, secret)
        except Exception as exc:
            passkey.forget(cid)                      # niente credenziali orfane in Windows Hello
            log.error("attivazione passkey: %r", exc)
            message(parent, "Passkey non attivata", "Non sono riuscito a salvare l'archivio.", str(exc), WARN)
            return False
        self.toast.show_message("Passkey attivata. Da ora puoi sbloccare con Windows Hello.")
        return True

    def show_recovery(self):
        if not self.vault.unlocked:
            return
        ask = AskPasswordDialog(self, self.vault, "Per vedere la chiave di recupero serve di nuovo la master password.")
        if not ask.exec():
            return
        if self.vault.recovery_key:
            RecoveryKeyDialog(self, self, False).exec()
        else:
            self._make_recovery_key(True)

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
        self._icon_pm.clear()
        if self._icon_task is not None:
            self._icon_task.requestInterruption()
        self.main.clear()
        self._show_lock()
        self.toast.hide()

    def _check_idle(self):
        mins = self.settings["autolock_min"]
        if self.vault.unlocked and mins and time.monotonic() - self._last_activity > mins * 60:
            self.lock()
            self.toast.show_message("Archivio bloccato per inattività.", "info")
            QTimer.singleShot(300, self._auto_passkey)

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
        if self._icon_task is not None:             # niente thread vivi alla chiusura
            self._icon_task.requestInterruption()
            self._icon_task.wait(8000)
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

    def _first_account(self):
        e = self._current()
        return (e.get("accounts") or [{}])[0] if e else {}

    def _copy_user(self):
        if (a := self._first_account()).get("username"):
            self.copy(a["username"], "Nome utente", secret=False)

    def _copy_pw(self):
        if (a := self._first_account()).get("password"):
            self.copy(a["password"], "Password")

    def save_entry(self, e):
        """Salva dopo una modifica diretta (es. codice segnato come usato). True se riuscito."""
        try:
            self.vault.update(e)
            return True
        except (OSError, VaultError) as exc:
            self._save_failed(exc)
            return False

    # ---- azioni sulle voci ----
    def _save_failed(self, exc):
        log.error("salvataggio archivio: %r", exc)
        message(self, "Salvataggio non riuscito", "Non sono riuscito a salvare l'archivio.",
                f"Controlla lo spazio sul disco e i permessi della cartella dei dati. Dettaglio: {exc}", WARN)

    def add_entry(self, ctype=None):
        if not self.vault.unlocked:
            return
        dlg = CardDialog(self, None, ctype) if ctype in CARD_TYPES else EntryDialog(self, self.settings, self.vault.categories())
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
            self.toast.show_message("Carta salvata." if is_card(e) else "Voce salvata.")

    def edit_entry(self, e):
        dlg = CardDialog(self, e) if is_card(e) else EntryDialog(self, self.settings, self.vault.categories(), e)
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

    def copy(self, text, what, secret=True, done=None):
        s = self.settings["clip_clear_s"] if secret else 0
        copy_secret(text, s)
        extra = f" Sparirà dagli appunti tra {s} s." if s else ""
        base = done or (f"{what} copiata." if what in ("Password",) else f"{what} copiato.")
        self.toast.show_message(base + extra)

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

    def open_about(self, found=None):
        AboutDialog(self, self.apply_update, found).exec()

    # ---- icone dei siti ----
    def site_pixmap(self, host):
        """Icona del sito (già scaricata e salvata cifrata nell'archivio), oppure None."""
        if not host or not self.settings["show_icons"] or not self.vault.unlocked:
            return None
        if host in self._icon_pm:
            return self._icon_pm[host]
        rec = self.vault.icons.get(host) or {}
        pm = None
        if rec.get("png"):
            img = QImage()
            if img.loadFromData(base64.b64decode(rec["png"])):
                pm = QPixmap.fromImage(img)
        self._icon_pm[host] = pm
        return pm

    def refresh_icons(self):
        """Scarica in sottofondo le icone che mancano (una sola volta per sito; i tentativi falliti si ripetono dopo 14 giorni)."""
        if not self.settings["show_icons"] or not self.vault.unlocked or self._icon_task is not None:
            return
        now, todo = time.time(), []
        for e in self.vault.entries:
            h = favicons.host_key(e.get("url"))
            rec = self.vault.icons.get(h) if h else None
            if h and h not in todo and (rec is None or (not rec.get("png") and now - rec.get("t", 0) > 14 * 86400)):
                todo.append(h)
        if not todo:
            return
        self._icon_task = task = IconTask(todo[:40])
        task.got.connect(self._icon_got)
        task.finished.connect(lambda: self._icons_done(task))
        task.start()

    def _icon_got(self, host, png):
        if not self.vault.unlocked:                 # nel frattempo l'archivio è stato bloccato: si scarta tutto
            return
        self.vault.icons[host] = dict(png=base64.b64encode(png).decode() if png else "", t=int(time.time()))
        self._icon_pm.pop(host, None)
        self._icons_changed = True

    def _icons_done(self, task):
        self._icon_task = None
        task.deleteLater()
        if self._icons_changed and self.vault.unlocked:
            self._icons_changed = False
            try:
                self.vault.save()
            except (OSError, VaultError) as exc:
                common.log.error("salvataggio icone: %s", exc)
            self.main.refresh_list()

    def _auto_check(self):
        """All'avvio, se l'utente non l'ha disattivato, controlla in silenzio se c'è una versione nuova."""
        if not self.settings["check_updates"] or not updater.install_dir():
            return
        run_bg(updater.check, self._auto_found, lambda exc: common.log.info("controllo aggiornamenti: %s", exc))

    def _auto_found(self, upd):
        if upd is not None:
            self.toast.show_message(f"È disponibile Cassaforte {upd.version}.", "info", "Aggiorna",
                                    lambda: self.open_about(upd), 15000)

    def apply_update(self, setup, sha256=None):
        """Chiude l'archivio e avvia l'installer scaricato e verificato; l'installer riapre l'app."""
        try:
            updater.launch_installer(setup, updater.install_dir(), sha256)
        except updater.UpdateError as exc:
            common.log.error("avvio aggiornamento: %s", exc)
            return False
        QTimer.singleShot(150, self.close)          # closeEvent blocca l'archivio e svuota gli appunti
        return True

    def change_master(self):
        dlg = ChangeMasterDialog(self, self.vault)
        if dlg.exec():
            # cambiare la master rinnova anche la chiave di recupero: quella vecchia non vale più
            RecoveryKeyDialog(self, self, True).exec()
            self.toast.show_message("Master password cambiata."
                                    + (" La passkey è stata tolta: riattivala dalle Impostazioni." if getattr(dlg, "passkey_dropped", False) else ""))

    # ---- trasferimento tra dispositivi ----
    def open_transfer(self, parent=None):
        if self._busy or not (self.vault.unlocked or not self.vault.exists):
            return
        TransferDialog(parent if isinstance(parent, QWidget) else self, self).exec()

    def transfer_applied(self, peer, result="replaced"):
        """L'archivio è già cambiato: aggiorna la finestra. `result` = "replaced", oppure (aggiunte, aggiornate) se è stato unito."""
        if result == (0, 0):
            return self.toast.show_message(f"Nessuna novità da {peer}: hai già tutto.", "info")
        if result != "replaced" and not self.vault.unlocked:
            return                                     # unito e bloccato nel frattempo: si vedrà al prossimo sblocco
        self._icon_pm.clear()
        if self._icon_task is not None:
            self._icon_task.requestInterruption()
        self.main.clear()
        if self.vault.unlocked:
            self.main.load()
            if result == "replaced":
                self.toast.show_message(f"Archivio aggiornato da {peer}.")
            else:
                self.toast.show_message(f"Novità da {peer}: aggiunte {result[0]}, aggiornate {result[1]}.", ms=9000)
            return
        for d in self.app.topLevelWidgets():
            if d is not self and d.isVisible() and hasattr(d, "reject"):
                d.reject()
        self._show_lock()
        self.toast.show_message(f"Archivio ricevuto da {peer}. Aprilo con la sua master password.", ms=9000)

    def _restore_replaced(self):
        if not confirm(self, "Ripristina l'archivio sostituito", "Rimettere l'archivio che c'era prima dell'ultimo trasferimento?",
                       "Ripristina", True, "Quello attuale viene sostituito. Servirà la master password di quello ripristinato."):
            return
        try:
            self.vault.restore_replaced()
        except (OSError, VaultError) as exc:
            log.error("ripristino archivio sostituito: %r", exc)
            return self.lockpage.show_error("Non sono riuscito a ripristinare l'archivio.")
        self._show_lock()
        self.toast.show_message("Archivio ripristinato. Inserisci la sua master password.", "info")

    # ---- dati ----
    def export_csv(self):
        if not confirm(self, "Esporta in CSV", "Il file CSV non è cifrato: chiunque lo trovi potrà leggere le tue password.",
                       "Esporta comunque", True, "Conservalo in un posto sicuro e cancellalo appena non ti serve."):
            return
        if not AskPasswordDialog(self, self.vault, "Per esportare tutte le password in chiaro serve di nuovo la master password.").exec():
            return
        path, _ = QFileDialog.getSaveFileName(self, "Esporta in CSV", "cassaforte-export.csv", "File CSV (*.csv)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(["name", "url", "username", "password", "notes", "category", "label", "recovery_codes"])
                for e in self.vault.entries:
                    if is_card(e):
                        continue          # le carte non finiscono mai in un file non cifrato
                    for a in (e.get("accounts") or [{}]):
                        codes = " ".join(c["code"] for c in a.get("codes", []) if not c.get("used"))
                        w.writerow([_csv_safe(e["title"]), _csv_safe(e.get("url", "")), a.get("username", ""), a.get("password", ""),
                                    _csv_safe(e.get("notes", "")), _csv_safe(e.get("category", "")), _csv_safe(a.get("label", "")), codes])
        except OSError as exc:
            return message(self, "Esportazione non riuscita", "Non sono riuscito a scrivere il file.",
                           exc.strerror or str(exc), WARN)
        n = sum(1 for e in self.vault.entries if not is_card(e))
        self.toast.show_message(f"Esportate {n} voci. Le carte restano solo nell'archivio.")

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
                     category=("category", "folder", "grouping", "categoria"),
                     label=("label", "etichetta", "account"), codes=("recovery_codes", "codes", "codici"))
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
        added = skipped = 0
        for r in rows:
            v = {fld: ((r.get(c) or "").strip() if c else "") for fld, c in col.items()}
            title = v["title"] or v["url"] or v["username"]
            if not title:
                skipped += 1
                continue
            acc = new_account(label=v["label"], username=v["username"], password=v["password"],
                              codes=[dict(code=c, used=False) for c in v["codes"].split()])
            # righe con lo stesso nome e sito diventano account della stessa voce
            entry = next((e for e in self.vault.entries
                          if e["title"].lower() == title.lower() and e.get("url", "").lower() == v["url"].lower()), None)
            if entry is None:
                self.vault.entries.append(new_entry(title=title, url=v["url"], notes=v["notes"], category=v["category"],
                                                    accounts=[acc]))
                added += 1
            elif any(x["username"] == acc["username"] and x["password"] == acc["password"] for x in entry["accounts"]):
                skipped += 1
            else:
                entry["accounts"].append(acc)
                added += 1
        try:
            self.vault.save()
        except (OSError, VaultError) as exc:
            return self._save_failed(exc)
        self.main.build_side()
        self.main.refresh_list()
        extra = f" ({skipped} già presenti o vuote)" if skipped else ""
        self.toast.show_message(f"Importati {added} elementi{extra}.")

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
