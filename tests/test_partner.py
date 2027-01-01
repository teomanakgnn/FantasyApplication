"""Ortak baglantilari: FantasyPros kodu, aciklama ve rel="sponsored" birlikte durmali; Pro uyeye cikmaz; tiklama sayimi."""
import re

import pytest
from fastapi.testclient import TestClient

from services import partners
from services.database import db
from web.app import app
from web.core import templates

TPL = templates.env.get_template("partials/partner.html")
FP = [k for k, v in partners.PLACES.items() if v[2] == "fantasypros"]
BROWSER = {"User-Agent": "Mozilla/5.0 (iPhone) Safari"}


@pytest.mark.parametrize("page", FP)
def test_fantasypros_card_is_tagged_and_disclosed(page):
    html = TPL.render(partner=page)
    href = re.search(r'href="(https://www\.fantasypros\.com/[^"]+)"', html).group(1)
    assert href.endswith("?partner=hooplife")
    assert 'rel="sponsored noopener"' in html and "Affiliate link" in html and "/privacy#affiliate" in html
    assert f'data-place="{page}"' in html
    assert "fantasypros" not in TPL.render(partner=page, pro=True).lower()
    assert "fantasypros" in TPL.render(partner=page, pro=True, site_admin=True).lower()


@pytest.mark.parametrize("page", ["grid", "82-0"])
def test_basketball_fans_link(page):
    html = TPL.render(partner=page)
    assert 'href="https://thebasketballfans.com/"' in html and "Affiliate" not in html


def test_click_is_counted_once_and_only_for_people(monkeypatch):
    rows = []
    monkeypatch.setattr(type(db), "available", property(lambda self: True))
    monkeypatch.setattr(db, "add_partner_click", lambda *a: rows.append(a))
    monkeypatch.setattr("services.game_boards._recent", {})
    assert partners.record("trade", "1.2.3.4", BROWSER["User-Agent"])
    assert not partners.record("trade", "1.2.3.4", BROWSER["User-Agent"])     # cift tiklama
    assert not partners.record("trade", "1.2.3.5", "Googlebot/2.1")
    assert not partners.record("nope", "1.2.3.6", BROWSER["User-Agent"])
    assert [(r[3], r[4], r[5]) for r in rows] == [("mobile", "fantasypros", "trade")]
    assert "1.2.3.4" not in str(rows)


def test_click_route_skips_admin_browser(monkeypatch):
    seen = []
    monkeypatch.setattr(partners, "record", lambda *a: seen.append(a[0]))
    c = TestClient(app)
    assert c.post("/api/out?at=game", headers=BROWSER).status_code == 204
    c.cookies.set("hl_me", "1")
    c.post("/api/out?at=game", headers=BROWSER)
    assert seen == ["game"]


def test_report_rates(monkeypatch):
    monkeypatch.setattr(db, "partner_report", lambda *a: {"places": [{"place": "trade", "clicks": 3, "people": 2}], "daily": [], "countries": [], "totals": {"fantasypros": 2},
                                                          "seen": {"trade": 40, "game": 90}})
    r = partners.report(7)
    first = r["groups"][0]["rows"][0]
    assert (first["label"], first["people"], first["rate"]) == ("Trade analyzer", 2, 5.0)
    html = templates.env.get_template("admin_partners.html").blocks["content"]
    assert html and (r["groups"][0]["clicks"], r["groups"][0]["people"]) == (3, 2)


def test_career_card_only_in_us_and_canada(monkeypatch):
    """Oyun surerken degil: kart <template> icinde bekler, career.js yalnizca kariyer bitince koyar."""
    monkeypatch.setattr("web.routes.games._career_teams", lambda: [{"abbr": str(i)} for i in range(30)])
    c = TestClient(app)
    for iso, shown in (("US", True), ("CA", True), ("TR", False), ("", False)):
        monkeypatch.setattr("services.visits.country", lambda ip: (iso, iso))
        html = c.get("/career", headers=BROWSER).text
        assert ('<template id="cr-partner">' in html) is shown, iso
        assert html.count("data-pcard>") == int(shown)
