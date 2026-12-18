"""Tarih oyunlari: /time-machine, /six-degrees, /goat-quiz ve API'leri."""
import random
from datetime import date

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse

from services import game_boards as gb
from services import history as hs
from services import history_games as hg
from web.core import current_user, render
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
    from services.database import db
    total = db.tm_total() if db.available else 0
    return render(request, "game_time_machine.html", active="timemachine", A=A, B=B, popular=tm_popular(10), total_runs=total,
                  opts=[{"key": o["key"], "name": o["name"], "active": o["active"], "seasons": o["seasons"]} for o in opts],
                  famous=[(hg.time_machine_team(x[0], x[1]), hg.time_machine_team(x[2], x[3])) for x in hg.FAMOUS[:6]],
                  canonical="/time-machine")


def _tm_label(key_season):
    k, s_ = _parse_ts(key_season)
    t = hg.time_machine_team(k, s_) if k else None
    return t


def tm_popular(limit=10):
    from services.database import db
    if not db.available:
        return []
    out = []
    for r in db.tm_top(limit):
        a, b = _tm_label(r["a"]), _tm_label(r["b"])
        if not a or not b:
            continue
        out.append({"a": a, "b": b, "runs": r["runs"], "a_share": r["a_wins"] / r["runs"] if r["runs"] else 0,
                    "href": f"/time-machine?a={r['a']}&b={r['b']}"})
    return out


@router.post("/api/time-machine/run")
async def time_machine_run(request: Request):
    """Bir seri oynandi: eslesmenin sayaci (siralama a < b; kazanan a ise a_wins artar)."""
    from services.database import db
    try:
        body = await request.json()
    except ValueError:
        return JSONResponse({"error": "bad"}, status_code=400)
    a, b, w = str(body.get("a") or "")[:40], str(body.get("b") or "")[:40], str(body.get("winner") or "")[:40]
    if not _tm_label(a) or not _tm_label(b) or a == b or w not in (a, b) or not db.available:
        return JSONResponse({"error": "bad"}, status_code=400)
    lo, hi = sorted((a, b))
    if not gb.throttle(f"tm:{gb.player_key(request, current_user(request))}:{lo}|{hi}", 2):
        row = db.tm_get(lo, hi) or {"runs": 0, "a_wins": 0}
    else:
        row = db.tm_record(lo, hi, w == lo) or {"runs": 0, "a_wins": 0}
    runs = row["runs"] or 0
    lo_share = (row["a_wins"] / runs) if runs else 0
    return {"runs": runs, "share": lo_share if a == lo else 1 - lo_share}


@router.get("/api/time-machine/team")
def time_machine_team(key: str, season: int):
    t = hg.time_machine_team(key, season)
    if not t:
        return JSONResponse({"error": "not_found"}, status_code=404)
    return t


@router.get("/fan-life")
def fan_life_removed():
    """Your Fan Life kaldirildi: eski baglantilar tarih sayfasina gider."""
    return RedirectResponse("/nba/history", status_code=301)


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


def _sd_daily():
    import random as _r
    c = hg.challenge(_r.Random(gb.daily_seed(salt=17)))
    c["number"] = gb.daily_number()
    return c


@router.get("/api/six-degrees/daily")
def sd_daily(request: Request):
    from services.database import db
    c = _sd_daily()
    mine = db.game_mine(gb.DEGREES, gb.day(), gb.player_key(request, current_user(request))) if db.available else None
    c["mine"] = dict(mine["detail"]) if mine else None
    c["board"] = _sd_board()
    return c


def _sd_board():
    from services.database import db
    b = gb.board(gb.DEGREES)
    if b and db.available:
        rows = db._run("SELECT (detail->>'steps')::int AS steps, COUNT(*) AS n FROM game_scores WHERE game = %s AND day = %s "
                       "GROUP BY 1 ORDER BY 1", (gb.DEGREES, gb.day()), fetch="all") or []
        b["dist"] = [{"steps": r["steps"], "n": r["n"]} for r in rows]
    return b


@router.post("/api/six-degrees/daily")
async def sd_daily_submit(request: Request):
    from services.database import db
    if not db.available:
        return JSONResponse({"error": "Leaderboard is unavailable right now."}, status_code=503)
    try:
        body = await request.json()
    except ValueError:
        return JSONResponse({"error": "bad"}, status_code=400)
    c = _sd_daily()
    steps = gb.check_chain(body.get("chain"), c["a"]["id"], c["b"]["id"])
    if steps is None:
        return JSONResponse({"error": "That chain does not check out."}, status_code=422)
    secs = min(max(int(body.get("secs") or 0), 0), 3600)
    u = current_user(request)
    names = [hg.player(x)["name"] for x in body["chain"]]
    detail = {"steps": steps, "secs": secs, "chain": names}
    added = db.add_game_score(gb.DEGREES, gb.day(), u["id"] if u else None, gb.owner(u), gb.degrees_score(steps, secs),
                              detail, gb.player_key(request, u))
    mine = db.game_mine(gb.DEGREES, gb.day(), gb.player_key(request, u))
    rank, total = db.game_rank(gb.DEGREES, gb.day(), mine["score"]) if mine else (None, None)
    return {"added": added, "rank": rank, "total": total, "mine": dict(mine["detail"]) if mine else detail,
            "best": c["best"], "board": _sd_board()}


# ==================== GOAT QUIZ ====================

@router.get("/goat-quiz")
def goat_quiz(request: Request):
    return render(request, "game_goat_quiz.html", active="goat")


@router.get("/api/goat-quiz")
def goat_practice():
    """Antrenman: rastgele 15 soru, cevaplar tarayicida (skor tablosuna girmez)."""
    q = hg.quiz(random.randint(1, 10 ** 9))
    q["daily"] = False
    return q


def _quiz_board(request):
    from services.database import db
    b = gb.board(gb.QUIZ) or {"top": [], "n": 0}
    b["number"] = gb.daily_number()
    if db.available:
        mine = db.game_mine(gb.QUIZ, gb.day(), gb.player_key(request, current_user(request)))
        b["mine"] = dict(mine["detail"]) if mine else None
        if mine:
            b["rank"], b["total"] = db.game_rank(gb.QUIZ, gb.day(), mine["score"])
        avg = db.game_avg(gb.QUIZ, gb.day(), "correct")
        b["avg"] = round(avg, 1) if avg is not None else None
    return b


@router.get("/api/goat-quiz/board")
def goat_board(request: Request):
    return _quiz_board(request)


def _quiz_finish(request, run):
    """Gunluk quiz bitti: skor sunucunun saydigi dogru sayisi ve suresiyle yazilir."""
    from services.database import db
    import time as _t
    run["done"] = True
    secs = int(_t.time() - run["start"])
    u = current_user(request)
    db.add_game_score(gb.QUIZ, run["day"], u["id"] if u else None, gb.owner(u), gb.quiz_score(run["correct"], secs),
                      {"correct": run["correct"], "secs": secs}, run["key"])
    return _quiz_board(request)


@router.post("/api/goat-quiz/daily/start")
def goat_daily_start(request: Request):
    """Gunun quiz'i: herkese ayni sorular; cevaplar sunucuda kalir, her soru sirayla kontrol edilir."""
    from services.database import db
    import time as _t
    if not db.available:
        return JSONResponse({"error": "The daily quiz is unavailable right now. Try practice mode."}, status_code=503)
    key = gb.player_key(request, current_user(request))
    if db.game_mine(gb.QUIZ, gb.day(), key):
        return {"played": True, "board": _quiz_board(request)}
    run = _QUIZ_RUNS.get(key)
    if run and run["day"] == gb.day() and run["done"]:
        return {"played": True, "board": _quiz_board(request)}
    quiz = hg.quiz(gb.daily_seed())
    run = {"day": gb.day(), "key": key, "quiz": quiz, "pos": 0, "correct": 0, "cur": None, "spare": 0,
           "start": _t.time(), "q_start": _t.time(), "done": False, "jokers": {"half", "skip", "time"}}
    for k in [k for k, r in _QUIZ_RUNS.items() if r["day"] != gb.day()]:
        _QUIZ_RUNS.pop(k, None)
    _QUIZ_RUNS[key] = run
    return {"played": False, "number": gb.daily_number(), "questions": [{"q": q["q"], "o": q["o"]} for q in quiz["questions"]]}


_QUIZ_RUNS = {}


def _quiz_run(request):
    run = _QUIZ_RUNS.get(gb.player_key(request, current_user(request)))
    if not run or run["done"] or run["day"] != gb.day():
        return None
    return run


def _current(run):
    return run["cur"] or run["quiz"]["questions"][run["pos"]]


@router.post("/api/goat-quiz/daily/answer")
async def goat_daily_answer(request: Request):
    import time as _t
    run = _quiz_run(request)
    if not run:
        return JSONResponse({"error": "This run has ended. Reload to see the board."}, status_code=409)
    try:
        body = await request.json()
    except ValueError:
        body = {}
    q = _current(run)
    limit = 30 + run.get("extra", 0) + 6      # +15 jokeri o soruya; 6 sn ag gecikmesi payi
    late = _t.time() - run["q_start"] > limit
    ok = not late and str(body.get("a") or "") == q["a"]
    out = {"correct": ok, "answer": q["a"], "x": q.get("x")}
    if ok:
        run["correct"] += 1
        run["pos"] += 1
        run["cur"] = None
        run["q_start"] = _t.time()
        run["extra"] = 0
        if run["pos"] >= len(run["quiz"]["questions"]):
            out["board"] = _quiz_finish(request, run)
            out["done"] = True
    else:
        out["board"] = _quiz_finish(request, run)
        out["done"] = True
    return out


@router.post("/api/goat-quiz/daily/joker")
async def goat_daily_joker(request: Request):
    import random as _r
    run = _quiz_run(request)
    if not run:
        return JSONResponse({"error": "This run has ended."}, status_code=409)
    try:
        body = await request.json()
    except ValueError:
        body = {}
    kind = str(body.get("kind") or "")
    if kind not in run["jokers"]:
        return JSONResponse({"error": "Joker already used."}, status_code=409)
    run["jokers"].discard(kind)
    q = _current(run)
    if kind == "half":
        wrong = [o for o in q["o"] if o != q["a"]]
        return {"remove": _r.sample(wrong, 2)}
    if kind == "skip":
        spare = run["quiz"]["spare"]
        if not spare:
            return JSONResponse({"error": "No spare question."}, status_code=409)
        run["cur"] = spare[0]
        import time as _t
        run["q_start"] = _t.time()
        run["extra"] = 0
        return {"q": spare[0]["q"], "o": spare[0]["o"]}
    run["extra"] = 15             # +15 saniye: bu sorunun suresi uzar
    return {"ok": True}
