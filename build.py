"""
Build di Cassaforte.

    python build.py              -> dist/Cassaforte-Setup-<versione>.exe  (installer)

Richiede: pip install pyinstaller PySide6 cryptography winrt-runtime winrt-Windows.Security.Credentials winrt-Windows.Storage.Streams winrt-Windows.Foundation winrt-Windows.Foundation.Collections  ·  Inno Setup 6
"""
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("CASSAFORTE_HOME", str(HERE / "build" / "_home"))

from PySide6.QtCore import QBuffer, QByteArray  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

import icons  # noqa: E402
from common import APP_VERSION  # noqa: E402

BUILD = HERE / "build"
DIST = HERE / "dist"
PYI = BUILD / "pyi"          # l'exe compilato va qui: dist\Cassaforte può essere in uso e non va toccato
SOURCES = ("Cassaforte.pyw", "ui.py", "common.py", "widgets.py", "dialogs.py", "theme.py", "icons.py", "vault.py",
           "merge.py", "generator.py", "updater.py", "favicons.py", "passkey.py", "transfer.py",
           "transfer_ui.py", "discovery.py", "build.py", "LICENSE.txt", "README.md", "SECURITY.md")


def make_icon(path: Path):
    QGuiApplication.instance() or QGuiApplication([])
    pngs = []
    for s in (256, 128, 64, 48, 32, 24, 16):
        buf = QByteArray()
        b = QBuffer(buf)
        b.open(QBuffer.WriteOnly)
        icons.app_icon_pixmap(s).toImage().save(b, "PNG")
        pngs.append((s, bytes(buf)))
    head = struct.pack("<HHH", 0, 1, len(pngs))
    offset = 6 + 16 * len(pngs)
    entries, data = b"", b""
    for s, png in pngs:
        entries += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(png), offset + len(data))
        data += png
    path.write_bytes(head + entries + data)


def make_version_file(path: Path):
    v = tuple(([int(x) for x in APP_VERSION.split(".")] + [0, 0, 0])[:4])
    path.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={v}, prodvers={v}, mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('041004B0', [
      StringStruct('CompanyName', 'Cesa028'),
      StringStruct('FileDescription', 'Cassaforte - gestore di password'),
      StringStruct('FileVersion', '{APP_VERSION}'),
      StringStruct('InternalName', 'Cassaforte'),
      StringStruct('LegalCopyright', '© 2026 Cesa028 — MIT License'),
      StringStruct('OriginalFilename', 'Cassaforte.exe'),
      StringStruct('ProductName', 'Cassaforte'),
      StringStruct('ProductVersion', '{APP_VERSION}')])]),
    VarFileInfo([VarStruct('Translation', [0x0410, 1200])])
  ]
)
""", encoding="utf-8")


def find_iscc():
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
        if base and (p := Path(base) / "Inno Setup 6" / "ISCC.exe").is_file():
            return str(p)
    return shutil.which("ISCC")


def pyinstaller(ico: Path, ver: Path):
    args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--onedir",
            "--name", "Cassaforte", "--icon", str(ico), "--version-file", str(ver), "--paths", str(HERE),
            "--distpath", str(PYI), "--workpath", str(BUILD / "work"), "--specpath", str(BUILD),
            "--collect-all", "winrt", "--hidden-import", "winrt.windows.security.credentials",
            "--hidden-import", "winrt.windows.storage.streams", "--hidden-import", "winrt.windows.foundation",
            "--hidden-import", "winrt.windows.foundation.collections"]
    for m in ("tkinter", "unittest", "pydoc", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtPdf", "PySide6.QtOpenGL",
              "PySide6.QtWebEngineCore", "PySide6.QtMultimedia", "PySide6.Qt3DCore", "PySide6.QtNetwork"):
        args += ["--exclude-module", m]
    subprocess.run(args + [str(HERE / "Cassaforte.pyw")], check=True)


def prune_qt(folder: Path):
    """Toglie i decodificatori di immagini che l'app non usa (PDF, TIFF, WebP...; SVG resta, serve alle icone dell’interfaccia): meno superficie d'attacco."""
    for name in ("qpdf", "qtiff", "qwebp", "qtga", "qicns", "qwbmp"):
        for f in folder.rglob(f"imageformats/{name}.dll"):
            f.unlink()
    for f in folder.rglob("Qt6Pdf.dll"):
        f.unlink()


def main():
    iscc = find_iscc()
    if not iscc:
        sys.exit("Inno Setup 6 non trovato: winget install JRSoftware.InnoSetup")
    BUILD.mkdir(exist_ok=True)
    ico, ver = BUILD / "icon.ico", BUILD / "version.txt"
    make_icon(ico)
    make_version_file(ver)
    pyinstaller(ico, ver)
    prune_qt(PYI / "Cassaforte")
    pkg = BUILD / "package"
    shutil.rmtree(pkg, ignore_errors=True)
    shutil.copytree(PYI / "Cassaforte", pkg)
    shutil.copy2(HERE / "LICENSE.txt", pkg / "LICENSE.txt")
    shutil.copytree(HERE / "licenses", pkg / "licenses")
    # sorgente dell'app: permette di ricompilarla con un'altra versione di Qt (LGPL v3, sez. 4)
    src = pkg / "source"
    (src / "installer").mkdir(parents=True)
    for name in SOURCES:
        if (HERE / name).is_file():
            shutil.copy2(HERE / name, src / name)
    for p in (HERE / "installer").iterdir():
        shutil.copy2(p, src / "installer" / p.name)
    shutil.copytree(HERE / "licenses", src / "licenses")
    shutil.copytree(HERE / "docs", src / "docs")
    subprocess.run([iscc, f"/DAppVersion={APP_VERSION}", f"/DSrcDir={pkg}", "/Qp",
                    str(HERE / "installer" / "Cassaforte.iss")], check=True)
    setup = DIST / f"Cassaforte-Setup-{APP_VERSION}.exe"
    print(f"\nFatto: {setup}  ({setup.stat().st_size / 1_048_576:.0f} MB)")


if __name__ == "__main__":
    main()
