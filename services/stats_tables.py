"""
Siralanabilir istatistik tablolari: takimlar (temel, ileri, Four Factors;
2002-03'ten bu yana) ve oyuncular (mac basi, toplam, 36 dakika, isabet;
1985-86'dan bu yana). Kaynak ESPN sezon istatistikleri.
"""
from services.cache import cache_data
from services.nba_season import espn_get, get_current_season_year

BYTEAM = ("https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/statistics/byteam"
          "?region=us&lang=en&contentorigin=espn&season={season}&seasontype=2&limit=50")
TEAM_FIRST = 2003
PLAYER_FIRST = 1986
PLAYER_FULL = 1995          # bu sezondan once ESPN yalnizca one cikan oyunculari listeler


def _team_raw(season):
    d = espn_get(BYTEAM.format(season=season), timeout=15).json()
    cats = d.get("categories") or []
    names = [c.get("names") for c in cats]
    out = []
    for t in d.get("teams") or []:
        own, opp = {}, {}
        for i, c in enumerate(t.get("categories") or []):
            keys = names[i] if i < len(names) and names[i] else (names[i - 1] if i > 0 else None)
            if not keys:
                continue
            vals = c.get("totals") or c.get("values") or []
            target = opp if (i < len(names) and not names[i]) else own
            for k, v in zip(keys, vals):
                try:
                    target.setdefault(k, float(v))
                except (TypeError, ValueError):
                    pass
        team = t.get("team") or {}
        out.append({"abbr": team.get("abbreviation"), "name": team.get("displayName"), "own": own, "opp": opp})
    return out


def _poss(s, o):
    """Basketbol-Reference tarzi topa sahip olma tahmini (iki tarafin ortalamasi)."""
    def one(a, b):
        return a["fieldGoalsAttempted"] + 0.4 * a["freeThrowsAttempted"] - 1.07 * (
            a["offensiveRebounds"] / max(a["offensiveRebounds"] + b["defensiveRebounds"], 1)) * (
            a["fieldGoalsAttempted"] - a["fieldGoalsMade"]) + a["turnovers"]
    return 0.5 * (one(s, o) + one(o, s))


def _pct(a, b):
    return 100.0 * a / b if b else 0.0


def _row(t, record):
    s, o = t["own"], t["opp"]
    need = ("points", "fieldGoalsMade", "fieldGoalsAttempted", "threePointFieldGoalsMade", "threePointFieldGoalsAttempted",
            "freeThrowsMade", "freeThrowsAttempted", "offensiveRebounds", "defensiveRebounds", "turnovers", "gamesPlayed")
    for side in (s, o):
        if any(k not in side for k in need if k != "gamesPlayed"):
            return None
    gp = s.get("gamesPlayed") or o.get("gamesPlayed") or 1
    poss = _poss(s, o)
    ortg = 100 * s["points"] / poss
    drtg = 100 * o["points"] / poss
    w, l = record or (None, None)
    return {
        "abbr": t["abbr"], "name": t["name"], "logo": f"https://a.espncdn.com/i/teamlogos/nba/500/{t['abbr']}.png",
        "gp": int(gp), "w": w, "l": l,
        # Temel (mac basi)
        "pts": s["points"] / gp, "opp_pts": o["points"] / gp, "diff": (s["points"] - o["points"]) / gp,
        "fg": _pct(s["fieldGoalsMade"], s["fieldGoalsAttempted"]), "tp": _pct(s["threePointFieldGoalsMade"], s["threePointFieldGoalsAttempted"]),
        "ft": _pct(s["freeThrowsMade"], s["freeThrowsAttempted"]),
        "tpa": s["threePointFieldGoalsAttempted"] / gp, "tpm": s["threePointFieldGoalsMade"] / gp,
        "reb": (s["offensiveRebounds"] + s["defensiveRebounds"]) / gp, "oreb": s["offensiveRebounds"] / gp,
        "ast": s.get("assists", 0) / gp, "tov": s["turnovers"] / gp, "stl": s.get("steals", 0) / gp, "blk": s.get("blocks", 0) / gp,
        # Ileri
        "pace": poss / gp, "ortg": ortg, "drtg": drtg, "net": ortg - drtg,
        "ts": _pct(s["points"], 2 * (s["fieldGoalsAttempted"] + 0.44 * s["freeThrowsAttempted"])),
        "ast_pct": _pct(s.get("assists", 0), s["fieldGoalsMade"]),
        "tpar": _pct(s["threePointFieldGoalsAttempted"], s["fieldGoalsAttempted"]),
        # Four Factors (hucum / savunma)
        "efg": _pct(s["fieldGoalsMade"] + 0.5 * s["threePointFieldGoalsMade"], s["fieldGoalsAttempted"]),
        "tov_pct": _pct(s["turnovers"], poss),
        "orb_pct": _pct(s["offensiveRebounds"], s["offensiveRebounds"] + o["defensiveRebounds"]),
        "ftr": s["freeThrowsMade"] / s["fieldGoalsAttempted"] if s["fieldGoalsAttempted"] else 0,
        "o_efg": _pct(o["fieldGoalsMade"] + 0.5 * o["threePointFieldGoalsMade"], o["fieldGoalsAttempted"]),
        "o_tov_pct": _pct(o["turnovers"], poss),
        "drb_pct": _pct(s["defensiveRebounds"], s["defensiveRebounds"] + o["offensiveRebounds"]),
        "o_ftr": o["freeThrowsMade"] / o["fieldGoalsAttempted"] if o["fieldGoalsAttempted"] else 0,
    }


def _records(season):
    """Takim rekorlari: bu sezon puan durumundan, eski sezonlar tarih verisinden."""
    out = {}
    if season >= get_current_season_year():
        try:
            from services.nba_pages import standings
            for c in standings():
                for r in c["rows"]:
                    out[r["abbr"]] = (r["w"], r["l"])
        except Exception:
            pass
        return out
    from services import history as hs
    for f in hs.franchises():
        r = f["seasons"].get(str(season))
        if r and f["abbr"]:
            out[f["abbr"]] = (r["w"], r["l"])
    return out


@cache_data(ttl=3600, show_spinner=False, copy_result=False, skip_empty=True)
def team_table(season):
    recs = _records(season)
    alias = {"GSW": "GS", "NOP": "NO", "NYK": "NY", "SAS": "SA", "UTA": "UTAH", "WAS": "WSH", "PHO": "PHX", "BRK": "BKN",
             "NOH": "NO", "NJN": "BKN", "NJ": "BKN", "SEA": "OKC", "CHA": "CHA"}
    rows = []
    for t in _team_raw(season):
        r = _row(t, recs.get(t["abbr"]) or recs.get(alias.get(t["abbr"], "")))
        if r:
            rows.append(r)
    rows.sort(key=lambda r: -r["net"])
    if rows:
        n = len(rows)
        avg = {k: sum(r[k] for r in rows) / n for k in rows[0] if isinstance(rows[0][k], float)}
        return {"rows": rows, "avg": avg, "season": season}
    return None


@cache_data(ttl=3600, show_spinner=False, copy_result=False, skip_empty=True)
def player_table(season):
    from services.espn_api import get_nba_season_stats_official
    df = get_nba_season_stats_official(season)
    if df is None or df.empty:
        return None
    rows = []
    for _, r in df.iterrows():
        gp = float(r.get("GP") or 0)
        mn = float(r.get("MIN") or 0)
        if gp <= 0:
            continue
        g = {k: float(r.get(k) or 0) for k in ("PTS", "REB", "AST", "STL", "BLK", "TO", "FGM", "FGA", "FTM", "FTA", "3Pts", "3PTA", "PF", "DD2", "TD3")}
        tsa = 2 * (g["FGA"] + 0.44 * g["FTA"])
        rows.append({
            "id": str(r["PLAYER_ID"]), "name": r["PLAYER"], "team": r["TEAM"], "pos": r.get("POS") or "", "gp": int(gp), "min": mn,
            "pts": g["PTS"], "reb": g["REB"], "ast": g["AST"], "stl": g["STL"], "blk": g["BLK"], "tov": g["TO"], "pf": g["PF"],
            "fgm": g["FGM"], "fga": g["FGA"], "tpm": g["3Pts"], "tpa": g["3PTA"], "ftm": g["FTM"], "fta": g["FTA"],
            "fg": _pct(g["FGM"], g["FGA"]), "tp": _pct(g["3Pts"], g["3PTA"]), "ft": _pct(g["FTM"], g["FTA"]),
            "ts": _pct(g["PTS"], tsa), "efg": _pct(g["FGM"] + 0.5 * g["3Pts"], g["FGA"]),
            "tpar": _pct(g["3PTA"], g["FGA"]), "ftr": _pct(g["FTA"], g["FGA"]), "dd": int(g["DD2"]), "td": int(g["TD3"]),
        })
    rows.sort(key=lambda r: -r["pts"])
    return {"rows": rows, "season": season, "max_gp": max(r["gp"] for r in rows)}
