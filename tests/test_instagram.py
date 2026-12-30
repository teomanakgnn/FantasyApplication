"""Instagram zamanlayicisi: ayni gun/slot iki kez gitmez, yalnizca yayin oncesi hatalar tekrarlanir."""
import json
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from services import ig_posts as P
from services import instagram as ig


class FakeDB:
    available = True

    def __init__(self):
        self.s = {}

    def setting(self, k):
        return self.s.get(k)

    def set_setting(self, k, v):
        self.s[k] = v
        return True

    def claim_setting(self, k, v):
        if k in self.s:
            return False
        self.s[k] = v
        return True

    def settings_like(self, prefix, limit=20):
        return [{"key": k, "value": v} for k, v in sorted(self.s.items(), reverse=True) if k.startswith(prefix)][:limit]


@pytest.fixture
def fake(monkeypatch):
    state = SimpleNamespace(mode="ok", calls=[], db=FakeDB())
    state.db.s["ig_token"] = "IGtest"
    monkeypatch.setattr(ig, "db", state.db)
    monkeypatch.setattr(ig, "refresh_token", lambda: None)

    def publish(day, slot):
        state.calls.append((day, slot))
        if state.mode == "notsent":
            raise ig._NotSent("image rejected")
        if state.mode == "broken":
            raise RuntimeError("publish response lost")
        return {"media_id": "1", "permalink": "https://instagram.com/p/x", "kind": "grid"}

    monkeypatch.setattr(ig, "publish", publish)
    return state


DAY = date(2026, 12, 21)


def test_posts_once_per_slot(fake):
    assert ig.run_slot(DAY, "stat")["status"] == "posted"
    assert ig.run_slot(DAY, "stat")["status"] == "posted"
    assert ig.run_slot(DAY, "stat", manual=True)["status"] == "posted"
    assert len(fake.calls) == 1


def test_retries_only_before_publish(fake):
    fake.mode = "notsent"
    for _ in range(5):
        ig.run_slot(DAY, "recap")
    assert len(fake.calls) == ig.MAX_TRIES
    fake.mode = "broken"
    ig.run_slot(DAY, "stat")
    ig.run_slot(DAY, "stat")
    assert fake.calls.count((DAY, "stat")) == 1
    assert json.loads(fake.db.s[f"ig_post:{DAY}:stat"])["status"] == "failed"


def test_tick_window_and_pause(fake):
    ig.tick(datetime(2026, 12, 21, 15, 59, tzinfo=timezone.utc))
    assert fake.calls == []
    ig.tick(datetime(2026, 12, 21, 16, 5, tzinfo=timezone.utc))
    assert fake.calls == []                                              # Studio gorseli yok: eski cizimle gitme, bekle
    fake.db.s[f"ig_render:{DAY}:early"] = "{}"
    ig.tick(datetime(2026, 12, 21, 16, 10, tzinfo=timezone.utc))
    ig.tick(datetime(2026, 12, 21, 23, 5, tzinfo=timezone.utc))          # bekleme doldu: yedek cizimle gider
    assert fake.calls == [(DAY, "early"), (DAY, "late")]
    ig.tick(datetime(2026, 12, 22, 19, 30, tzinfo=timezone.utc))         # pencere (3 saat) gecti
    assert len(fake.calls) == 2
    fake.db.s["ig_paused"] = "1"
    ig.tick(datetime(2026, 12, 22, 22, 31, tzinfo=timezone.utc))
    assert len(fake.calls) == 2
    assert [h["slot"] for h in ig.recent_log()] == ["late", "early"]


def test_todays_old_drawing_hidden_until_studio(fake, monkeypatch):
    """GitHub isi gecikince paylasim sayfasi eski cizimi gosteriyordu: gorsel gelene kadar None."""
    import base64
    from fastapi.testclient import TestClient
    from services import ig_reels
    from web.app import app
    monkeypatch.setattr(ig_reels, "get", lambda day: None)
    monkeypatch.setattr(ig, "_make", lambda *a, **k: {"kind": "x", "title": "Old", "images": [b"old"], "caption": ""})
    ig._BUILT.clear()
    day = ig.utc_today() + timedelta(days=1)                             # saati ne olursa olsun bekleme suresinde
    monkeypatch.setattr(ig, "utc_today", lambda: day)
    assert ig.build(day, "early") is None
    assert TestClient(app).get("/api/ig/status").json() == {"day": day.isoformat(), "missing": ["early", "late", "reel"]}
    ig.store_render(day, "early", "recap", "New", "c", [b"new"])
    assert ig.build(day, "early")["title"] == "New"
    assert TestClient(app).get("/api/ig/status").json()["missing"] == ["late", "reel"]
    ig._BUILT.clear()


def test_no_token_no_posts(fake):
    fake.db.s.pop("ig_token")
    ig.tick(datetime(2026, 12, 21, 16, 5, tzinfo=timezone.utc))
    assert fake.calls == []


def test_recap_caption_and_lines():
    p = {"id": "1", "name": "A Player", "team": "BOS", "opp": "NY", "home": True, "won": True, "own": 118, "oppsc": 110,
         "PTS": 41, "REB": 4, "AST": 12, "STL": 3, "BLK": 0, "TO": 2, "FGM": 15, "FGA": 24, "3Pts": 6, "FTM": 5, "FTA": 6}
    assert [k for k, _ in P.stat_blocks(p)] == ["PTS", "AST", "3PM"]
    assert P.stat_words(p) == "41 points, 12 assists, 6 threes and 3 steals"
    row = {"home": "BOS", "away": "NY", "hs": 118, "as": 110, "winner": "NY", "loser": "BOS", "win_p": 0.27,
           "winner_home": False, "margin": 8, "key": "118-110", "seen": 3, "right": False, "fav": "BOS", "fav_p": 0.73}
    model = {"rows": [row], "upset": row, "record": (0, 1), "rarest": row, "closest": row, "biggest": row}
    for d in range(7):                                    # her acilis kalibi
        cap = P.recap_caption({"day": DAY - timedelta(days=1), "games": [{}], "top": [p], "model": model}, DAY + timedelta(days=d))
        assert "118-110" in cap and "#Celtics" in cap and "27% chance at the Celtics" in cap
        assert "only 3 times in NBA history" in cap and "went 0-1" in cap
        assert all(ord(ch) < 0x2000 for ch in cap)        # emoji yok
    assert P.poss("BOS") == "Celtics'" and P.poss("MIA") == "Heat's"


def test_images_render():
    from datetime import date as D
    data = {"day": D(2026, 12, 20), "games": [{"status": "Final/OT", "home_team": "BOS", "away_team": "NY", "home_score": "118", "away_score": "120", "game_id": "1"}],
            "top": [dict(id="1", name="A Player Jr.", team="NY", opp="BOS", home=False, won=True, own=120, oppsc=118, jersey="11",
                         PTS=41, REB=4, AST=12, STL=3, BLK=0, TO=2, FGM=15, FGA=24, **{"3Pts": 6, "3PTA": 9}, FTM=5, FTA=6)],
            "model": None}
    imgs = P.recap_images(data, DAY)
    assert len(imgs) == 2 and all(i[:2] == bytes([0xFF, 0xD8]) for i in imgs)
    assert P.surname("A Player Jr.") == "Player"


def test_share_page_needs_key_and_marks_shared(fake, monkeypatch):
    from fastapi.testclient import TestClient
    from web.app import app
    from web.routes import outreach
    monkeypatch.setenv("IG_SHARE_KEY", "s3cret")
    monkeypatch.setattr(outreach, "_admin", lambda request: None)
    post = {"kind": "grid", "title": "3x3 Grid #1", "images": [bytes([0xFF, 0xD8, 1]), bytes([0xFF, 0xD8, 2])], "caption": "Hi"}
    monkeypatch.setattr(ig, "build", lambda day, slot: post)
    from services import ig_reels
    monkeypatch.setattr(ig_reels, "get", lambda day: None)
    c = TestClient(app)
    assert c.get("/share/ig").status_code == 404
    assert c.get("/share/ig?k=wrong").status_code == 404
    r = c.get("/share/ig?k=s3cret")
    assert r.status_code == 200 and r.text.count("<button class=\"go\"") == 2 and "-2.jpg" in r.text
    from datetime import datetime as _dt, timezone as _tz
    now = _dt.now(_tz.utc)
    day = (now.date() if now.hour >= 9 else now.date() - timedelta(days=1)).isoformat()
    assert c.post("/share/ig/done", data={"k": "s3cret", "day": day, "slot": "late"}).json() == {"ok": True}
    assert json.loads(fake.db.s[f"ig_post:{day}:late"])["status"] == "shared"
    assert ig.run_slot(date.fromisoformat(day), "late")["status"] == "shared"      # API sonradan baglansa da tekrar gitmez
    assert fake.calls == []


def test_week_rotation_each_format_twice():
    from collections import Counter
    from services import ig_reels
    c = Counter(k for pair in ig.WEEK.values() for k in pair)
    assert set(c.values()) == {2} and len(c) == 7
    assert all(ig.WEEK[d][0] != ig.WEEK[d][1] for d in range(7))
    r = Counter(ig_reels.WEEK.values())
    assert max(r.values()) == 2 and set(r) == set(ig_reels.BUILDERS)


def test_studio_upload_overrides_old_drawing(fake, monkeypatch):
    """Actions'in Studio'da cizdigi gonderi yuklenince site eski Pillow cizimi yerine onu kullanir."""
    import base64
    from fastapi.testclient import TestClient
    from web.app import app
    from web.routes import outreach
    monkeypatch.setenv("IG_SHARE_KEY", "s3cret")
    monkeypatch.setattr(outreach, "_admin", lambda request: None)
    monkeypatch.setattr(ig, "_make", lambda kind, day, shift=0: {"kind": kind, "title": "Old", "images": [b"old"], "caption": "old"})
    ig._BUILT.clear()
    assert ig.build(DAY, "early")["title"] == "Old"
    jpg = b"\xff\xd8" + b"x" * 6000
    body = {"day": DAY.isoformat(), "slot": "early", "kind": "recap", "title": "Last night in the NBA", "caption": "New",
            "images": [base64.b64encode(jpg).decode()] * 3}
    c = TestClient(app)
    assert c.post("/api/ig/post", json=body, headers={"x-key": "nope"}).status_code == 404
    bad = dict(body, images=[base64.b64encode(b"PNG" + b"x" * 6000).decode()])
    assert c.post("/api/ig/post", json=bad, headers={"x-key": "s3cret"}).status_code == 400
    assert c.post("/api/ig/post", json=dict(body, slot="noon"), headers={"x-key": "s3cret"}).status_code == 400
    assert c.post("/api/ig/post", json=body, headers={"x-key": "s3cret"}).json() == {"ok": True, "images": 3}
    post = ig.build(DAY, "early")                       # onbellekteki eski cizim yuklemeyle dusurulur
    assert post["studio"] and post["caption"] == "New" and post["images"] == [jpg] * 3
    assert ig.build(DAY, "late")["title"] == "Old"      # diger slot etkilenmez
    ig._BUILT.clear()
