"""Tema: yeni "Program" temasi herkese varsayilan; isteyen tek dugmeyle eski koyu temaya doner."""
import os

os.environ.setdefault("SKIP_WARMUP", "1")

from fastapi.testclient import TestClient

from web.app import app

HEAD = {"Origin": "http://testserver"}


def test_new_theme_is_default():
    page = TestClient(app).get("/injuries").text
    assert 'class="th-print"' in page and "theme-print.css" in page and "Switch to classic theme" in page


def test_switch_to_classic_and_back():
    c = TestClient(app)
    r = c.post("/theme", data={"next": "/injuries?x=1"}, headers=HEAD, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/injuries?x=1"
    assert "hl_theme=classic" in r.headers["set-cookie"]
    c.cookies.set("hl_theme", "classic")
    page = c.get("/injuries").text
    assert "th-print" not in page and "theme-print.css" not in page and "Switch to new theme" in page
    r = c.post("/theme", data={"next": "/"}, headers=HEAD, follow_redirects=False)
    assert "hl_theme=" in r.headers["set-cookie"] and "classic" not in r.headers["set-cookie"]


def test_theme_redirect_stays_on_site():
    r = TestClient(app).post("/theme", data={"next": "//evil.com"}, headers=HEAD, follow_redirects=False)
    assert r.headers["location"] == "/"
