"""HoopLife Studio sablonlari: ornek veriyle her gonderi ve reel HTML'i hatasiz uretilir (Chromium gerekmez)."""
import re
from datetime import date

from services import ig_posts as P
from services import ig_studio as S

ND = date(2026, 12, 26)
DL = S.date_label(ND)


def _perf(pid, name, tm, opp, pts, reb, ast):
    return {"id": pid, "name": name, "team": tm, "opp": opp, "home": True, "won": True, "own": 119, "oppsc": 107, "gs": 30,
            "MIN": "35", "PM": 8, "MINS": 35, "PTS": pts, "REB": reb, "OREB": 2, "AST": ast, "STL": 1, "BLK": 0, "TO": 2,
            "FGM": 10, "FGA": 18, "3Pts": 2, "3PTA": 5, "FTM": 5, "FTA": 6}


def _fixtures():
    p = _perf(3032977, "Giannis Antetokounmpo", "MIL", "SAC", 33, 10, 6)
    rows = []
    for a, h, as_, hs in (("ATL", "BOS", 119, 113), ("DET", "OKC", 101, 112), ("LAL", "PHX", 118, 124)):
        w = h if hs > as_ else a
        rows.append({"game": {"status": "Final"}, "home": h, "away": a, "hs": hs, "as": as_, "fav": h, "fav_p": .62, "winner": w,
                     "loser": a if w == h else h, "win_p": .3 if w == a else .62, "right": w == h, "key": f"{max(hs, as_)}-{min(hs, as_)}",
                     "seen": 3, "margin": abs(hs - as_), "winner_home": w == h, "ot": ""})
    m = {"rows": rows, "upset": rows[0], "record": (2, 3), "rarest": rows[2], "closest": rows[1], "biggest": rows[1]}
    stat = {"key": "ts", "title": "Most efficient scorers", "sub": "True shooting %", "min_gp": 12, "asc": False, "pool": 61,
            "top": [{"id": i, "name": n, "team": t, "shown": v} for i, n, t, v in
                    ((1, "Nikola Jokic", "DEN", "67.9%"), (2, "Shai Gilgeous-Alexander", "OKC", "64.1%"), (3, "Victor Wembanyama", "SA", "63.0%"),
                     (4, "Bam Adebayo", "MIA", "61.7%"), (5, "Jalen Brunson", "NY", "60.9%"))]}
    dr = [{"k": k, "a": str(va), "b": str(vb), "va": va, "vb": vb, "win": w} for k, va, vb, w in
          (("PTS", 19.9, 20.1, "b"), ("REB", 8.7, 8.7, None), ("TS%", 61.7, 53.9, "a"))]
    duel = {"cat": {"title": "Living at the line"}, "a": {"id": 4066261, "name": "Bam Adebayo", "team": "MIA"},
            "b": {"id": 3059318, "name": "Joel Embiid", "team": "PHI"}, "rows": dr, "score": (1, 1)}
    games = [{"home": h, "away": a, "p_home": ph, "fav": h if ph >= .5 else a, "fav_p": max(ph, 1 - ph), "tip": "7:00 PM"}
             for a, h, ph in (("TOR", "WSH", .48), ("DET", "OKC", .63))]
    slate = {"day": ND, "games": games, "flip": games[0], "lock": games[1]}
    blocks = [{"v": v, "k": S.STAT_LABEL[k]} for k, v in P.stat_blocks(p)]
    return p, m, stat, duel, slate, blocks


def test_every_template_renders():
    p, m, stat, duel, slate, blocks = _fixtures()
    hc = {"hot": [{"team": "SA", "w": 9, "l": 1, "diff": 12.4, "streak": "W7", "rec": (25, 6), "seq": [1] * 10}],
          "cold": [{"team": "WSH", "w": 1, "l": 9, "diff": -14.2, "streak": "L8", "rec": (5, 24), "seq": [0] * 10}]}
    odds = {"sims": 10000, "left": 796, "teams": [{"abbr": "BOS", "nick": "Celtics", "w": 21, "l": 8, "title": .31, "playoffs": 1},
                                                  {"abbr": "SA", "nick": "Spurs", "w": 25, "l": 6, "title": .27, "playoffs": .99}]}
    night = {"day": ND, "games": 10, "items": [{"num": "8", "title": "Stocks", "line": "Kris Dunn: 6 steals, 2 blocks", "p": {"id": 1, "team": "LAC"}},
                                               {"num": "+33", "title": "Plus-minus", "line": "x", "p": {"id": 2, "team": "DEN"}}]}
    ledger = [{"label": "Model's record", "value": "2-1", "sub": "x"}]
    t = S.team
    pages = [
        S.render_html("post_player.html", p=p, t1=t("MIL"), t2=t("SAC"), blocks=blocks, line=[("MIN", "35")], page=0, pages=3, date=DL, day=ND),
        S.render_html("post_model.html", m=m, u=m["upset"], ledger=ledger, t1=t("ATL"), t2=t("BOS"), page=1, pages=3, date=DL, day=ND),
        S.render_html("post_scores.html", rows=m["rows"], m=m, t1=t("MIL"), t2=t("SAC"), page=2, pages=3, date=DL, day=ND),
        S.render_html("post_stat.html", s=stat, hero=stat["top"][0], date=DL, t1=t("DEN"), t2=t("OKC")),
        S.render_html("post_night.html", n=night, date=DL, t1=t("LAC"), t2=t("DEN")),
        S.render_html("post_duel.html", d=duel, a=duel["a"], b=duel["b"], date=DL, t1=t("MIA"), t2=t("PHI")),
        S.render_html("post_hotcold.html", h=hc, date=DL, t1=t("SA"), t2=t("WSH")),
        S.render_html("post_odds.html", o=odds, date=DL, t1=t("BOS"), t2=t("SA")),
        S.render_html("post_slate.html", s=slate, date=DL, t1=t("OKC"), t2=t("WSH")),
    ]
    for html in pages:
        assert "hooplifenba.com" in html and "HOOPLIFE" in html
    reels = [
        S.render_html("reel_recap.html", p=p, m=m, u=m["upset"], blocks=blocks, n_games=3, date=DL, t1=t("MIL"), t2=t("SAC")),
        S.render_html("reel_recap.html", p=p, m=dict(m, upset=None), u=None, blocks=blocks, n_games=3, date=DL, t1=t("MIL"), t2=t("SAC")),
        S.render_html("reel_countdown.html", s=stat, hook=S.REEL_HOOKS["ts"], date=DL, t1=t("DEN"), t2=t("OKC")),
        S.render_html("reel_duel.html", d=duel, a=duel["a"], b=duel["b"], date=DL, t1=t("MIA"), t2=t("PHI")),
        S.render_html("reel_slate.html", s=slate, date=DL, t1=t("TOR"), t2=t("WSH")),
    ]
    for html in reels:
        dur = float(re.search(r"window\.DURATION = ([\d.]+);", html).group(1))
        assert 10 < dur < 25
        assert html.count('class="scene') >= 3 and "@hooplifenba" in html
    assert "Dead even 1-1" in reels[3]                    # berabere duello


def test_team_colors_readable_on_dark():
    for abbr in S.TEAM_HEX:
        t = S.team(abbr)
        assert t["logo"].endswith(f"/{abbr.lower()}.png") and S._lum(t["glow"]) > 0.03
