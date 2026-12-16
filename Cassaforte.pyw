"""Cassaforte - gestore di password cifrato e locale. Avvio dell'applicazione."""
import ctypes
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtCore import QLockFile
from PySide6.QtWidgets import QApplication, QMessageBox

import common
import icons


def main():
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Cesa028.Cassaforte")
    except Exception:
        pass
    app = QApplication(sys.argv)
    app.setApplicationName(common.APP_NAME)
    app.setApplicationVersion(common.APP_VERSION)
    app.setOrganizationName(common.APP_AUTHOR)
    app.setWindowIcon(icons.app_icon())

    def hook(t, v, tb):
        common.log.error("eccezione non gestita\n%s", "".join(traceback.format_exception(t, v, tb)))
        QMessageBox.critical(None, common.APP_NAME, "Si è verificato un errore imprevisto.\n\n"
                             f"I dettagli sono salvati in:\n{common.LOG_PATH}")
    sys.excepthook = hook

    lock = QLockFile(os.path.join(common.APPDATA, "cassaforte.lock"))
    if not lock.tryLock(100):
        QMessageBox.information(None, common.APP_NAME, "Cassaforte è già aperta.\n"
                                "Cerca la sua finestra nella barra delle applicazioni.")
        return 0

    from ui import Window
    from vault import Vault
    win = Window(app, common.Settings(), Vault(common.VAULT_PATH))
    win.show()
    code = app.exec()
    lock.unlock()
    return code


if __name__ == "__main__":
    sys.exit(main())
