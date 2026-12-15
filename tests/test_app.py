"""Page web de l'application (sans robot)."""

import threading

import pytest

pytest.importorskip("reachy_mini")
from fastapi.testclient import TestClient  # noqa: E402

from reachy_conteur import main, parser  # noqa: E402


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("REACHY_CONTEUR_HOME", str(tmp_path))
    return main.ReachyConteur()


def test_upload_book(app, book, monkeypatch, tmp_path):
    web = TestClient(app.settings_app, base_url="http://localhost:8042")
    assert web.get("/").status_code == 200 and web.get("/static/main.js").status_code == 200
    assert web.get("/api/status").json()["book"] is False
    assert web.post("/api/book", content=b"pas un pdf").status_code == 400
    monkeypatch.setattr(parser, "parse_pdf", lambda path: book)
    r = web.post("/api/book", content=b"%PDF-1.7 ...")
    assert r.status_code == 200 and r.json()["chapters"] == 4
    assert web.get("/api/status").json()["book"] is True
    assert [p.name for p in tmp_path.iterdir()] == ["livre.json"]  # le PDF n'est pas conservé


def test_say_before_and_after_ready(app):
    web = TestClient(app.settings_app, base_url="http://localhost:8042")
    assert web.post("/api/say", json={"text": "oui"}).status_code == 409

    class Mic:
        def record_utterance(self, *a, should_stop=None, **k):
            assert not should_stop()

    app.listener = main.AppListener(Mic(), lambda audio: "", {}, threading.Event())
    assert app.listener.next() is None
    assert web.post("/api/say", json={"text": "on arrive au lac"}).status_code == 200
    assert app.listener.next() == "on arrive au lac" and app.listener.last_was_typed


def test_official_download(app, book, monkeypatch):
    from reachy_conteur import fetch

    web = TestClient(app.settings_app, base_url="http://localhost:8042")
    monkeypatch.setattr(parser, "parse_pdf", lambda path: book)
    monkeypatch.setattr(fetch, "download_book", lambda: b"%PDF-1.7")
    assert web.post("/api/book/official").json() == {"chapters": 4}

    def offline():
        raise RuntimeError("téléchargement impossible")

    monkeypatch.setattr(fetch, "download_book", offline)
    r = web.post("/api/book/official")
    assert r.status_code == 502 and "impossible" in r.json()["detail"]
