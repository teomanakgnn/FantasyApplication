"""Herkese acik NBA sayfalari: /nba/scores, /nba/game/{id}/{slug}, /nba/standings,
/nba/forecast, /nba/65-game-watch."""
from datetime import date, timedelta

from fastapi import APIRouter, Request
from fastapi.exceptions import HTTPException
from fastapi.responses import RedirectResponse

from services import nba_pages as nb
from services import player_pages as pp
from web import stats
from web.core import current_user, render

router = APIRouter()


def _parse(day):
    try:
        return date.fromisoformat(day)
    except (TypeError, ValueError):
        return None


@router.get("/nba/scores")
def scores(request: Request, date: str = ""):
    today = nb.today_et()
    day = _parse(date) or today
    games = nb.games_on(day)
    # Bugun mac yoksa en yakin gecmis mac gunu (sezon arasi, All-Star tatili)
    if not games and not date:
        for back in range(1, 8):
            games = nb.games_on(today - timedelta(days=back))
            if games:
                day = today - timedelta(days=back)
                break
    from services.database import db
    simmed = db.sim_ids([g["game_id"] for g in games]) if db.available and games else set()
    for g in games:
        g["sim"] = g["game_id"] in simmed
    # Biten maclara spoilersiz izlenme puani (ozetler paralel, bir hafta saklanir)
    finals = [g for g in games if g["final"]]
    if finals:
        from services import watchability
        got = watchability.ratings([g["game_id"] for g in finals])
        for g in finals:
            g["watch"] = got.get(g["game_id"])
    return render(request, "nba_scores.html", active="scores", day=day, today=today, games=games,
                  prev=day - timedelta(days=1), next=day + timedelta(days=1),
                  canonical="/nba/scores" if day == today or not date else f"/nba/scores?date={day.isoformat()}")


@router.get("/nba/replays")
def replays(request: Request, date: str = ""):
    """Spoilersiz izleme rehberi: biten maclar yalnizca izlenme puaniyla (skor ve kazanan yok)."""
    from services import watchability
    today = nb.today_et()
    day = _parse(date)
    if not day:                     # bugun biten mac yoksa dun
        day = today if any(g["final"] for g in nb.games_on(today)) else today - timedelta(days=1)
    finals = [g for g in nb.games_on(day) if g["final"]]
    got = watchability.ratings([g["game_id"] for g in finals], timeout=4)
    for g in finals:
        g["watch"] = got.get(g["game_id"])
    finals.sort(key=lambda g: -((g["watch"] or {}).get("score") or 0))
    # Son 7 gunun en iyileri (bugun haric, secili gun haric)
    week = []
    for back in range(1, 8):
        d = today - timedelta(days=back)
        if d == day:
            continue
        for g in nb.games_on(d):
            if g["final"]:
                week.append(dict(g, day=d))
    got = watchability.ratings([g["game_id"] for g in week], timeout=4)
    best = sorted((dict(g, watch=got.get(g["game_id"])) for g in week if got.get(g["game_id"])),
                  key=lambda g: -g["watch"]["score"])[:8]
    return render(request, "nba_replays.html", active="replays", day=day, today=today, games=finals, best=best,
                  prev=day - timedelta(days=1), next=day + timedelta(days=1) if day < today else None)


@router.get("/nba/game/{game_id}")
def game_short(game_id: str):
    g = _game(game_id)
    return RedirectResponse(g["path"], 301)


def _game(game_id):
    if not game_id.isdigit():
        raise HTTPException(404, "Game not found")
    try:
        g = nb.game(game_id)
    except Exception:
        g = None
    if not g:
        raise HTTPException(404, "Game not found")
    return g


def _rot_colors(away, home):
    """Rotasyon cubuklari: iki takimin ana rengi cok yakinsa (Heat - Hawks) ev sahibi ikinci rengini alir."""
    def rgb(c):
        c = (c or "#9AA6BD").lstrip("#")
        try:
            return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))
        except ValueError:
            return (154, 166, 189)
    dist = lambda x, y: sum((p - q) ** 2 for p, q in zip(rgb(x), rgb(y))) ** 0.5
    hc = home.get("color")
    if dist(away.get("color"), hc) < 90:
        alt = home.get("alt")
        # ikinci renk de yakin ya da cok acik/koyu degilse notr gri
        hc = alt if alt and dist(alt, away.get("color")) >= 90 and 60 < sum(rgb(alt)) / 3 < 235 else "#9AA6BD"
    return {away["abbr"]: away.get("color"), home["abbr"]: hc}


@router.get("/nba/game/{game_id}/{slug}")
def game_page(request: Request, game_id: str, slug: str):
    g = _game(game_id)
    if request.url.path != g["path"]:
        return RedirectResponse(g["path"], 301)
    _, by_slug = pp.table()
    rows = [r for _, lst in g["box"] for r in lst]
    from services.database import db
    sim = db.get_sim(game_id) if db.available else None
    u = current_user(request)
    from services import game_sim
    from services import team_pages as tp
    g["away"]["page"], g["home"]["page"] = tp.path(g["away"]["abbr"]), tp.path(g["home"]["abbr"])
    from services.rotation import rotation
    rot = rotation(game_id) if g.get("started") else None
    if rot:
        rot = dict(rot, colors=_rot_colors(g["away"], g["home"]))
    return render(request, "nba_game.html", active="scores", g=g, sim=sim, rot=rot,
                  sim_record=game_sim.record() if sim and db.available else None,
                  is_admin=bool(u and u.get("username") in __import__("config").ADMIN_USERNAMES),
                  open_ids=None if current_user(request) else stats.top_scorer_ids(rows),
                  player_slug=lambda name: pp.slugify(name or "") if pp.slugify(name or "") in by_slug else None)


@router.get("/nba/teams")
def teams_index(request: Request):
    from services import team_pages as tp
    try:
        confs = nb.standings()
    except Exception:
        confs = []
    return render(request, "nba_teams.html", active="teams", confs=confs, all_teams=tp.teams(), team_of=tp.by_abbr)


@router.get("/nba/teams/{slug}")
def team_page(request: Request, slug: str):
    from services import team_pages as tp
    t = tp.team(slug.lower())
    if not t:
        raise HTTPException(404, "Team not found")
    _, by_slug = pp.table()
    return render(request, "nba_team.html", active="teams", t=t,
                  player_slug=lambda name: pp.slugify(name or "") if pp.slugify(name or "") in by_slug else None)


@router.get("/nba/simulations")
def simulations(request: Request):
    """Butun simulasyonlar ve modelin karnesi (herkese acik). Mac basladiktan sonra
    calistirilanlar tahmin sayilmaz: listede de karnede de yok."""
    from services import game_sim
    from services.database import db
    items = []
    for r in db.all_sims(120) if db.available else []:
        s = r["sim"]
        if s.get("late"):
            continue
        fav_home = s["p_home"] >= 0.5
        items.append({"day": r["day"], "s": s, "fav": s["home"] if fav_home else s["away"],
                      "p_fav": s["p_home"] if fav_home else s["p_away"],
                      "path": f"/nba/game/{r['game_id']}/{nb.game_slug(s['away'], s['home'])}",
                      "away_nick": nb.nick(s["away"]), "home_nick": nb.nick(s["home"])})
    return render(request, "nba_sims.html", active="scores", items=items, rec=game_sim.record() if db.available else None,
                  hit_pts=game_sim.HIT_PTS)


@router.get("/admin/simulations")
def simulations_admin(request: Request):
    """Yonetici: her simulasyonun tahmini ve gercek sonucu, karne."""
    import config

    from services import game_sim
    from services.database import db
    from web.core import login_required, redirect
    gate = login_required(request)
    if gate:
        return gate
    u = current_user(request)
    if not (u and u.get("username") in config.ADMIN_USERNAMES):
        return redirect("/", "Not available.", "error")
    try:
        game_sim.evaluate()          # biten ama henuz degerlendirilmemis maclar
    except Exception as exc:
        print(f"sim evaluate failed: {exc}")
    items = []
    for r in db.all_sims(200) if db.available else []:
        s = r["sim"]
        fav_home = s["p_home"] >= 0.5
        res = s.get("result")
        items.append({"day": r["day"], "s": s, "res": res, "fav": s["home"] if fav_home else s["away"],
                      "p_fav": s["p_home"] if fav_home else s["p_away"],
                      "lead": (s.get("leaders") or [{}])[0],
                      "path": f"/nba/game/{r['game_id']}/{nb.game_slug(s['away'], s['home'])}",
                      "away_nick": nb.nick(s["away"]), "home_nick": nb.nick(s["home"])})
    return render(request, "admin_sims.html", active="account", items=items,
                  rec=game_sim.record() if db.available else None, hit_pts=game_sim.HIT_PTS)


@router.post("/api/admin/sim/{game_id}")
def admin_sim(request: Request, game_id: str):
    """Yonetici: herhangi bir maci simdi simule et (gunluk secimden bagimsiz)."""
    import json

    import config
    from fastapi.responses import JSONResponse

    from services import game_sim
    from services.database import db
    from services.nba_season import get_current_season_year
    u = current_user(request)
    if not (u and u.get("username") in config.ADMIN_USERNAMES):
        return JSONResponse({"error": "Not available."}, 403)
    g = _game(game_id)
    day = g["when"].date() if g["when"] else nb.today_et()
    res = game_sim.simulate(game_id, g["away"]["abbr"], g["home"]["abbr"], get_current_season_year(), day=day)
    if not res:
        return JSONResponse({"error": "Not enough roster data to simulate."}, 400)
    # Mac basladiktan sonra calistirilan simulasyon tahmin sayilmaz (karneye girmez)
    if g["state"] != "pre":
        res["late"] = True
    db.save_sim(game_id, day, json.dumps(res))
    return {"ok": True, "p_home": res["p_home"]}


@router.get("/nba/standings")
def standings(request: Request):
    try:
        confs = nb.standings()
    except Exception:
        confs = []
    from services import team_pages as tp
    for c in confs:
        for r in c["rows"]:
            r["page"] = tp.path(r["abbr"])
    return render(request, "nba_standings.html", active="standings", confs=confs, today=nb.today_et())


@router.get("/nba/story")
@router.get("/nba/story/{day}")
def story_removed(day: str = ""):
    """Gunun hikayesi kaldirildi: eski baglantilar skorlara gider."""
    return RedirectResponse("/nba/scores", status_code=301)


@router.get("/nba/forecast")
def forecast_page(request: Request):
    from services import forecast
    from services import team_pages as tp
    try:
        fc = forecast.forecast()
    except Exception as exc:
        print(f"forecast failed: {exc}")
        fc = None
    confs = []
    if fc:
        for r in fc["teams"]:
            r["page"] = tp.path(r["abbr"])
        confs = [{"name": n, "rows": [r for r in fc["teams"] if r["conf"] == n]} for n in ("East", "West")]
        title = sorted(fc["teams"], key=lambda r: -r["title"])
        fc["contenders"] = [r for r in title if r["title"] >= 0.005][:10]
    return render(request, "nba_forecast.html", active="forecast", fc=fc, confs=confs, today=nb.today_et())


@router.get("/nba/65-game-watch")
def games_watch_page(request: Request):
    from services import forecast
    from services import team_pages as tp
    try:
        gw = forecast.games_watch()
    except Exception as exc:
        print(f"65-game watch failed: {exc}")
        gw = None
    _, by_slug = pp.table() if gw else ({}, {})
    groups = []
    if gw:
        for r in gw["rows"]:
            r["page"] = f"/players/{r['slug']}" if r.get("slug") in by_slug else None
            r["team_page"] = tp.path(r["team"])
        labels = {"danger": "On the edge", "alive": "Still alive", "safe": "Locked in", "out": "Out of the award race"}
        for key in ("danger", "alive", "safe", "out"):
            rows = [r for r in gw["rows"] if r["status"] == key]
            if rows:
                groups.append({"key": key, "name": labels[key], "rows": rows})
    return render(request, "nba_65.html", active="games65", gw=gw, groups=groups, need=forecast.AWARD_GAMES,
                  today=nb.today_et())
