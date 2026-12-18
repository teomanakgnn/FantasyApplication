"""Virtual GM: /virtual-gm ve /api/virtual-gm/evaluate."""
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from collections import Counter

from services import forecast
from services import game_boards as gb
from services import virtual_gm as vg
from services.nba_pages import nick
from web.core import current_user, render

router = APIRouter()


@router.get("/virtual-gm")
def virtual_gm(request: Request, team: str = ""):
    try:
        ros = vg.rosters() or {}
        fc = forecast.forecast()
    except Exception as exc:                 # ESPN gecici olarak cevap vermezse sayfa yine acilsin
        print(f"virtual gm data failed: {exc}")
        ros, fc = {}, None
    teams = []
    for t in (fc or {}).get("teams", []):
        if t["abbr"] in ros:
            teams.append({"abbr": t["abbr"], "nick": t["nick"], "conf": t["conf"], "w": t["w"], "l": t["l"], "elo": t["elo"],
                          "proj_w": t["proj_w"], "playoffs": t["playoffs"], "title": t["title"], "logo": t["logo"]})
    teams.sort(key=lambda t: t["nick"])
    return render(request, "game_virtual_gm.html", active="vgm", teams=teams, rosters=ros,
                  team=team if team in ros else "", rules={"trades": vg.MAX_TRADES, "side": vg.MAX_SIDE, "slack": vg.VALUE_SLACK,
                                                           "min": vg.MIN_ROSTER, "growth": vg.ROSTER_GROWTH},
                  ready=bool(ros and fc), board=gm_board())


def gm_board():
    """Haftanin en iyi GM hamleleri (sampiyonluk sansindaki artis) ve en cok istenen oyuncular."""
    from services.database import db
    if not db.available:
        return None
    seen, moves = set(), []
    for r in db.game_top(gb.VGM, None, 60, since_days=7):
        d = r["detail"] or {}
        sig = (d.get("team"), tuple(sorted(n for t in d.get("trades") or [] for n in t.get("get") or [])),
               tuple(sorted(n for t in d.get("trades") or [] for n in t.get("give") or [])))
        if sig in seen or not d.get("trades"):
            continue
        seen.add(sig)
        moves.append({"owner": r["owner"], "gain": r["score"], **d})
        if len(moves) == 5:
            break
    wanted = Counter()
    for d in db.game_details(gb.VGM, 7):
        for t in (d or {}).get("trades") or []:
            for n in t.get("get") or []:
                wanted[n] += 1
    return {"moves": moves, "wanted": wanted.most_common(8), "runs": db.game_count(gb.VGM, 7)}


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
    # Takasli her sezon haftanin tablosuna (sonuc sunucuda hesaplandi; istemciye guvenilmez)
    from services.database import db
    if trades and db.available:
        u = current_user(request)
        ros = vg.rosters() or {}
        name = {p["id"]: p["name"] for lst in ros.values() for p in lst}
        detail = {"team": team, "nick": res["nick"], "before": res["before"]["title"], "after": res["after"]["title"],
                  "trades": [{"partner": nick(t.get("partner")), "give": [name.get(str(i), "") for i in t.get("give") or []],
                              "get": [name.get(str(i), "") for i in t.get("get") or []]} for t in trades]}
        if gb.throttle(f"vgm:{gb.player_key(request, u)}", 3):
            db.add_game_score(gb.VGM, gb.day(), u["id"] if u else None, gb.owner(u),
                              round((res["after"]["title"] - res["before"]["title"]) * 100, 1), detail)
    return res
