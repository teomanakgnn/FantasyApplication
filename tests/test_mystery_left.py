"""Mystery Player: tahminlerin ipuclarina uyan olasi cevap sayisi."""
from services import daily_player as dp


def _p(pid, team, pos, height, age, jersey):
    return {"id": pid, "name": f"P{pid}", "team": team, "pos": pos, "height": height, "age": age, "jersey": jersey}


def test_possible_left_narrows_with_each_guess(monkeypatch):
    pool = {
        "1": _p("1", "BOS", "G", 76, 25, 0),
        "2": _p("2", "BOS", "F", 80, 27, 7),
        "3": _p("3", "NY", "G", 75, 24, 11),
        "4": _p("4", "LAL", "C", 84, 30, 23),
        "5": _p("5", "BOS", "G", 77, 26, 4),
    }
    monkeypatch.setattr(dp, "player_pool", lambda: pool)
    monkeypatch.setattr(dp, "_candidates", lambda p: sorted(p))
    answer = pool["5"]
    one = dp.possible_left(["3"], answer)
    two = dp.possible_left(["3", "1"], answer)
    assert one >= two >= 1
    assert dp.possible_left([], answer) is None
    # cevabin kendisi her zaman uyar
    assert dp.possible_left(["1", "2", "3", "4"], answer) == 1
