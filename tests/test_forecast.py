from services import forecast, watchability


def test_series_probability():
    assert abs(forecast._series(0.5) - 0.5) < 1e-9
    assert forecast._series(0.6) > 0.6           # en iyi 7 seri iyi takima yarar
    assert abs(forecast._series(1.0) - 1.0) < 1e-9


def test_home_win_probability():
    assert abs(forecast.p_home(1500, 1500 + forecast.HOME_ELO) - 0.5) < 1e-9
    assert forecast.p_home(1600, 1500) > 0.7


def _summary(wp, home_won=True, periods=4, final=True):
    plays = [{"id": str(i), "period": {"number": 4 if i > len(wp) - 20 else 2},
              "clock": {"displayValue": "1:00"}} for i in range(len(wp))]
    return {
        "header": {"competitions": [{
            "status": {"type": {"state": "post" if final else "in"}},
            "competitors": [{"homeAway": "home", "winner": home_won, "linescores": [{}] * periods},
                            {"homeAway": "away", "winner": not home_won, "linescores": [{}] * periods}]}]},
        "winprobability": [{"homeWinPercentage": p, "playId": str(i)} for i, p in enumerate(wp)],
        "plays": plays, "boxscore": {"players": []},
    }


def test_watch_rating_blowout_vs_thriller():
    blowout = watchability.rate_summary(_summary([0.6 + 0.4 * i / 199 for i in range(200)]))
    swings = [0.5 + 0.4 * (1 if (i // 10) % 2 else -1) * (i / 400) for i in range(200)] + [0.5] * 19 + [1.0]
    thriller = watchability.rate_summary(_summary(swings, periods=5))
    assert blowout["score"] < 4
    assert thriller["score"] > 7 and "overtime" in thriller["tags"]
    assert 1 <= blowout["score"] <= 10 and 1 <= thriller["score"] <= 10


def test_watch_rating_skips_unfinished_and_missing_data():
    assert watchability.rate_summary(_summary([0.5] * 100, final=False)) is None
    assert watchability.rate_summary(_summary([0.5] * 10))["score"] is None



def test_virtual_gm_rejects_lopsided_trades(monkeypatch):
    from services import virtual_gm as vg
    mk = lambda i, v: {"id": i, "name": i, "pos": "G", "gp": 10, "min": 30, "pts": 10, "reb": 5, "ast": 5, "v": v}
    ros = {"AAA": [mk(f"a{i}", 20 - i) for i in range(10)], "BBB": [mk(f"b{i}", 20 - i) for i in range(10)]}
    monkeypatch.setattr(vg, "rosters", lambda: ros)
    monkeypatch.setattr(vg.forecast, "forecast", lambda: {"teams": []})
    err, _ = vg.evaluate("AAA", [{"partner": "BBB", "give": ["a9"], "get": ["b0"]}])
    assert "say no" in err
    err, _ = vg.evaluate("AAA", [{"partner": "AAA", "give": ["a9"], "get": ["a0"]}])
    assert err
    # Birlestirme (2'ye 1) en iyi oyuncuyu agirlastirir: guc artar
    two = [p for p in ros["AAA"] if p["id"] not in ("a4", "a5")] + [mk("x", 31)]
    assert vg.strength(two) > vg.strength(ros["AAA"])
