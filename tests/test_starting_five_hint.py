"""Starting Five ipucu: yalnizca gizli ilk-bes oyuncusunun bas harfleri."""
from services import starting_five as sf


def test_hint_only_for_hidden_starters():
    gid = sf.daily_game_id()
    v = sf.view(gid)
    if not v:
        return
    hidden = [(ti, si) for ti, t in enumerate(v["teams"]) for si, s in enumerate(t["slots"]) if not s.get("given")]
    given = [(ti, si) for ti, t in enumerate(v["teams"]) for si, s in enumerate(t["slots"]) if s.get("given")]
    ti, si = hidden[0]
    initials = sf.hint(gid, ti, si)
    assert initials and initials.endswith(".") and len(initials) <= 6
    gt, gs = given[0]
    assert sf.hint(gid, gt, gs) is None
    assert sf.hint(gid, 5, 0) is None and sf.hint("nope", 0, 0) is None
    assert v["hints"] == sf.HINTS
