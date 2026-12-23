"""Sezon simulasyonu: ESPN'e gitmeden sahte bir ligle."""
from datetime import datetime, timezone

import pytest

from services import league_outlook as lo

SEASON = 2027


def _player(pid, pts, injury="ACTIVE"):
    avg = {"0": pts, "6": pts / 3, "3": pts / 5, "2": 1.0, "1": 0.7, "11": 2.0, "17": 1.5,
           "13": pts / 2.6, "14": pts / 1.25, "15": 2.5, "16": 3.1}
    return {"lineupSlotId": 0, "playerPoolEntry": {"player": {
        "id": pid, "fullName": f"P{pid}", "proTeamId": 1, "injuryStatus": injury,
        "stats": [{"id": f"10{SEASON}", "statSourceId": 1, "statSplitTypeId": 0, "averageStats": avg}]}}}


def _league(n_po=6, scoring="H2H_CATEGORY", reseed=False, injured=False):
    teams = []
    for t in range(1, 7):
        roster = [_player(t * 100 + k, 10 + 2 * t + k) for k in range(8)]
        if injured and t == 6:
            roster = [_player(t * 100 + k, 10 + 2 * t + k, "OUT") for k in range(8)]
        teams.append({"id": t, "name": f"Team {t}", "record": {"overall": {"wins": 20, "losses": 20, "ties": 0}},
                      "roster": {"entries": roster}})
    pairs = [[(1, 2), (3, 4), (5, 6)], [(1, 3), (2, 5), (4, 6)], [(1, 4), (2, 6), (3, 5)], [(1, 5), (2, 4), (3, 6)]]
    schedule, mid = [], 0
    for p, games in enumerate(pairs, 1):
        for h, a in games:
            mid += 1
            schedule.append({"id": mid, "matchupPeriodId": p, "home": {"teamId": h}, "away": {"teamId": a},
                             "winner": "HOME" if p < 3 else "UNDECIDED"})
    items = [{"statId": s, "points": 1.0} for s in (19, 20, 17, 0, 6, 3, 2, 1, 11)]
    return {
        "teams": teams, "schedule": schedule, "status": {"currentMatchupPeriod": 3, "latestScoringPeriod": 15},
        "settings": {
            "scoringSettings": {"scoringType": scoring, "scoringItems": items},
            "rosterSettings": {"lineupSlotCounts": {"0": 5, "12": 3}},
            "scheduleSettings": {"matchupPeriodCount": 4, "playoffTeamCount": n_po, "playoffMatchupPeriodLength": 1,
                                 "playoffReseed": reseed, "playoffSeedingRule": "H2H_RECORD",
                                 "matchupPeriods": {str(p): [p] for p in range(1, 8)}}},
    }


@pytest.fixture
def fake(monkeypatch):
    state = {}
    start = datetime(2026, 10, 20, 23, tzinfo=timezone.utc).timestamp()
    monkeypatch.setattr(lo.lw, "league_raw", lambda league_id, season: state["data"])
    monkeypatch.setattr(lo.lw, "pro_schedule", lambda season: ({1: set(range(1, 200))}, {1: start, 15: 0}))
    monkeypatch.setattr(lo, "fetch_league", lambda *a, **k: {"schedule": []})
    monkeypatch.setattr(lo, "injury_returns", lambda: {})
    return state


def test_playoffs_with_byes_add_up(fake):
    fake["data"] = _league(n_po=6)
    r = lo._simulate(1, SEASON, "injuries")
    assert r["n_po"] == 6 and r["rounds"] == 3 and r["byes"] == 2
    t = r["teams"]
    assert sum(x["playoffs"] for x in t) == pytest.approx(6)
    assert sum(x["bye"] for x in t) == pytest.approx(2)
    assert sum(x["final"] for x in t) == pytest.approx(2)
    assert sum(x["title"] for x in t) == pytest.approx(1)
    for x in t:
        assert sum(x["dist"]) == pytest.approx(1, abs=1e-3)
    # En guclu kadro (6) en buyuk sans
    assert t[0]["id"] == 6 and t[0]["title"] > t[-1]["title"]


def test_reseed_and_points_league(fake):
    fake["data"] = _league(n_po=4, scoring="H2H_POINTS", reseed=True)
    r = lo._simulate(1, SEASON, "healthy")
    assert r["points"] and r["reseed"]
    assert sum(x["title"] for x in r["teams"]) == pytest.approx(1)
    assert all(x["pf"] is not None for x in r["teams"])


def test_no_playoffs_gives_projected_finish(fake):
    fake["data"] = _league(n_po=0)
    r = lo._simulate(1, SEASON, "healthy")
    assert r["n_po"] == 0
    assert all(x["playoffs"] == 0 for x in r["teams"])
    ranks = sorted(x["avg_rank"] for x in r["teams"])
    assert ranks == sorted(ranks) and ranks[0] >= 1 and ranks[-1] <= 6


def test_injuries_cost_the_injured_team(fake):
    fake["data"] = _league(n_po=0, injured=True)
    hurt = next(x for x in lo._simulate(1, SEASON, "injuries")["teams"] if x["id"] == 6)
    healthy = next(x for x in lo._simulate(1, SEASON, "healthy")["teams"] if x["id"] == 6)
    assert hurt["missing"] and not healthy["missing"]
    assert hurt["avg_rank"] > healthy["avg_rank"]


def test_roto_league_is_refused(fake):
    fake["data"] = _league(scoring="ROTO")
    with pytest.raises(lo.OutlookError):
        lo._simulate(1, SEASON, "injuries")


def test_bracket_order():
    assert lo._bracket(8) == [1, 8, 4, 5, 2, 7, 3, 6]
    assert lo._bracket(4) == [1, 4, 2, 3]
