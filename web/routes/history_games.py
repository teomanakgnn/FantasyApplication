"""Tarih oyunlari: /time-machine, /fan-life, /six-degrees, /goat-quiz ve API'leri."""
import random
from datetime import date

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from services import history as hs
from services import history_games as hg
from web.core import render
from web.routes.history import elo_points

router = APIRouter()


def _parse_ts(value):
    """'bulls-1996' -> ('bulls', 1996)."""
    try:
        key, season = (value or "").rsplit("-", 1)
        return key, int(season)
    except ValueError:
        return None, None


# ==================== ZAMAN MAKINESI ====================

@router.get("/time-machine")
def time_machine(request: Request, a: str = "", b: str = ""):
    ka, sa = _parse_ts(a)
    kb, sb = _parse_ts(b)
    A = hg.time_machine_team(ka, sa) if ka else None
    B = hg.time_machine_team(kb, sb) if kb else None
    if not A or not B:
        f = random.choice(hg.FAMOUS)
        A, B = hg.time_machine_team(f[0], f[1]), hg.time_machine_team(f[2], f[3])
    opts = hs.season_options()
    return render(request, "game_time_machine.html", active="timemachine", A=A, B=B,
                  opts=[{"key": o["key"], "name": o["name"], "active": o["active"], "seasons": o["seasons"]} for o in opts],
                  famous=[(hg.time_machine_team(x[0], x[1]), hg.time_machine_team(x[2], x[3])) for x in hg.FAMOUS[:6]],
                  canonical="/time-machine")


@router.get("/api/time-machine/team")
def time_machine_team(key: str, season: int):
    t = hg.time_machine_team(key, season)
    if not t:
        return JSONResponse({"error": "not_found"}, status_code=404)
    return t


# ==================== TARAFTAR HAYATIN ====================

@router.get("/fan-life")
def fan_life(request: Request, team: str = "", born: int = 0):
    teams = hs.franchises()
    res = None
    if team and born:
        born = min(max(born, 1930), date.today().year)
        res = hs.fan_life(team, born)
        if res:
            res["chart"] = elo_points([{"s": c["s"], "e": c["e"], "ch": c["ch"]} for c in res["curve"]], w=700, h=180,
                                      lo=1250, hi=1850)
    return render(request, "game_fan_life.html", active="fanlife", teams=teams, team=team, born=born or 1995, res=res,
                  years=list(range(date.today().year, 1939, -1)), label=hs.label,
                  canonical="/fan-life" if not res else f"/fan-life?team={team}&born={born}")


# ==================== SIX DEGREES ====================

@router.get("/six-degrees")
def six_degrees(request: Request):
    d = hg.degrees()
    return render(request, "game_six_degrees.html", active="sixdeg", first=d["first"], n_players=len(d["players"]),
                  label=hs.label)


@router.get("/api/six-degrees/search")
def sd_search(q: str = ""):
    return {"players": hg.search(q[:40])}


@router.get("/api/six-degrees/path")
def sd_path(a: str, b: str):
    p = hg.path(a[:20], b[:20])
    return {"path": p}


@router.get("/api/six-degrees/link")
def sd_link(a: str, b: str):
    return {"shared": hg.shared(a[:20], b[:20])}


@router.get("/api/six-degrees/challenge")
def sd_challenge():
    return hg.challenge()


# ==================== GOAT QUIZ ====================

@router.get("/goat-quiz")
def goat_quiz(request: Request):
    return render(request, "game_goat_quiz.html", active="goat")


@router.get("/api/goat-quiz")
def goat_quiz_api(seed: int = 0):
    seed = seed or random.randint(1, 10 ** 9)
    q = hg.quiz(seed)
    q["seed"] = seed
    return q
