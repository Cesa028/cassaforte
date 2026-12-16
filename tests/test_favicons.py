import pytest

import favicons
from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QColor, QImage


def png(w, h):
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(QColor("#336699"))
    ba = QByteArray()
    b = QBuffer(ba)
    b.open(QIODevice.WriteOnly)
    img.save(b, "PNG")
    return bytes(ba)


def test_host_key():
    assert favicons.host_key("https://www.Google.com/search?q=1") == "google.com"
    assert favicons.host_key("github.com") == "github.com"
    for bad in ("", None, "javascript:alert(1)", "file:///C:/x", "https://"):
        assert favicons.host_key(bad) is None


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "192.168.1.1", "10.0.0.5", "169.254.169.254", "[::1]", "0.0.0.0"])
def test_private_and_local_hosts_are_refused(host):
    assert not favicons.is_public_host(host.strip("[]"))
    assert favicons.fetch(host.strip("[]")) is None


def test_redirect_to_private_host_is_refused():
    with pytest.raises(Exception):
        favicons._Redirect().redirect_request(None, None, 302, "", {}, "https://127.0.0.1/favicon.ico")
    with pytest.raises(Exception):
        favicons._Redirect().redirect_request(None, None, 302, "", {}, "http://example.com/favicon.ico")   # senza HTTPS


def test_find_icon_urls():
    html = ('<link rel="stylesheet" href="/a.css"><link rel="icon" href="/small.png" sizes="16x16">'
            "<link rel='shortcut icon' href='//cdn.example.com/f.ico'><link rel=\"apple-touch-icon\" href=\"/t.png\" sizes=\"180x180\">"
            '<link rel="icon" href="/v.svg"><link rel="icon" href="data:image/png;base64,AAAA">')
    urls = favicons.find_icon_urls(html, "https://example.com/")
    assert urls[0] == "https://example.com/t.png"                         # apple-touch-icon per prima
    assert "https://cdn.example.com/f.ico" in urls and "https://example.com/small.png" in urls
    assert not any(u.endswith(".svg") or u.startswith("data:") or u.endswith(".css") for u in urls)


def test_to_png_validates_and_resizes():
    out = favicons.to_png(png(256, 256))
    img = QImage()
    assert img.loadFromData(out) and img.width() == 64 and img.height() == 64
    assert favicons.to_png(b"<html>non e' un'immagine</html>") is None
    assert favicons.to_png(png(8, 8)) is None                              # troppo piccola per essere un'icona
    assert favicons.to_png(b"") is None
