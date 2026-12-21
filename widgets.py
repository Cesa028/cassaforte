"""Widget riusabili: pulsanti con icona, campo password, barra di robustezza, toast, generatore."""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (QCheckBox, QDialog, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QSlider, QVBoxLayout, QWidget)

import icons
import theme
from theme import P, qcolor
from generator import generate, strength


def button(text="", icon=None, name=None, tip="", access=None, color="text2"):
    b = QPushButton(text)
    if icon:
        b.setIcon(icons.icon(icon, color))
    if name:
        b.setObjectName(name)
    if tip:
        b.setToolTip(tip)
    b.setAccessibleName(access or tip or text)
    b.setCursor(Qt.PointingHandCursor)
    return b


def icon_button(icon, tip, color="text2"):
    b = button("", icon, "ghost", tip, color=color)
    b.setFixedSize(34, 34)
    return b


class GlassFrame(QFrame):
    """Scheda («card»). Con il vetro attivo aggiunge il bordo di luce: un anello sottile con riflessi sugli angoli
    opposti (alto a sinistra e basso a destra) e un leggero bagliore interno."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.setObjectName("card")

    def paintEvent(self, e):
        super().paintEvent(e)
        if not theme.GLASS:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.6, 0.6, -0.6, -0.6)
        hi, lo = (0.34, 0.20) if theme.P.dark else (0.95, 0.70)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0.0, QColor(255, 255, 255, int(255 * hi)))
        g.setColorAt(0.22, QColor(255, 255, 255, 14))
        g.setColorAt(0.78, QColor(255, 255, 255, 14))
        g.setColorAt(1.0, QColor(255, 255, 255, int(255 * lo)))
        if not theme.P.dark:
            p.setPen(QPen(QColor(60, 60, 67, 22), 1))
            p.drawRoundedRect(r, theme.R_LG, theme.R_LG)
        p.setPen(QPen(g, 1.2))
        p.drawRoundedRect(r, theme.R_LG, theme.R_LG)
        glow = r.adjusted(1.6, 1.6, -1.6, -1.6)
        p.setPen(QPen(QColor(255, 255, 255, 22 if theme.P.dark else 60), 2))
        p.drawRoundedRect(glow, theme.R_LG - 1.6, theme.R_LG - 1.6)
        p.end()


_ACRONYMS = {"CVC", "PIN", "KEY6", "URL", "CSV", "SHA", "TPM"}


def sentence_case(text: str) -> str:
    """«NOME DEL SITO» -> «Nome del sito» (le didascalie in maiuscolo non sono nello stile Apple)."""
    head, sep, tail = text.partition(" · ")
    core = head.strip()
    if len(core) < 3 or not core.isupper():
        return text
    words = [w if w in _ACRONYMS else w.lower() for w in head.split(" ")]
    out = " ".join(words)
    lead = head[:len(head) - len(head.lstrip())]
    out = lead + out.lstrip()
    out = out[:len(lead)] + out[len(lead):len(lead) + 1].upper() + out[len(lead) + 1:] if out.strip() and out.strip().split(" ")[0] not in _ACRONYMS else out
    return out + sep + tail


def label(text="", name=None, wrap=False):
    if name == "small":
        text = sentence_case(text)
    l = QLabel(text)
    if name:
        l.setObjectName(name)
    l.setWordWrap(wrap)
    return l


class BackgroundTask(QThread):
    """Esegue una funzione pesante fuori dal thread UI e riporta esito o errore."""
    finished_ok = Signal(object)
    failed = Signal(object)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self._fn = fn

    def run(self):
        try:
            self.finished_ok.emit(self._fn())
        except Exception as exc:  # noqa: BLE001 - l'errore torna alla UI
            self.failed.emit(exc)


_running: set = set()


def run_bg(fn, on_ok, on_err):
    t = BackgroundTask(fn)
    _running.add(t)
    t.finished_ok.connect(on_ok)
    t.failed.connect(on_err)
    t.finished.connect(lambda: (_running.discard(t), t.deleteLater()))
    t.start()
    return t


class PasswordEdit(QLineEdit):
    """Campo password con occhio per mostrare/nascondere."""

    def __init__(self, placeholder="", access="Password"):
        super().__init__()
        self.setEchoMode(QLineEdit.Password)
        self.setPlaceholderText(placeholder)
        self.setAccessibleName(access)
        self._act = self.addAction(icons.icon("eye", "muted"), QLineEdit.TrailingPosition)
        self._act.setToolTip("Mostra la password")
        self._act.triggered.connect(self.toggle)

    def toggle(self):
        show = self.echoMode() == QLineEdit.Password
        self.setEchoMode(QLineEdit.Normal if show else QLineEdit.Password)
        self._act.setIcon(icons.icon("eye-off" if show else "eye", "muted"))
        self._act.setToolTip("Nascondi la password" if show else "Mostra la password")

    def hide_text(self):
        if self.echoMode() == QLineEdit.Normal:
            self.toggle()


class StrengthBar(QWidget):
    """Quattro segmenti colorati + etichetta della robustezza."""

    def __init__(self):
        super().__init__()
        self._score, self._text = -1, ""
        self.setFixedHeight(20)
        self.setAccessibleName("Robustezza della password")

    def set_password(self, pw):
        self._score, bits, self._text = strength(pw)
        self.setAccessibleDescription(self._text or "vuota")
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        col = {0: P.err, 1: P.err, 2: P.warn, 3: P.ok, 4: P.ok}.get(self._score, P.surf3)
        filled = 0 if self._score < 0 else (1, 1, 2, 3, 4)[self._score]
        seg_w = 44
        for i in range(4):
            p.setBrush(qcolor(col if i < filled else P.surf3))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(i * (seg_w + 4), 6, seg_w, 6), 3, 3)
        f = QFont(self.font())
        f.setPointSizeF(theme.FS_SMALL)
        p.setFont(f)
        p.setPen(qcolor(P.muted))
        p.drawText(QRectF(4 * (seg_w + 4) + 6, 0, self.width() - 4 * (seg_w + 4) - 6, 18),
                   Qt.AlignVCenter | Qt.AlignLeft, self._text)


class Toast(QFrame):
    """Messaggio non invasivo in basso, con azione opzionale (es. Annulla)."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("toastbox")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 8, 8, 8)
        lay.setSpacing(8)
        self._icon = QLabel()
        self._msg = QLabel()
        self._msg.setTextFormat(Qt.PlainText)
        self._btn = button("", name="linkbtn")
        lay.addWidget(self._icon)
        lay.addWidget(self._msg)
        lay.addWidget(self._btn)
        self._fx = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._fx)
        self._anim = QPropertyAnimation(self._fx, b"opacity", self)
        self._anim.setDuration(theme.DUR_BASE)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self.dismiss)
        self._btn.clicked.connect(self._action)
        self._cb = None
        self.hide()

    def show_message(self, text, kind="ok", action=None, callback=None, ms=4500):
        self._icon.setPixmap(icons.pixmap({"ok": "check", "err": "alert", "info": "info"}[kind],
                                          {"ok": "ok", "err": "err", "info": "accent_text"}[kind], 16))
        self._msg.setText(text)
        self._btn.setVisible(bool(action))
        self._btn.setText(action or "")
        self._cb = callback
        self.adjustSize()
        self.reposition()
        self.show()
        self.raise_()
        self._anim.stop()
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()
        self._timer.start(ms)

    def reposition(self):
        p = self.parentWidget()
        if p:
            self.move((p.width() - self.width()) // 2, p.height() - self.height() - 28)

    def _action(self):
        cb, self._cb = self._cb, None
        self.dismiss()
        if cb:
            cb()

    def dismiss(self):
        self._timer.stop()
        self.hide()


_last_secret = None


def clear_secret_clipboard(enabled=True):
    """Svuota gli appunti se contengono ancora l'ultimo segreto copiato da qui (all'uscita o al blocco)."""
    global _last_secret
    if enabled and _last_secret and QGuiApplication.clipboard().text() == _last_secret:
        QGuiApplication.clipboard().clear()
    _last_secret = None


def copy_secret(text: str, clear_after_s: int):
    """Copia negli appunti escludendo la cronologia di Windows; li svuota dopo `clear_after_s`."""
    from PySide6.QtCore import QMimeData
    global _last_secret
    _last_secret = text if clear_after_s else None
    cb = QGuiApplication.clipboard()
    md = QMimeData()
    md.setText(text)
    md.setData("ExcludeClipboardContentFromMonitorProcessing", b"1")
    md.setData("CanIncludeInClipboardHistory", b"\x00\x00\x00\x00")
    md.setData("CanUploadToCloudClipboard", b"\x00\x00\x00\x00")
    cb.setMimeData(md)
    if clear_after_s:
        def clear():
            if QGuiApplication.clipboard().text() == text:
                QGuiApplication.clipboard().clear()
        QTimer.singleShot(clear_after_s * 1000, clear)


class GeneratorPanel(QWidget):
    """Opzioni + anteprima del generatore. `settings` conserva le scelte tra le sessioni."""
    generated = Signal(str)

    def __init__(self, settings, use_label=None):
        super().__init__()
        self.s = settings
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        self.preview = label("", "mono")
        self.preview.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.preview.setWordWrap(True)
        self.preview.setAccessibleName("Password generata")
        self.strength = StrengthBar()
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self.preview, 1)
        self.regen = icon_button("refresh", "Genera un'altra password")
        row.addWidget(self.regen)
        lay.addLayout(row)
        lay.addWidget(self.strength)

        lrow = QHBoxLayout()
        lrow.addWidget(label("Lunghezza"))
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(8, 64)
        self.slider.setValue(int(self.s["gen_length"]))
        self.slider.setAccessibleName("Lunghezza della password")
        self.len_lbl = label(str(self.slider.value()), "value")
        lrow.addWidget(self.slider, 1)
        lrow.addWidget(self.len_lbl)
        lay.addLayout(lrow)

        grid = QHBoxLayout()
        self.checks = {}
        for key, text in (("gen_lower", "a-z"), ("gen_upper", "A-Z"), ("gen_digits", "0-9"), ("gen_symbols", "!@#"),
                          ("gen_ambiguous", "Evita O/0 e I/l")):
            c = QCheckBox(text)
            c.setChecked(bool(self.s[key]))
            c.toggled.connect(self._changed)
            self.checks[key] = c
            grid.addWidget(c)
        grid.addStretch(1)
        lay.addLayout(grid)
        self.use_btn = None
        if use_label:
            self.use_btn = button(use_label, "check", "primary")
            self.use_btn.clicked.connect(lambda: self.generated.emit(self.password))
            lay.addWidget(self.use_btn, 0, Qt.AlignRight)
        self.slider.valueChanged.connect(self._changed)
        self.regen.clicked.connect(self.refresh)
        self.password = ""
        self.refresh()

    def _changed(self, *_):
        self.len_lbl.setText(str(self.slider.value()))
        if not any(self.checks[k].isChecked() for k in ("gen_lower", "gen_upper", "gen_digits", "gen_symbols")):
            self.checks["gen_lower"].setChecked(True)      # almeno un gruppo di caratteri
            return
        self.s["gen_length"] = self.slider.value()
        for k, c in self.checks.items():
            self.s[k] = c.isChecked()
        self.s.save()
        self.refresh()

    def refresh(self):
        c = self.checks
        self.password = generate(self.slider.value(), c["gen_lower"].isChecked(), c["gen_upper"].isChecked(),
                                 c["gen_digits"].isChecked(), c["gen_symbols"].isChecked(),
                                 c["gen_ambiguous"].isChecked())
        self.preview.setText(self.password)
        self.strength.set_password(self.password)


class BaseDialog(QDialog):
    def __init__(self, parent, title, width=460):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(width)
        self.setModal(True)
        self.setWindowIcon(icons.app_icon())
        if theme.GLASS:
            self.setAttribute(Qt.WA_TranslucentBackground)

    def showEvent(self, e):
        super().showEvent(e)
        theme.titlebar(self)
        theme.backdrop(self)
