import hashlib
import http.server
import os
import threading

import pytest

import updater
from updater import UpdateError

TAG = "v1.4.0"
NAME = "Cassaforte-Setup-1.4.0.exe"
URL = f"https://github.com/Cesa028/cassaforte/releases/download/{TAG}/{NAME}"
DIGEST = "sha256:" + "ab" * 32


def doc(**over):
    d = dict(tag_name=TAG, draft=False, prerelease=False, html_url="https://github.com/Cesa028/cassaforte/releases/tag/v1.4.0",
             assets=[dict(name=NAME, size=1000, digest=DIGEST, browser_download_url=URL)])
    d.update(over)
    return d


def test_parse_version():
    assert updater.parse_version("v1.2.3") == (1, 2, 3)
    assert updater.parse_version("1.10.0") > updater.parse_version("1.9.9")
    for bad in ("", "v1.2", "1.2.3.4", "1.2.x", "v1.2.3-beta", None):
        assert updater.parse_version(bad) is None


def test_newer_release_is_offered():
    u = updater.pick_update(doc(), "1.3.0")
    assert u.version == "1.4.0" and u.size == 1000 and u.sha256 == "ab" * 32 and u.url == URL


def test_same_older_draft_prerelease_are_ignored():
    assert updater.pick_update(doc(), "1.4.0") is None          # già aggiornato
    assert updater.pick_update(doc(), "2.0.0") is None          # mai tornare indietro
    assert updater.pick_update(doc(draft=True), "1.0.0") is None
    assert updater.pick_update(doc(prerelease=True), "1.0.0") is None


@pytest.mark.parametrize("asset", [
    dict(browser_download_url="https://evil.example/Cassaforte-Setup-1.4.0.exe"),                       # host diverso
    dict(browser_download_url="https://github.com/Altro/repo/releases/download/v1.4.0/" + NAME),         # repo diverso
    dict(browser_download_url="http://github.com/Cesa028/cassaforte/releases/download/v1.4.0/" + NAME),  # senza HTTPS
    dict(digest=""), dict(digest="sha256:xyz"), dict(digest="md5:" + "a" * 32),                         # senza impronta valida
    dict(size=0), dict(size="1000"), dict(size=10 ** 10),
])
def test_unverifiable_asset_is_rejected(asset):
    d = doc()
    d["assets"][0].update(asset)
    with pytest.raises(UpdateError):
        updater.pick_update(d, "1.3.0")


def test_missing_asset_or_bad_tag():
    with pytest.raises(UpdateError):
        updater.pick_update(doc(assets=[]), "1.3.0")
    with pytest.raises(UpdateError):
        updater.pick_update(doc(assets=[dict(name="altro.exe")]), "1.3.0")
    with pytest.raises(UpdateError):
        updater.pick_update(doc(tag_name="nightly"), "1.3.0")


def test_hosts_and_redirects():
    assert updater._host_ok("https://objects.githubusercontent.com/x")
    assert not updater._host_ok("http://github.com/x")
    assert not updater._host_ok("https://github.com.evil.example/x")
    assert not updater._host_ok("https://evil.example/github.com")
    with pytest.raises(UpdateError):
        updater._SafeRedirect().redirect_request(None, None, 302, "", {}, "https://evil.example/a.exe")


class _Server:
    def __init__(self, payload):
        outer = payload

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", str(len(outer)))
                self.end_headers()
                self.wfile.write(outer)

            def log_message(self, *a):
                pass

        self.srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}/{NAME}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()


def _update_for(payload, url, size=None, sha=None):
    return updater.Update("1.4.0", NAME, url, len(payload) if size is None else size,
                          sha or hashlib.sha256(payload).hexdigest(), "")


def test_download_verifies_and_saves(tmp_path):
    data = os.urandom(700_000)
    s = _Server(data)
    try:
        seen = []
        p = updater.download(_update_for(data, s.url), str(tmp_path), progress=lambda a, b: seen.append((a, b)), allow_http=True)
    finally:
        s.close()
    assert open(p, "rb").read() == data and seen[-1] == (len(data), len(data))
    assert os.listdir(tmp_path) == [NAME]                       # nessun .part rimasto


@pytest.mark.parametrize("what", ["altered", "short", "long"])
def test_download_rejects_bad_files(tmp_path, what):
    data = os.urandom(300_000)
    s = _Server(data)
    try:
        if what == "altered":
            u = _update_for(data, s.url, sha="0" * 64)
        elif what == "short":
            u = _update_for(data, s.url, size=len(data) + 5)
        else:
            u = _update_for(data, s.url, size=len(data) - 5)
        with pytest.raises(UpdateError):
            updater.download(u, str(tmp_path), allow_http=True)
    finally:
        s.close()
    assert os.listdir(tmp_path) == []                            # niente file da installare


def test_download_can_be_cancelled(tmp_path):
    data = os.urandom(900_000)
    s = _Server(data)
    try:
        with pytest.raises(updater.Cancelled):
            updater.download(_update_for(data, s.url), str(tmp_path), cancelled=lambda: True, allow_http=True)
    finally:
        s.close()
    assert os.listdir(tmp_path) == []


def test_launch_refuses_unexpected_files(tmp_path):
    f = tmp_path / "calc.exe"
    f.write_bytes(b"x")
    with pytest.raises(UpdateError):
        updater.launch_installer(str(f), str(tmp_path))
    with pytest.raises(UpdateError):
        updater.launch_installer(str(tmp_path / NAME), str(tmp_path))        # non esiste


def test_can_write(tmp_path):
    assert updater.can_write(str(tmp_path)) and not updater.can_write(None)
    assert not updater.can_write(str(tmp_path / "manca"))
