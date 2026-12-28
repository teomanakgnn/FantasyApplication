"""Playoff agaci tohumlari: puan durumu varsa oradan, yoksa Vegas sirasindan."""
from datetime import datetime

import pytest

from web.routes import games

EAST = [f"E{i}" for i in range(15)]
WEST = [f"W{i}" for i in range(15)]


def _confs(w=10, l=5):
    return [{"name": n, "rows": [{"abbr": a, "w": w, "l": l, "seed": i} for i, a in enumerate(side, 1)]}
            for n, side in (("Eastern Conference", EAST), ("Western Conference", WEST))]


@pytest.fixture
def started(monkeypatch):
    monkeypatch.setattr(games, "get_season_start_date", lambda: datetime(2026, 10, 20))
    monkeypatch.setattr(games.nba_pages, "today_et", lambda: datetime(2026, 12, 28).date())
    monkeypatch.setattr(games.nba_pages, "standings", _confs)


def test_live_standings_seed_the_bracket(started):
    conf_of = {**{a: "e" for a in EAST}, **{a: "w" for a in WEST}}
    order = games._live_order(set(conf_of))
    assert games._bracket_seeds(order, conf_of) == {"e": EAST[:8], "w": WEST[:8]}


def test_falls_back_to_vegas(started, monkeypatch):
    known = set(EAST + WEST)
    monkeypatch.setattr(games.nba_pages, "standings", lambda: _confs(0, 0))
    assert games._live_order(known) is None                 # kimse oynamadi

    def down():
        raise RuntimeError("ESPN")
    monkeypatch.setattr(games.nba_pages, "standings", down)
    assert games._live_order(known) is None
    monkeypatch.setattr(games.nba_pages, "standings", _confs)
    monkeypatch.setattr(games.nba_pages, "today_et", lambda: datetime(2026, 9, 1).date())
    assert games._live_order(known) is None                 # ESPN hala gecen sezonu gosterir
