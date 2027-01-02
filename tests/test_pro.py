"""HoopLife Pro: Patreon uyeligi, gecmis bulmaca arsivi, kariyer gecmisi. Ag ve veritabani sahte."""
import hashlib
import hmac
import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import config
from services import archive, daily_player, patreon
from services.database import _public_user, db
from web.app import app

HEAD = {"Origin": "http://testserver"}
NOW = datetime(2027, 1, 10)


@pytest.fixture
def keys(monkeypatch):
    for k, v in {"PATREON_URL": "https://www.patreon.com/ornek", "PATREON_CLIENT_ID": "cid",
                 "PATREON_CLIENT_SECRET": "sec", "PATREON_WEBHOOK_SECRET": "hook"}.items():
        monkeypatch.setattr(config, k, v)


def login(monkeypatch, pro=False, **extra):
    user = {"id": 7, "username": "ali", "email": "a@b.co", "is_pro": pro, "plan_expires_at": None, "invite_code": "abc", **extra}
    monkeypatch.setattr("web.core._cached_user", lambda token: user)
    monkeypatch.setattr("web.core._note_lang", lambda *a: None)
    c = TestClient(app, follow_redirects=False)
    c.cookies.set("hl_session", "x")
    return c


# ---------------- sure hesabi ----------------

def test_paid_until():
    f = lambda **a: patreon.paid_until(a, NOW)
    assert f(currently_entitled_amount_cents=0, next_charge_date="2027-02-01T00:00:00+00:00") is None
    assert f(currently_entitled_amount_cents=None) is None
    assert f(currently_entitled_amount_cents=100, next_charge_date="2027-02-01T00:00:00.000+00:00") == datetime(2027, 2, 4)
    # Iptal: yeni odeme yok, odenmis ay sonuna kadar surer; cok eski odeme hak vermez
    assert f(currently_entitled_amount_cents=100, last_charge_date="2027-01-01T00:00:00Z") == datetime(2027, 2, 4)
    assert f(currently_entitled_amount_cents=100, last_charge_date="2026-10-01T00:00:00Z") is None


def test_patreon_time_is_separate_from_invite_time():
    soon, past = datetime.now() + timedelta(days=5), datetime.now() - timedelta(days=5)
    assert _public_user({"plan": "free", "patreon_until": soon})["is_pro"]
    assert not _public_user({"plan": "free", "patreon_until": past})["is_pro"]
    assert _public_user({"plan": "pro", "plan_expires_at": soon, "patreon_until": past})["is_pro"]


# ---------------- webhook ----------------

def _hook(event, attrs, secret="hook", kind="member"):
    raw = json.dumps({"data": {"type": kind, "attributes": attrs, "relationships": {"user": {"data": {"id": "55", "type": "user"}}}}}).encode()
    sig = hmac.new(secret.encode(), raw, hashlib.md5).hexdigest()
    return TestClient(app).post("/api/patreon/webhook", content=raw, headers={"X-Patreon-Event": event, "X-Patreon-Signature": sig})


def test_webhook_needs_signature_and_updates_member(keys, monkeypatch):
    seen = []
    monkeypatch.setattr(db, "set_patreon_until", lambda pid, until: seen.append((pid, until)) or 1)
    paid = {"currently_entitled_amount_cents": 100, "next_charge_date": "2999-01-01T00:00:00+00:00"}
    assert _hook("members:update", paid, secret="yanlis").status_code == 403 and not seen
    assert _hook("members:pledge:create", paid).status_code == 200
    assert seen[-1] == ("55", datetime(2999, 1, 4))
    _hook("members:delete", paid)
    assert seen[-1] == ("55", None)
    n = len(seen)
    assert _hook("posts:publish", paid).status_code == 200 and len(seen) == n
    monkeypatch.setattr(db, "set_patreon_until", lambda *a: None)          # veritabani yok: Patreon tekrar denesin
    assert _hook("members:update", paid).status_code == 503


def test_webhook_closed_without_secret(monkeypatch):
    monkeypatch.setattr(config, "PATREON_WEBHOOK_SECRET", "")
    assert _hook("members:update", {}, secret="").status_code == 403


# ---------------- baglama ----------------

def test_connect_flow(keys, monkeypatch):
    c = login(monkeypatch)
    r = c.get("/auth/patreon")
    assert r.headers["location"].startswith("https://www.patreon.com/oauth2/authorize?") and "scope=identity" in r.headers["location"]
    state = r.cookies["hl_pstate"]
    saved = []
    monkeypatch.setattr(patreon, "fetch_member", lambda code: ("55", datetime(2999, 1, 1)))
    monkeypatch.setattr(db, "link_patreon", lambda *a: saved.append(a) or True)
    c.get("/auth/patreon/callback?code=k&state=baska")
    assert not saved
    c.cookies.set("hl_pstate", state)
    assert c.get(f"/auth/patreon/callback?code=k&state={state}").headers["location"] == "/pro"
    assert saved == [(7, "55", datetime(2999, 1, 1))]


def test_button_hidden_until_every_key_is_set(keys, monkeypatch):
    c = login(monkeypatch)
    assert "Connect Patreon" in c.get("/pro").text and "$1 a month" in c.get("/pro").text
    monkeypatch.setattr(config, "PATREON_WEBHOOK_SECRET", "")
    page = c.get("/pro").text
    assert "Patreon" not in page and "$1" not in page and "Invite a friend" in page


# ---------------- arsiv ----------------

def test_archive_yesterday_free_rest_pro(monkeypatch):
    last = archive.latest("starting5")
    assert TestClient(app, follow_redirects=False).get(f"/archive/starting5/{last}").headers["location"].startswith("/login")
    c = login(monkeypatch)
    assert c.get(f"/archive/starting5/{last}").status_code == 200
    assert c.get(f"/archive/starting5/{last - 1}").headers["location"] == "/pro"
    assert c.get(f"/archive/starting5/{last + 1}").status_code == 404          # bugunun bulmacasi arsivde degil
    assert c.get("/archive/starting5/0").status_code == 404 and c.get("/archive/yok/1").status_code == 404
    page = login(monkeypatch, pro=True).get(f"/archive/starting5/{last - 1}")
    assert page.status_code == 200 and '"archive": true' in page.text and "noindex" in page.text


def test_mystery_archive_api_is_gated(monkeypatch):
    p = {"id": "1", "name": "A B", "team": "BOS", "pos": "G", "height": 75, "age": 25, "jersey": 1}
    monkeypatch.setattr(daily_player, "player_pool", lambda: {"1": p})
    monkeypatch.setattr(daily_player, "stored_answer", lambda day: p)
    last = archive.latest("daily")
    body = lambda n: {"puzzle": n, "archive": True, "player_id": "1"}
    c = login(monkeypatch)
    assert c.post("/api/daily/guess", json=body(last), headers=HEAD).json()["correct"]
    assert c.post("/api/daily/guess", json=body(last - 1), headers=HEAD).status_code == 403
    assert c.post("/api/daily/guess", json=body(last + 1), headers=HEAD).status_code == 404      # bugunun cevabi sizmaz
    assert login(monkeypatch, pro=True).post("/api/daily/guess", json=body(3), headers=HEAD).status_code == 200


# ---------------- kariyerler ----------------

def test_career_history_limits_free_accounts(monkeypatch):
    asked = []
    row = {"name": "Jo", "pos": "PG", "arch": "scorer", "seasons": 12, "ppg": 20.1, "pts": 15000, "rings": 1, "mvps": 0,
           "allstars": 3, "earnings": 210.4, "hof": 40, "score": 33.3, "daily": None, "ver": 2, "created_at": NOW}
    monkeypatch.setattr(db, "careers_of", lambda uid, limit: asked.append(limit) or [dict(row)])
    monkeypatch.setattr(db, "career_totals", lambda uid: {"n": 9, "rings": 4, "mvps": 1, "allstars": 12, "pts": 90000, "seasons": 80,
                                                         "earnings": 900, "hofs": 2, "best": 50.0, "max_rings": 2, "max_ppg": 24.0})
    page = login(monkeypatch).get("/career/history").text
    assert asked == [3] and "6 more careers" in page
    page = login(monkeypatch, pro=True).get("/career/history").text
    assert asked[-1] == 200 and "90,000" in page and "more careers" not in page
