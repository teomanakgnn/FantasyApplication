"""Mac ozetinin kucultulmus hali: atilan alanlar sayfayi etkilemesin, okunanlar kalsin."""
from services import nba_pages, rotation


def _raw():
    def ath(i):
        return {"athlete": {"id": str(i), "displayName": f"P{i}", "shortName": f"P{i}"}, "starter": i % 10 < 5,
                "stats": ["24"]}
    def play(kind, clock, ids):
        return {"id": "1", "text": "x" * 80, "type": {"id": "9", "text": kind}, "period": {"number": 1, "displayValue": "1st"},
                "clock": {"displayValue": clock}, "wallclock": "z", "coordinate": {"x": 1, "y": 2},
                "participants": [{"athlete": {"id": str(i)}} for i in ids]}
    teams = [{"team": {"id": str(t), "abbreviation": a}, "statistics": [{"keys": ["minutes"], "athletes": [ath(t * 10 + k) for k in range(8)]}]}
             for t, a in ((1, "BOS"), (2, "NYK"))]
    return {"header": {"id": "5"}, "gameInfo": {"venue": {"fullName": "V"}}, "pickcenter": [{"spread": 1}], "news": ["n"] * 50,
            "boxscore": {"players": teams}, "winprobability": [1] * 50,
            "plays": [play("Jump Shot", "11:00", [10, 11]), play("Substitution", "6:00", [16, 10])]}


def test_slim_keeps_what_pages_read():
    raw = _raw()
    slim = nba_pages._slim(raw)
    assert set(slim) == {"header", "gameInfo", "boxscore", "pickcenter", "plays"}
    assert "text" not in slim["plays"][0]
    assert rotation.build(slim) == rotation.build(raw) is not None


def test_slim_handles_game_without_plays():
    assert nba_pages._slim({"header": {}}) == {"header": {}}
