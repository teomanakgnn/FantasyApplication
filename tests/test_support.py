"""Destek (bahsis): odeme hesabi baglanmadan sitede gorunmez; tutar dugmesi yalnizca o tutari acan baglanti varsa cikar."""
from fastapi.testclient import TestClient

import config
from web.app import app
from web.core import templates

URL = "https://buymeacoffee.com/ornek"


def test_hidden_until_payment_account_is_connected(monkeypatch):
    monkeypatch.setattr(config, "BUYMEACOFFEE_URL", "")
    monkeypatch.setitem(templates.env.globals, "coffee_url", "")
    c = TestClient(app, follow_redirects=False)
    assert c.get("/support").status_code in (302, 303, 307)
    assert "/support" not in c.get("/about").text
    monkeypatch.setattr("web.core.is_admin", lambda u: True)
    assert "only you can see this" in c.get("/support").text


def test_one_button_without_amount_links_and_four_with(monkeypatch):
    monkeypatch.setattr(config, "BUYMEACOFFEE_URL", URL)
    monkeypatch.setitem(templates.env.globals, "coffee_url", URL)
    monkeypatch.setitem(templates.env.globals, "support_links", [])
    html = TestClient(app).get("/support").text
    assert f'class="sup-one" href="{URL}"' in html and "sup-amt" not in html
    monkeypatch.setitem(templates.env.globals, "support_links", [(n, f"{URL}/e/{n}") for n in ("1", "2", "5", "10")])
    html = TestClient(app).get("/support").text
    assert html.count('class="sup-amt"') == 4 and f'href="{URL}/e/10"' in html and "sup-one" not in html
