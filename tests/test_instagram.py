"""Instagram zamanlayicisi: ayni gun/slot iki kez gitmez, yalnizca yayin oncesi hatalar tekrarlanir."""
import json
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from services import instagram as ig


class FakeDB:
    available = True

    def __init__(self):
        self.s = {}

    def get_setting(self, k):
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
    assert ig.run_slot(DAY, "puzzle")["status"] == "posted"
    assert ig.run_slot(DAY, "puzzle")["status"] == "posted"
    assert ig.run_slot(DAY, "puzzle", manual=True)["status"] == "posted"
    assert len(fake.calls) == 1


def test_retries_only_before_publish(fake):
    fake.mode = "notsent"
    for _ in range(5):
        ig.run_slot(DAY, "recap")
    assert len(fake.calls) == ig.MAX_TRIES
    fake.mode = "broken"
    ig.run_slot(DAY, "puzzle")
    ig.run_slot(DAY, "puzzle")
    assert fake.calls.count((DAY, "puzzle")) == 1
    assert json.loads(fake.db.s[f"ig_post:{DAY}:puzzle"])["status"] == "failed"


def test_tick_window_and_pause(fake):
    ig.tick(datetime(2026, 12, 21, 15, 59, tzinfo=timezone.utc))
    assert fake.calls == []
    ig.tick(datetime(2026, 12, 21, 16, 5, tzinfo=timezone.utc))
    ig.tick(datetime(2026, 12, 22, 0, 35, tzinfo=timezone.utc))
    assert fake.calls == [(DAY, "recap"), (date(2026, 12, 22), "puzzle")]
    ig.tick(datetime(2026, 12, 22, 19, 30, tzinfo=timezone.utc))         # pencere (3 saat) gecti
    assert len(fake.calls) == 2
    fake.db.s["ig_paused"] = "1"
    ig.tick(datetime(2026, 12, 23, 0, 31, tzinfo=timezone.utc))
    assert len(fake.calls) == 2
    assert [h["slot"] for h in ig.recent_log()] == ["puzzle", "recap"]


def test_no_token_no_posts(fake):
    fake.db.s.pop("ig_token")
    ig.tick(datetime(2026, 12, 21, 16, 5, tzinfo=timezone.utc))
    assert fake.calls == []


def test_recap_caption_and_lines():
    p = {"id": "1", "name": "A Player", "team": "BOS", "opp": "NY", "home": True, "won": True, "own": 118, "oppsc": 110,
         "PTS": 41, "REB": 4, "AST": 12, "STL": 3, "BLK": 0, "TO": 2, "FGM": 15, "FGA": 24, "3Pts": 6, "FTM": 5, "FTA": 6}
    assert [k for k, _ in ig._stat_blocks(p)] == ["PTS", "AST", "3PM"]
    assert ig._line(p) == "41 PTS, 12 AST, 6 3PM, 3 STL"
    cap = ig._recap_caption({"day": DAY - timedelta(days=1), "games": [{}], "top": [p]})
    assert "win over the Knicks, 118-110" in cap and "#Celtics" in cap
    assert all(ord(ch) < 0x2000 for ch in cap)            # emoji yok
