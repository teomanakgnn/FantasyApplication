"""Tema: yeni "Program" temasi herkese varsayilan; isteyen tek dugmeyle eski koyu temaya doner."""
import os

os.environ.setdefault("SKIP_WARMUP", "1")

from fastapi.testclient import TestClient

from web.app import app

HEAD = {"Origin": "http://testserver"}


def test_new_theme_is_default():
    page = TestClient(app).get("/injuries").text
    assert 'class="th-print"' in page and "theme-print.css" in page and 'id="theme-picker"' in page
    for name in ("Program", "Hardwood", "Riso", "Classic"):
        assert f"<b>{name}</b>" in page
    assert "<b>Motion</b>" not in page


def test_switch_to_classic_and_back():
    c = TestClient(app)
    r = c.post("/theme", data={"next": "/injuries?x=1"}, headers=HEAD, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/injuries?x=1"
    assert "hl_theme=classic" in r.headers["set-cookie"]
    c.cookies.set("hl_theme", "classic")
    page = c.get("/injuries").text
    assert "th-print" not in page and "theme-print.css" not in page and "Theme: Classic" in page
    r = c.post("/theme", data={"next": "/"}, headers=HEAD, follow_redirects=False)
    assert "hl_theme=" in r.headers["set-cookie"] and "classic" not in r.headers["set-cookie"]


def test_theme_redirect_stays_on_site():
    r = TestClient(app).post("/theme", data={"next": "//evil.com"}, headers=HEAD, follow_redirects=False)
    assert r.headers["location"] == "/"


def test_preview_themes_only_for_admin(monkeypatch):
    import config
    import web.core as core
    from web.routes import account
    c = TestClient(app)
    c.cookies.set("hl_theme", "motion")                       # ziyaretci cerezi elle koysa da Program gorur
    page = c.get("/injuries").text
    assert 'class="th-print"' in page and "theme-motion.css" not in page and "<b>Motion</b>" not in page
    assert c.post("/theme", data={"name": "motion", "next": "/"}, headers=HEAD, follow_redirects=False).status_code == 404
    for name in ("hardwood", "riso", "classic"):            # herkese acik temalar
        r = c.post("/theme", data={"name": name, "next": "/"}, headers=HEAD, follow_redirects=False)
        assert r.status_code == 303 and f"hl_theme={name}" in r.headers["set-cookie"]
        c.cookies.set("hl_theme", name)
        assert f"theme-{name}.css" in c.get("/injuries").text or name == "classic"
    c.cookies.set("hl_theme", "program")
    admin = {"id": 1, "username": next(iter(config.ADMIN_USERNAMES)), "email": "a@b.c", "invite_code": "x"}
    monkeypatch.setattr(core, "current_user", lambda request: admin)
    monkeypatch.setattr(account, "current_user", lambda request: admin)
    monkeypatch.setattr(core, "_streaks", lambda user: {})
    for name, css in (("riso", "theme-riso.css"), ("motion", "theme-motion.css"), ("hardwood", "theme-hardwood.css")):
        r = c.post("/theme", data={"name": name, "next": "/injuries"}, headers=HEAD, follow_redirects=False)
        assert r.status_code == 303 and f"hl_theme={name}" in r.headers["set-cookie"]
        c.cookies.set("hl_theme", name)
        page = c.get("/injuries").text
        assert f'class="th-{name}"' in page and css in page and "<b>Motion</b>" in page
