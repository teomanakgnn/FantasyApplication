"""Deneme temasi ("Program"): yalnizca yonetici gorur ve acip kapatabilir."""
import os

os.environ.setdefault("SKIP_WARMUP", "1")

from fastapi.testclient import TestClient

import config
import web.core as core
from web.app import app
from web.routes import account

HEAD = {"Origin": "http://testserver"}


def test_visitors_never_get_the_theme():
    c = TestClient(app)
    c.cookies.set("hl_theme", "print")
    page = c.get("/injuries").text
    assert "th-print" not in page and "theme-print.css" not in page and "theme-switch" not in page
    assert c.post("/admin/theme", data={"next": "/"}, headers=HEAD, follow_redirects=False).status_code == 404


def test_admin_switches_theme(monkeypatch):
    admin = {"id": 1, "username": next(iter(config.ADMIN_USERNAMES)), "email": "a@b.c", "invite_code": "x"}
    monkeypatch.setattr(core, "current_user", lambda request: admin)
    monkeypatch.setattr(account, "current_user", lambda request: admin)
    monkeypatch.setattr(core, "_streaks", lambda user: {})
    c = TestClient(app)
    page = c.get("/injuries").text
    assert "theme-switch" in page and "th-print" not in page
    r = c.post("/admin/theme", data={"next": "/injuries?x=1"}, headers=HEAD, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/injuries?x=1"
    c.cookies.set("hl_theme", "print")
    page = c.get("/injuries").text
    assert 'class="th-print"' in page and "theme-print.css" in page and "Classic theme" in page
    r = c.post("/admin/theme", data={"next": "//evil.com"}, headers=HEAD, follow_redirects=False)
    assert r.headers["location"] == "/"
