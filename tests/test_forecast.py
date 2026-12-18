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


def test_story_template_uses_only_given_facts():
    from services import daily_story as ds
    p = lambda name, team, pts, reb=4, ast=3, td=False: {"player": name, "team": team, "pts": pts, "reb": reb, "ast": ast,
                                                         "stl": 0, "blk": 0, "triple_double": td}
    f = {"date": "Monday, December 14", "scorigami": ["151-149 (Kings at Hawks)"], "title_odds_moves": [],
         "title_favorites": [{"team": "Spurs", "title_odds": 33.0}],
         "games": [
             {"away": "Nets", "home": "Pistons", "away_pts": 108, "home_pts": 106, "watch_rating": 9.3, "watch_tags": ["comeback"],
              "top_players": [p("A One", "BKN", 25, 11)], "id": "1"},
             {"away": "Warriors", "home": "Grizzlies", "away_pts": 129, "home_pts": 135, "watch_rating": 6.3, "watch_tags": [],
              "top_players": [p("B Two", "MEM", 44), p("C Three", "GS", 40)], "id": "2"}]}
    t = ds._template(f)
    text = " ".join(t["paragraphs"])
    assert t["headline"] == "B Two scores 44 as the Grizzlies beat the Warriors"
    assert "Nets came back to beat the Pistons 108-106" in text
    assert "151-149" in text and "1 assists" not in text
