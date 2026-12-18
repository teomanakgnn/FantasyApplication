"""Virtual GM: /virtual-gm ve /api/virtual-gm/evaluate."""
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from services import forecast
from services import virtual_gm as vg
from services.nba_pages import nick
from web.core import render

router = APIRouter()


@router.get("/virtual-gm")
def virtual_gm(request: Request, team: str = ""):
    ros = vg.rosters() or {}
    fc = forecast.forecast()
    teams = []
    for t in (fc or {}).get("teams", []):
        if t["abbr"] in ros:
            teams.append({"abbr": t["abbr"], "nick": t["nick"], "conf": t["conf"], "w": t["w"], "l": t["l"], "elo": t["elo"],
                          "proj_w": t["proj_w"], "playoffs": t["playoffs"], "title": t["title"], "logo": t["logo"]})
    teams.sort(key=lambda t: t["nick"])
    return render(request, "game_virtual_gm.html", active="vgm", teams=teams, rosters=ros,
                  team=team if team in ros else "", rules={"trades": vg.MAX_TRADES, "side": vg.MAX_SIDE, "slack": vg.VALUE_SLACK,
                                                           "min": vg.MIN_ROSTER, "growth": vg.ROSTER_GROWTH},
                  ready=bool(ros and fc))


@router.post("/api/virtual-gm/evaluate")
async def evaluate(request: Request):
    try:
        body = await request.json()
    except ValueError:
        return JSONResponse({"error": "Bad request."}, status_code=400)
    team = str(body.get("team") or "")[:6]
    trades = body.get("trades") or []
    if not isinstance(trades, list):
        return JSONResponse({"error": "Bad request."}, status_code=400)
    err, res = vg.evaluate(team, trades[:vg.MAX_TRADES + 1])
    if err:
        return JSONResponse({"error": err}, status_code=422)
    for k in ("before", "after"):
        res[k] = {a: float(b) for a, b in res[k].items()}
    for p in res["partners"]:
        for k in ("before", "after"):
            p[k] = float(p[k])
    return res
