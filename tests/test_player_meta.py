"""Draft havuzunda olmayan oyuncunun kimligi, takimi ve mevkisi guncel kadrodan gelir."""
import pandas as pd

from services import trade_values as tv
from web.routes.players import _group


def test_undrafted_player_gets_roster_meta(monkeypatch):
    stat = {k: 1.0 for k in ("pts", "reb", "ast", "stl", "blk", "to", "fgm", "fga", "ftm", "fta", "tpm")}
    names = ["Drafted Star", "Undrafted Guy Jr.", "Nobody Knows"]
    monkeypatch.setattr(tv, "_raw", lambda basis: pd.DataFrame([{"name": n, "gp": 20, "min": 25, "avail": 1.0, **stat} for n in names]))
    monkeypatch.setattr(tv, "_board_info", lambda: (None, {"drafted star": {"id": "1", "team": "BOS", "pos": "SG/SF", "injury": "OUT"}}))
    monkeypatch.setattr("services.espn_api.get_current_team_rosters", lambda: {
        "Undrafted Guy Jr.": {"id": 77, "team": "MIA", "pos": "G"}, "Drafted Star": {"id": 1, "team": "LAL", "pos": "G"}})
    got = {p["name"]: (p["id"], p["team"], p["pos"], p["injury"]) for p in getattr(tv.players, "__wrapped__", tv.players)("7")}
    assert got["Drafted Star"] == ("1", "BOS", "SG/SF", "OUT")
    assert got["Undrafted Guy Jr."] == ("77", "MIA", "G", "ACTIVE")
    assert got["Nobody Knows"] == ("", "", "", "ACTIVE")


def test_position_groups():
    assert [_group(p) for p in ("G", "PG", "SG/SF", "SG/PF", "F", "PF/C", "C", "", None)] == ["G", "G", "G", "F", "F", "C", "C", "F", "F"]
