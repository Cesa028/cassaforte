"""Cassaforte - design token e temi (scuro / chiaro).

Tutti i colori, i raggi, le spaziature e le durate dell'interfaccia vivono qui.
Gli altri moduli leggono sempre `P.<nome>` al momento del disegno: `apply("dark"|"light"|"system")`
aggiorna `P` sul posto, il cambio di tema è immediato (nessun riavvio).
"""
from __future__ import annotations

import ctypes
import os
from types import SimpleNamespace

from PySide6.QtGui import QColor, QGuiApplication, QPalette
from PySide6.QtCore import Qt

R_XS, R_SM, R_MD, R_LG, R_XL = 6, 8, 10, 12, 18        # raggi (px)
SP_1, SP_2, SP_3, SP_4, SP_5, SP_6 = 4, 8, 12, 16, 20, 24   # spaziature su griglia da 4 px
DUR_FAST, DUR_BASE, DUR_SLOW = 120, 220, 320           # animazioni (ms)
FONT_FAMILY = "'Segoe UI Variable Text', 'Segoe UI'"
MONO_FAMILY = "'Cascadia Mono', Consolas"
FS_BASE, FS_SMALL, FS_H2, FS_H1 = 10, 8.5, 11, 13.5    # corpi in pt

THEMES = ("system", "dark", "light")
THEME_LABELS = {"system": "Come il sistema", "dark": "Scuro", "light": "Chiaro"}

DARK = dict(
    dark=True,
    bg="#1c1c1e", col="#232326", side="#2b2b2e", surf="#2c2c2e", surf2="#3a3a3c", surf3="#48484a",
    border="#3a3a3c", border_hover="#545458", border_strong="#636366",
    text="#f5f5f7", text2="#d1d1d6", muted="#a0a0a8", dim="#7c7c82",
    accent="#0a84ff", accent2="#0a84ff",
    btn1="#0a72e8", btn2="#0a72e8", btn_hi1="#2b87f0", btn_hi2="#2b87f0", control="#8e8e93",
    on_accent="#ffffff", accent_text="#64b0ff",
    ok="#30d158", err="#ff453a", warn="#ff9f0a",
    field="#2c2c2e", pressed="#2f2f31",
    sel="#1d3a5f", sel_card="#1d3a5f",
    accent_soft="rgba(10,132,255,0.20)", accent_soft2="rgba(10,132,255,0.26)",
    warn_bg="rgba(255,159,10,0.10)", warn_bd="rgba(255,159,10,0.30)",
    info_bg="rgba(10,132,255,0.10)", info_bd="rgba(10,132,255,0.30)", info_text="#9ccbff",
    danger_bg="#3b1f21", danger_bd="#6b2b2e", danger_text="#ff8a82", danger_hover="#4a2427",
    check_disabled="#1d4a7f", slider_off="#48484a", handle_hover="#ffffff", handle_off="#636366",
    scroll="#48484a", scroll_hover="#636366",
    overlay="rgba(28,28,30,215)",
    toast_bg="#3a3a3c", toast_border="#545458",
    titlebar=0x001E1C1C,
)

LIGHT = dict(
    dark=False,
    bg="#f5f5f7", col="#ffffff", side="#ececf1", surf="#ffffff", surf2="#f2f2f7", surf3="#e5e5ea",
    border="#e0e0e5", border_hover="#c7c7cc", border_strong="#aeaeb2",
    text="#1d1d1f", text2="#3a3a3c", muted="#68686e", dim="#8a8a90",
    accent="#0071e3", accent2="#0071e3",
    btn1="#0071e3", btn2="#0071e3", btn_hi1="#0a7cf0", btn_hi2="#0a7cf0", control="#8e8e93",
    on_accent="#ffffff", accent_text="#0066cc",
    ok="#1f7a3a", err="#d70015", warn="#b25000",
    field="#ffffff", pressed="#dcdce2",
    sel="#dbe9fb", sel_card="#e8f1fd",
    accent_soft="rgba(0,113,227,0.12)", accent_soft2="rgba(0,113,227,0.16)",
    warn_bg="rgba(178,80,0,0.10)", warn_bd="rgba(178,80,0,0.35)",
    info_bg="rgba(0,113,227,0.07)", info_bd="rgba(0,113,227,0.28)", info_text="#0058b0",
    danger_bg="#fff0f0", danger_bd="#f5b8b8", danger_text="#c4001a", danger_hover="#ffe1e1",
    check_disabled="#a9cdf5", slider_off="#d1d1d6", handle_hover="#ffffff", handle_off="#aeaeb2",
    scroll="#c7c7cc", scroll_hover="#aeaeb2",
    overlay="rgba(245,245,247,225)",
    toast_bg="#ffffff", toast_border="#d1d1d6",
    titlebar=0x00F7F5F5,
)

# Palette corrente (aggiornata sul posto da apply())
P = SimpleNamespace(name="dark", **DARK)


def system_is_dark() -> bool:
    try:
        return QGuiApplication.styleHints().colorScheme() != Qt.ColorScheme.Light
    except Exception:
        return True


def resolve(pref: str) -> str:
    if pref == "system" or pref not in ("dark", "light"):
        return "dark" if system_is_dark() else "light"
    return pref


def apply(pref: str) -> str:
    """Imposta la palette corrente. Ritorna il nome effettivo ('dark' | 'light')."""
    name = resolve(pref)
    for k, v in (DARK if name == "dark" else LIGHT).items():
        setattr(P, k, v)
    P.name = name
    return name


def qcolor(spec) -> QColor:
    """QColor da '#rrggbb' oppure 'rgba(r,g,b,a)' (a 0-1 oppure 0-255)."""
    if isinstance(spec, QColor):
        return QColor(spec)
    s = str(spec)
    if s.startswith("rgba"):
        r, g, b, a = [x.strip() for x in s[s.index("(") + 1:s.index(")")].split(",")]
        af = float(a)
        return QColor(int(r), int(g), int(b), int(round(af * 255)) if af <= 1 else int(af))
    return QColor(s)


def app_palette() -> QPalette:
    pal = QPalette()
    for role, key in ((QPalette.Window, "bg"), (QPalette.Base, "field"), (QPalette.AlternateBase, "surf2"),
                      (QPalette.Button, "surf2"), (QPalette.ToolTipBase, "surf2"), (QPalette.WindowText, "text"),
                      (QPalette.Text, "text"), (QPalette.ButtonText, "text"), (QPalette.ToolTipText, "text"),
                      (QPalette.Highlight, "accent"), (QPalette.HighlightedText, "on_accent"),
                      (QPalette.PlaceholderText, "dim"), (QPalette.Link, "accent_text")):
        pal.setColor(role, qcolor(getattr(P, key)))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, qcolor(P.dim))
    return pal


def titlebar(widget):
    """Barra del titolo di Windows allineata al tema (immersive dark mode + colore didascalia)."""
    if os.name != "nt":
        return
    try:
        hwnd = int(widget.winId())
        dwm = ctypes.windll.dwmapi
        dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(ctypes.c_int(1 if P.dark else 0)), 4)
        dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(ctypes.c_int(P.titlebar)), 4)  # Win11
        dwm.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(ctypes.c_int(0x00E6E9EF if P.dark else 0x002E1F1A)), 4)
    except Exception:
        pass


# --------------------------------------------------------------------------- #
# Foglio di stile
# --------------------------------------------------------------------------- #
def stylesheet(asset_dir: str) -> str:
    return f"""
* {{ font-family: {FONT_FAMILY}; font-size: {FS_BASE}pt; color: {P.text}; }}
QMainWindow, QDialog {{ background: {P.bg}; }}
QWidget#panel {{ background: {P.surf}; }}
QWidget#header {{ background: {P.bg}; border-bottom: 1px solid {P.border}; }}
QWidget#footer {{ background: {P.surf}; border-top: 1px solid {P.border}; }}
QLabel#h1 {{ font-size: {FS_H1}pt; font-weight: 600; }}
QLabel#h2 {{ font-size: {FS_H2}pt; font-weight: 600; }}
QLabel#muted {{ color: {P.muted}; }}
QLabel#small {{ color: {P.muted}; font-size: {FS_SMALL}pt; }}
QLabel#value {{ color: {P.text}; font-weight: 600; background: {P.surf3}; border-radius: {R_XS}px; padding: 1px 7px; }}
QLabel#version {{ color: {P.muted}; font-size: {FS_SMALL}pt; }}
QLabel#warn {{ color: {P.warn}; background: {P.warn_bg}; border: 1px solid {P.warn_bd};
               border-radius: {R_MD}px; padding: 8px 10px; font-size: 9pt; }}
QLabel#info {{ color: {P.info_text}; background: {P.info_bg}; border: 1px solid {P.info_bd};
               border-radius: {R_MD}px; padding: 8px 10px; font-size: 9pt; }}
QPushButton {{ background: {P.surf2}; border: 1px solid {P.border}; border-radius: {R_MD}px; padding: 7px 12px; }}
QPushButton:hover {{ background: {P.surf3}; border-color: {P.border_hover}; }}
QPushButton:pressed {{ background: {P.pressed}; }}
QPushButton:focus {{ border: 1px solid {P.accent}; }}
QPushButton:disabled {{ color: {P.dim}; background: {P.surf}; border-color: {P.border}; }}
QPushButton#primary {{ background: {P.btn1};
    border: 2px solid transparent; font-weight: 600; font-size: 10.5pt; padding: 8px 24px; color: {P.on_accent}; }}
QPushButton#primary:hover {{ background: {P.btn_hi1}; }}
QPushButton#primary:focus {{ border: 2px solid {P.text}; }}
QPushButton#primary:disabled {{ background: {P.surf3}; color: {P.dim}; border: 2px solid transparent; }}
QPushButton#danger {{ background: {P.danger_bg}; border: 2px solid {P.danger_bd}; color: {P.danger_text}; font-weight: 600;
    font-size: 10.5pt; padding: 8px 24px; }}
QPushButton#danger:hover {{ background: {P.danger_hover}; }}
QPushButton#danger:focus {{ border: 2px solid {P.danger_text}; }}
QPushButton#ghost {{ background: transparent; border: 1px solid transparent; padding: 6px 9px; border-radius: {R_SM}px; color: {P.text2}; }}
QPushButton#ghost:hover {{ background: {P.surf3}; border-color: {P.border}; }}
QPushButton#ghost:focus {{ border: 1px solid {P.accent}; }}
QPushButton#chip {{ padding: 8px 0px; font-weight: 600; border-radius: {R_MD}px; background: {P.surf2}; }}
QPushButton#chip:hover {{ border-color: {P.border_strong}; }}
QPushButton#chip:checked {{ background: {P.accent_soft}; border: 1px solid {P.accent}; color: {P.text}; }}
QPushButton#chip:checked:focus, QPushButton#mini:checked:focus {{ border: 2px solid {P.text}; }}
QPushButton#mini {{ padding: 4px 9px; font-size: {FS_SMALL}pt; border-radius: 6px; }}
QPushButton#mini:checked {{ background: {P.accent_soft2}; border: 1px solid {P.accent}; color: {P.text}; }}
QPushButton#section {{ background: transparent; border: 1px solid transparent; text-align: left; padding: 6px 2px; color: {P.muted};
    font-size: {FS_SMALL}pt; font-weight: 700; }}
QPushButton#section:hover {{ color: {P.text}; background: transparent; border-color: transparent; }}
QPushButton#section:focus {{ border: 1px solid {P.accent}; }}
QPushButton#swatch {{ border-radius: 6px; padding: 0; min-width: 26px; max-width: 26px; min-height: 26px; max-height: 26px; }}
QPushButton#swatch:focus {{ border: 2px solid {P.accent}; }}
QLineEdit, QSpinBox, QComboBox {{ background: {P.field}; border: 1px solid {P.border}; border-radius: {R_SM}px; padding: 6px 9px;
    selection-background-color: {P.accent}; selection-color: {P.on_accent}; }}
QLineEdit:hover, QSpinBox:hover, QComboBox:hover {{ border-color: {P.border_hover}; }}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{ border-color: {P.accent}; }}
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled {{ color: {P.dim}; background: {P.surf}; }}
QLineEdit#search {{ padding-left: 30px; border-radius: {R_MD}px; }}
QComboBox {{ combobox-popup: 0; }}   /* popup a lista, senza le frecce di scorrimento agli estremi */
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ image: url({asset_dir}/chev.svg); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {P.surf2}; border: 1px solid {P.border}; selection-background-color: {P.sel};
    selection-color: {P.text}; outline: 0; padding: 4px; }}
QComboBox QAbstractItemView::item {{ min-height: 26px; padding: 0 6px; }}
QSpinBox::up-button, QSpinBox::down-button {{ width: 0px; border: none; }}
QCheckBox, QRadioButton {{ spacing: 9px; }}
QCheckBox:disabled, QRadioButton:disabled, QLabel:disabled {{ color: {P.dim}; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: {R_XS}px; border: 1px solid {P.control}; background: {P.field}; }}
QCheckBox::indicator:hover {{ border-color: {P.accent}; }}
QCheckBox::indicator:focus {{ border: 2px solid {P.accent}; }}
QCheckBox::indicator:checked {{ background: {P.accent}; border-color: {P.accent}; image: url({asset_dir}/check.svg); }}
QCheckBox::indicator:checked:disabled {{ background: {P.check_disabled}; border-color: {P.check_disabled}; }}
QSlider::groove:horizontal {{ height: 4px; background: {P.surf3}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {P.accent}, stop:1 {P.accent2}); border-radius: 2px; }}
QSlider::sub-page:horizontal:disabled {{ background: {P.slider_off}; }}
QSlider::handle:horizontal {{ background: {P.surf}; border: 2px solid {P.accent}; width: 10px; height: 10px; margin: -5px 0; border-radius: 7px; }}
QSlider::handle:horizontal:hover {{ background: {P.handle_hover}; }}
QSlider::handle:horizontal:focus {{ background: {P.accent}; border-color: {P.text}; }}
QSlider::handle:horizontal:disabled {{ background: {P.handle_off}; border-color: {P.handle_off}; }}
QProgressBar {{ background: {P.surf3}; border: none; border-radius: 3px; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ border-radius: 3px; background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {P.accent}, stop:1 {P.accent2}); }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {P.scroll}; border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {P.scroll_hover}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QScrollBar:horizontal {{ height: 0px; }}
QToolTip {{ background: {P.surf2}; color: {P.text}; border: 1px solid {P.border}; padding: 6px 8px; border-radius: 6px; }}
QMenu {{ background: {P.surf2}; border: 1px solid {P.border}; padding: 5px; }}
QMenu::item {{ padding: 7px 26px 7px 10px; border-radius: {R_XS}px; }}
QMenu::item:selected {{ background: {P.sel}; }}
QMenu::item:disabled {{ color: {P.dim}; }}
QMenu::separator {{ height: 1px; background: {P.border}; margin: 4px 8px; }}
QMenu::icon {{ padding-left: 8px; }}
QListWidget {{ background: transparent; border: none; outline: 0; }}
QSplitter::handle {{ background: {P.border}; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QFrame#sep {{ background: {P.border}; max-height: 1px; min-height: 1px; border: none; }}
QFrame#card {{ background: {P.surf}; border: 1px solid {P.border}; border-radius: {R_LG}px; }}
QLabel#toast {{ background: {P.toast_bg}; border: 1px solid {P.toast_border}; border-radius: {R_LG}px;
                padding: 10px 16px; color: {P.text}; }}
QPlainTextEdit {{ background: {P.field}; border: 1px solid {P.border}; border-radius: {R_SM}px; padding: 6px 9px;
    selection-background-color: {P.accent}; selection-color: {P.on_accent}; }}
QPlainTextEdit:hover {{ border-color: {P.border_hover}; }}
QPlainTextEdit:focus {{ border-color: {P.accent}; }}
QPushButton#nav {{ background: transparent; border: 1px solid transparent; border-radius: {R_MD}px; padding: 0; text-align: left; }}
QPushButton#nav:hover {{ background: {P.accent_soft}; }}
QPushButton#nav:checked {{ background: {P.accent}; border-color: transparent; }}
QPushButton#nav:focus {{ border: 1px solid {P.accent}; }}
QPushButton#linkbtn {{ background: transparent; border: 1px solid transparent; color: {P.accent_text}; padding: 4px 6px; }}
QPushButton#linkbtn:hover {{ text-decoration: underline; background: transparent; }}
QPushButton#linkbtn:focus {{ border: 1px solid {P.accent}; }}
QPushButton#dangerghost {{ background: transparent; border: 1px solid transparent; color: {P.danger_text}; padding: 6px 10px; border-radius: {R_SM}px; }}
QPushButton#dangerghost:hover {{ background: {P.danger_bg}; border-color: {P.danger_bd}; }}
QPushButton#dangerghost:focus {{ border: 1px solid {P.danger_text}; }}
QLabel#mono {{ font-family: {MONO_FAMILY}; font-size: 11pt; }}
QLabel#mono_used {{ font-family: {MONO_FAMILY}; font-size: 11pt; color: {P.dim}; text-decoration: line-through; }}
QLabel#err {{ color: {P.err}; }}
QLabel#ok {{ color: {P.ok}; }}
QListWidget#entries::item {{ border: none; }}
QWidget#sidebar {{ background: {P.side}; border-right: 1px solid {P.border}; }}
QWidget#listcol {{ background: {P.col}; border-right: 1px solid {P.border}; }}
QFrame#toastbox {{ background: {P.toast_bg}; border: 1px solid {P.toast_border}; border-radius: {R_LG}px; }}
QFrame#toastbox QLabel {{ background: transparent; }}
QToolButton {{ background: transparent; border: none; }}
"""


apply("dark")
