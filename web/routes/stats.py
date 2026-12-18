"""Siralanabilir istatistik tablolari: /nba/stats/teams ve /nba/stats/players."""
from fastapi import APIRouter, Request

from services import history as hs
from services import stats_tables as st
from services.nba_season import get_current_season_year
from web.core import render

router = APIRouter()

TEAM_VIEWS = {"basic": "Basic", "advanced": "Advanced", "four": "Four Factors"}
PLAYER_VIEWS = {"per": "Per game", "totals": "Totals", "per36": "Per 36 minutes", "shooting": "Shooting"}


def _season(season, first):
    cur = get_current_season_year()
    return min(max(season or cur, first), cur), cur


@router.get("/nba/stats/teams")
def team_stats(request: Request, season: int = 0, view: str = "basic"):
    season, cur = _season(season, st.TEAM_FIRST)
    view = view if view in TEAM_VIEWS else "basic"
    try:
        data = st.team_table(season)
    except Exception as exc:
        print(f"team stats failed: {exc}")
        data = None
    from services import team_pages as tp
    for r in (data or {}).get("rows", []):
        r["page"] = tp.path(r["abbr"]) if season == cur else None
    qs = (f"?season={season}&view={view}" if season != cur else (f"?view={view}" if view != "basic" else ""))
    return render(request, "stats_teams.html", active="stats", data=data, season=season, cur=cur, view=view, views=TEAM_VIEWS,
                  seasons=list(range(cur, st.TEAM_FIRST - 1, -1)), label=hs.label, canonical="/nba/stats/teams" + qs)


@router.get("/nba/stats/players")
def player_stats(request: Request, season: int = 0, view: str = "per", min_gp: int = -1):
    season, cur = _season(season, st.PLAYER_FIRST)
    view = view if view in PLAYER_VIEWS else "per"
    try:
        data = st.player_table(season)
    except Exception as exc:
        print(f"player stats failed: {exc}")
        data = None
    rows = []
    need = 0
    if data:
        need = min_gp if min_gp >= 0 else max(1, int(data["max_gp"] * 0.3))
        rows = [r for r in data["rows"] if r["gp"] >= need]
        if season == cur:
            from services import player_pages as pp
            _, by_slug = pp.table()
            for r in rows:
                slug = pp.slugify(r["name"])
                r["page"] = f"/players/{slug}" if slug in by_slug else None
    qs = (f"?season={season}&view={view}" if season != cur else (f"?view={view}" if view != "per" else ""))
    return render(request, "stats_players.html", active="stats", rows=rows, season=season, cur=cur, view=view, views=PLAYER_VIEWS,
                  need=need, total=len(data["rows"]) if data else 0, seasons=list(range(cur, st.PLAYER_FIRST - 1, -1)),
                  partial=season < st.PLAYER_FULL, label=hs.label, canonical="/nba/stats/players" + qs)
