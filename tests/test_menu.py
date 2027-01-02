"""Menu sadelestirme (#185): az gorulen sayfalar menude yok, eski adresler kirilmiyor."""
from fastapi.testclient import TestClient

from web import core
from web.app import app


def test_low_traffic_pages_left_the_menu():
    c = TestClient(app)
    page = c.get("/about").text
    nav = page.split('<nav class="nav">', 1)[1].split("</nav>", 1)[0]
    assert "/rankings" in nav and "/trends" not in nav and "/tier-list" not in nav
    sitemap = c.get("/sitemap.xml").text
    assert "/tier-list<" not in sitemap and "/nba/simulations<" not in sitemap


def test_trends_stays_in_the_menu_for_pro(monkeypatch):
    monkeypatch.setattr(core, "is_pro", lambda user: True)
    nav = TestClient(app).get("/about").text.split('<nav class="nav">', 1)[1].split("</nav>", 1)[0]
    assert "/trends" in nav


def test_removed_simulation_list_redirects():
    r = TestClient(app).get("/nba/simulations", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "/nba/forecast"
