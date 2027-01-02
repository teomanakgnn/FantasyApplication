"""
Oyunlar: gunluk gizemli oyuncu (Wordle tipi) ve playoff tahmin agaci.

Gizemli oyuncu: cevap tarayiciya gitmez, her tahmini sunucu
karsilastirir (services/daily_player.py). Eski Card Connections oyunu
kaldirildi; eski adresler yeni oyuna yonleniyor.

Playoff agaci eskiden paylasim linkindeki ?bracket= degerini hic
temizlemeden JavaScript koduna yaziyordu: hazirlanmis bir link, acan
kisinin tarayicisinda istenen kodu calistirabiliyordu. Artik sunucu
linke hic dokunmuyor; tarayici degeri JSON olarak okuyup yalnizca
bilinen takim adlarini kabul ediyor ve ekrana metin olarak basiyor.
"""
import json

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse

from services import daily_player as daily
from services import minigames
from services import nba_pages
from services import partners
from services import eighty_two as e82
from services import starting_five as sf
from services.nba_season import get_current_season_year, get_season_label, get_season_start_date
from services.win_totals import get_team_identity
from services.database import db
from web.core import client_ip, current_user, is_pro, render
from web.routes.over_under import load_lines

router = APIRouter()


# ==================== GIZEMLI OYUNCU ====================

@router.get("/daily")
def daily_page(request: Request):
    players = daily.search_list()
    user = current_user(request)
    payload = json.dumps({
        "puzzle": daily.puzzle_number(),
        "max": daily.MAX_GUESSES,
        "next_in": daily.seconds_to_next(),
        "players": players,
        "signed_in": bool(user),
        "server_stats": db.get_daily_stats(user["id"]) if user and db.available else None,
    }, ensure_ascii=False).replace("</", "<\\/")
    return render(request, "daily.html", active="daily", payload=payload,
                  ready=bool(players), puzzle=daily.puzzle_number())


def _bad(message, status=400):
    return JSONResponse({"error": message}, status_code=status)


def _check_puzzle(body):
    if int(body.get("puzzle") or 0) != daily.puzzle_number():
        return _bad("A new player is up. Reload the page to play today's puzzle.", 409)
    return None


def _mystery(request, body):
    """(oyuncu, hata cevabi): bugunun oyuncusu ya da arsivden istenen gunun oyuncusu."""
    if body.get("archive"):
        from services import archive
        n = int(body.get("puzzle") or 0)
        day, user = archive.day_of("daily", n), current_user(request)
        if not day:
            return None, _bad("Unknown puzzle.", 404)
        if not user or not archive.is_open("daily", n, is_pro(user)):
            return None, _bad("Older puzzles are part of Pro.", 403)
        answer = daily.stored_answer(day)
    else:
        stale = _check_puzzle(body)
        if stale:
            return None, stale
        answer = daily.answer_for()
    return (answer, None) if answer else (None, _bad("This player is not ready yet. Try again in a minute.", 503))


@router.post("/api/daily/guess")
async def daily_guess(request: Request):
    body = await request.json()
    answer, err = _mystery(request, body)
    if err:
        return err
    guess = daily.player_pool().get(str(body.get("player_id") or ""))
    if not guess:
        return _bad("Pick a player from the list.")
    correct = guess["id"] == answer["id"]
    out = {"player": {"id": guess["id"], "name": guess["name"]},
           "cells": daily.compare(guess, answer), "correct": correct}
    if correct:
        out["answer"] = daily.public_answer(answer)
    else:
        # Ipuclarina uyan olasi cevap sayisi: her tahminin getirdigi bilgi gorunsun
        prev = [str(x) for x in (body.get("prev") or [])][:daily.MAX_GUESSES]
        try:
            out["left"] = daily.possible_left(prev + [guess["id"]], answer)
        except Exception as exc:
            print("daily possible_left failed:", exc)
    return out


@router.post("/api/daily/reveal")
async def daily_reveal(request: Request):
    """Haklar bitince cevabi gosterir: 8 farkli, yanlis tahmin gonderilmeli."""
    body = await request.json()
    answer, err = _mystery(request, body)
    if err:
        return err
    guesses = {str(g) for g in (body.get("guesses") or [])}
    pool = daily.player_pool()
    if len(guesses) < daily.MAX_GUESSES or answer["id"] in guesses or \
            any(g not in pool for g in guesses):
        return _bad("Use all your guesses first.", 403)
    return {"answer": daily.public_answer(answer)}


_STAT_KEYS = ("played", "wins", "streak", "best", "last", "lastWin")


@router.post("/api/daily/stats")
async def daily_stats(request: Request):
    """Giris yapan kullanicinin serisi: her cihazda ayni istatistik."""
    user = current_user(request)
    if not user:
        return _bad("Sign in to keep your streak on every device.", 401)
    body = await request.json()
    try:
        stats = {k: max(0, min(int(body.get(k) or 0), 100000)) for k in _STAT_KEYS}
        dist = [max(0, min(int(x or 0), 100000)) for x in (body.get("dist") or [])][:daily.MAX_GUESSES]
    except (TypeError, ValueError):
        return _bad("Bad stats.")
    stats["dist"] = dist + [0] * (daily.MAX_GUESSES - len(dist))
    db.save_daily_stats(user["id"], stats)
    return {"ok": True}


# ==================== STAT MATCH / TIER LIST ====================

def _json(data):
    return json.dumps(data, ensure_ascii=False).replace("</", "<\\/")


@router.get("/stat-match")
def stat_match(request: Request):
    day = daily.today()
    rounds = minigames.stat_match_rounds(f"statmatch-{day.isoformat()}")
    payload = {"puzzle": minigames.stat_match_number(day), "rounds": rounds,
               "next_in": daily.seconds_to_next(), "signed_in": bool(current_user(request))}
    return render(request, "stat_match.html", active="statmatch", payload=_json(payload),
                  ready=len(rounds) >= 5, puzzle=payload["puzzle"])


@router.get("/api/stat-match/practice")
def stat_match_practice():
    import secrets
    return {"rounds": minigames.stat_match_rounds(secrets.token_hex(8))}


# ==================== PYRAMID ====================

@router.get("/pyramid")
def pyramid_page(request: Request):
    from services import pyramid
    day = daily.today()
    puzzle = pyramid.daily(day)
    payload = {"puzzle": pyramid.puzzle_number(day), "seed": "daily", "next_in": daily.seconds_to_next(),
               "signed_in": bool(current_user(request)), **(pyramid.public(puzzle) if puzzle else {})}
    return render(request, "pyramid.html", active="pyramid", payload=_json(payload), ready=bool(puzzle),
                  puzzle=payload["puzzle"], label=(puzzle or {}).get("label", ""))


@router.get("/api/pyramid/practice")
def pyramid_practice():
    import secrets
    from services import pyramid
    seed = "p-" + secrets.token_hex(8)
    puzzle = pyramid.build(seed)
    if not puzzle:
        return _bad("Could not build a practice pyramid. Try again.")
    return {"seed": seed, **pyramid.public(puzzle)}


@router.post("/api/pyramid/check")
async def pyramid_check(request: Request):
    from services import pyramid
    body = await request.json()
    seed = str(body.get("seed") or "daily")
    puzzle = pyramid.daily() if seed == "daily" else pyramid.build(seed) if seed.startswith("p-") or pyramid.is_past(seed) else None
    if not puzzle:
        return _bad("Unknown puzzle.")
    order = [str(x) for x in (body.get("order") or [])]
    if len(order) != pyramid.N or set(order) != {p["id"] for p in puzzle["players"]}:
        return _bad("Place all ten players first.")
    res = pyramid.check(puzzle, order)
    # Ilk bakis (final: false): yalnizca isaretler, cevap acilmaz; oyuncu bir duzeltme yapip kilitler
    if body.get("final") is False:
        return {"marks": res["marks"], "score": res["score"]}
    return res


@router.get("/tier-list")
def tier_list(request: Request):
    players = minigames.tier_players(200)
    u = current_user(request)
    leagues = 0
    if u:
        try:
            from services.database import db
            leagues = sum(1 for lg in db.list_leagues(u["id"]) if lg["platform"] == "espn") if db.available else 0
        except Exception:
            leagues = 0
    return render(request, "tier_list.html", active="tiers", payload=_json({"players": players}),
                  ready=bool(players), signed_in=bool(u), espn_leagues=leagues)


@router.get("/api/tier-list/rosters")
def tier_list_rosters(request: Request):
    """Kayitli ESPN liglerimdeki takimlarin kadrolari (Tier List filtresi)."""
    u = current_user(request)
    if not u:
        return _bad("Sign in to filter by your leagues.", 401)
    from services.database import db
    from services.league_rosters import league_rosters
    return {"leagues": league_rosters(db.list_leagues(u["id"]) if db.available else [])}


# ==================== NBA KARIYER ====================

def _career_teams():
    """30 takim: ad, logo, renk ve guc (gecen sezon mac basi sayi farki; kariyer oyununda takim gucu)."""
    from services import team_pages as tp
    from services.game_sim import _standings
    from services.nba_season import get_current_season_year
    try:
        st = _standings(get_current_season_year() - 1)
    except Exception:
        st = {}
    out = []
    for t in tp.teams():
        s = st.get(t["abbr"]) or {}
        net = (s.get("pf") or 0) - (s.get("pa") or 0) if s else 0.0
        out.append({"abbr": t["abbr"], "name": t["name"], "nick": t["nick"], "color": t["color"],
                    "logo": f"https://a.espncdn.com/i/teamlogos/nba/500/{(t['abbr'] or '').lower()}.png",
                    "s": round(max(-12.0, min(12.0, net)), 1)})
    return out


@router.get("/career")
def career_page(request: Request):
    from services.career_board import daily_number
    teams = _career_teams()
    payload = {"teams": teams, "signed_in": bool(current_user(request)),
               "daily": {"n": daily_number(), "next_in": daily.seconds_to_next()}}
    return render(request, "career.html", active="career", payload=_json(payload), ready=len(teams) >= 20,
                  partner_ok=partners.career_ok(client_ip(request)))


# ==================== KAZI KAZAN ====================

@router.get("/api/scratch")
def scratch_card(request: Request):
    from services import scratch
    u = current_user(request)
    if not u:
        return _bad("Sign in for a daily scratch card.", 401)
    if not db.available:
        return _bad("Scratch cards are unavailable right now.", 503)
    return scratch.card(db, u["id"])


@router.post("/api/scratch")
def scratch_do(request: Request):
    from services import scratch
    u = current_user(request)
    if not u:
        return _bad("Sign in for a daily scratch card.", 401)
    if not db.available:
        return _bad("Scratch cards are unavailable right now.", 503)
    return scratch.scratch(db, u["id"])


@router.get("/api/scratch/hint")
def scratch_hint(request: Request, game: str = "", span: str = ""):
    from services import scratch
    u = current_user(request)
    if not u or not db.available:
        return {"state": "signed_out"}
    return scratch.lookup(db, u["id"], game, {"span": span})


def _mark_pro(rows):
    """Pro uyelerin satirina isaret; misafir satirlari ("Guest") sayilmaz."""
    names = db.pro_names([r.get("owner") for r in rows if r.get("owner") != "Guest"])
    for r in rows:
        if r.get("owner") in names:
            r["pro"] = True


@router.get("/api/career/leaderboard")
def career_leaderboard(daily_board: int = 0):
    """Tum zamanlar ilk 5 ya da (daily_board=1) bugunku Daily Career ilk 10."""
    from services.career_board import daily_number, public_name
    from services.database import db
    if not db.available:
        return {"top": [], "total": 0}
    n = daily_number()
    rows = db.career_top_daily(n, 10) if daily_board else db.career_top(5)
    top = []
    for r in rows:
        row = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in dict(r).items()}
        row["name"], row["owner"] = public_name(row.get("name")), public_name(row.get("owner"))
        top.append(row)
    _mark_pro(top)
    _, total = db.career_rank_daily(n, 10 ** 9) if daily_board else db.career_rank(10 ** 9, 2)
    out = {"top": top, "total": total or 0, "daily": n if daily_board else None}
    at = db.career_alltime()
    out["alltime"] = {"n": int(at.get("n") or 0), "players": int(at.get("players") or 0), "daily_n": int(at.get("daily_n") or 0)}
    if daily_board:
        best = []
        for r in db.career_top_daily_alltime(5):
            row = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in dict(r).items()}
            row["name"], row["owner"] = public_name(row.get("name")), public_name(row.get("owner"))
            best.append(row)
        _mark_pro(best)
        out["alltime"]["top"] = best
    return out


@router.post("/api/career/claim")
async def career_claim(request: Request):
    """Misafirken bitirilen kariyerler, kayit/giris sonrasi kullanici adina gecer."""
    from services.career_board import clean_ids
    from services.database import db
    u = current_user(request)
    if not u:
        return _bad("Sign in first.", 401)
    if not db.available:
        return _bad("Leaderboard is unavailable right now.", 503)
    body = await request.json()
    ids = clean_ids(body.get("ids") if isinstance(body, dict) else None)
    return {"claimed": db.career_claim(ids, u["id"], u["username"])}


@router.post("/api/career/submit")
async def career_submit(request: Request):
    """Biten kariyer liderlik tablosuna: dogrulanir, puan sunucuda hesaplanir."""
    from services.career_board import validate
    from services.database import db
    from web.core import client_ip
    if not db.available:
        return _bad("Leaderboard is unavailable right now.", 503)
    body = await request.json()
    row, err = validate(body)
    if err:
        return _bad(err)
    ip = client_ip(request) or ""
    if db.career_recent_from_ip(ip, 20) >= 3:
        return _bad("Slow down a little.", 429)
    from services.career_board import daily_number
    u = current_user(request)
    n = daily_number()
    is_daily = isinstance(body, dict) and body.get("daily") == n          # yalnizca bugunun meydan okumasi gunluk tabloya
    row.update({"user_id": u["id"] if u else None, "owner": u["username"] if u else "Guest", "ip": ip[:64],
                "daily": n if is_daily else None})
    out = {}
    if not db.add_career_score(row):
        # Kimlik baskasina ait (eski istemcide gunluk kariyerin kimligi herkese aynisiydi): yeni kimlikle kaydet.
        # Ayni kisinin ikinci gonderimi (cift tiklama) yeni kayit acmaz.
        prev = db.career_id_owner(row["career_id"]) or {}
        same = (prev.get("user_id") == row["user_id"] and row["user_id"] is not None) or \
               (prev.get("user_id") is None and row["user_id"] is None and prev.get("ip") == row["ip"])
        if not same:
            import secrets
            row["career_id"] = secrets.token_hex(10)
            if db.add_career_score(row):
                out["id"] = row["career_id"]
    rank, total = db.career_rank(row["score"], row["ver"])
    out.update({"rank": rank, "total": total, "score": row["score"], "hof": row["hof"], "ver": row["ver"]})
    if row.get("parts"):
        out["parts"] = row["parts"]
    if is_daily:
        out["daily_rank"], out["daily_total"] = db.career_rank_daily(n, row["score"])
        out["daily"] = n
    return out


# ==================== 82-0 ====================

@router.get("/82-0")
def eighty_two(request: Request):
    payload = {"puzzle": e82.puzzle_number(), "config": e82.config(),
               "signed_in": bool(current_user(request))}
    return render(request, "eighty_two.html", active="eightytwo", payload=_json(payload),
                  puzzle=payload["puzzle"], ready=True)


@router.get("/api/82-0/game")
def eighty_two_game(span: int = 1, daily_game: int = 1):
    """Gunluk oyun: tarih + donem uzunlugu tohumlu; pratik: rastgele."""
    import secrets
    seed = f"82-0-{daily.today().isoformat()}" if daily_game else secrets.token_hex(8)
    return {"spins": e82.game(seed, span), "span": span if span in e82.SPANS else 1}


# ==================== STARTING FIVE ====================

@router.get("/starting-five")
def starting_five(request: Request):
    game = sf.view(sf.daily_game_id())
    payload = {"puzzle": sf.puzzle_number(), "game": game, "names": sf.names(),
               "next_in": daily.seconds_to_next(), "signed_in": bool(current_user(request))}
    return render(request, "starting_five.html", active="starting5", payload=_json(payload),
                  puzzle=payload["puzzle"], ready=bool(game))


@router.get("/api/starting-five/random")
def starting_five_random():
    return {"game": sf.view(sf.random_game_id())}


@router.post("/api/starting-five/guess")
async def starting_five_guess(request: Request):
    body = await request.json()
    hits = sf.guess(str(body.get("game") or ""), str(body.get("name") or "")[:80])
    if hits is None:
        return _bad("That game is not available.", 404)
    return {"hits": hits}


@router.post("/api/starting-five/hint")
async def starting_five_hint(request: Request):
    body = await request.json()
    try:
        team, slot = int(body.get("team")), int(body.get("slot"))
    except (TypeError, ValueError):
        return _bad("Pick a hidden starter.")
    initials = sf.hint(str(body.get("game") or ""), team, slot)
    if not initials:
        return _bad("Pick a hidden starter.")
    return {"initials": initials}


@router.post("/api/starting-five/reveal")
async def starting_five_reveal(request: Request):
    body = await request.json()
    teams = sf.reveal(str(body.get("game") or ""))
    if teams is None:
        return _bad("That game is not available.", 404)
    return {"teams": teams}


@router.post("/api/streak")
async def streak_api(request: Request):
    """Gunluk oyun bitti: giris yapan kullanicinin serisini sunucuda isle."""
    user = current_user(request)
    if not user:
        return _bad("Sign in to keep streaks on every device.", 401)
    body = await request.json()
    from web.core import _puzzles
    game = str(body.get("game") or "")
    today = _puzzles().get(game)
    if body.get("sync") and today:
        last, streak = int(body.get("last") or 0), int(body.get("streak") or 0)
        if last in (today, today - 1) and 0 < streak <= last:
            db.sync_streak(user["id"], game, last, streak)
        return {"ok": True}
    if not today or int(body.get("puzzle") or 0) != today:
        return _bad("Unknown game or day.")
    return {"streak": db.bump_streak(user["id"], game, today, int(body.get("seed") or 0))}


@router.get("/card-game")
@router.get("/card-game/play")
def old_card_game():
    return RedirectResponse("/daily", status_code=301)


def _bracket_seeds(order, conf_of):
    """Siralanmis takim kisaltmalarindan {"e": ilk 8, "w": ilk 8}."""
    out = {"e": [], "w": []}
    for abbr in order:
        side = out.get(conf_of.get(abbr))
        if side is not None and len(side) < 8:
            side.append(abbr)
    return out


def _live_order(known):
    """
    Puan durumu sirasi; sezon baslamadiysa, her takim en az bir mac
    oynamadiysa ya da ESPN yanit vermediyse None (Vegas sirasi kullanilir).
    """
    if nba_pages.today_et() < get_season_start_date().date():
        return None      # ESPN yazin gecen sezonun tablosunu gosterir
    try:
        rows = [r for c in nba_pages.standings() for r in c["rows"]]
    except Exception:
        return None
    if {r["abbr"] for r in rows} != known or any(r["w"] + r["l"] == 0 for r in rows):
        return None
    return [r["abbr"] for r in sorted(rows, key=lambda r: r["seed"])]


@router.get("/bracket")
def bracket(request: Request):
    """
    Playoff tahmin agaci. Tohumlar guncel puan durumundan; sezon basinda
    puan durumu yokken Vegas galibiyet baremine gore ilk sekiz. Vegas
    sirasi da gonderilir: tohum tasimayan eski linkler ona gore kuruldu.
    """
    season = get_current_season_year()
    identity = get_team_identity()
    rows = sorted(load_lines(season), key=lambda r: -r["line"])
    teams, conf_of = {}, {}
    for r in rows:
        conf_of[r["team"]] = {"East": "e", "West": "w"}.get((r.get("conf") or "")[:4])
        teams[r["team"]] = {"name": r["team_name"], "abbr": r["team"], "conf": conf_of[r["team"]],
                            "short": identity.get(r["team"], {}).get("short") or r["team_name"]}
    vegas = _bracket_seeds([r["team"] for r in rows], conf_of)
    order = _live_order(set(teams))
    seeds = _bracket_seeds(order, conf_of) if order else vegas
    return render(request, "bracket.html", active="bracket", teams=teams, seeds=seeds, vegas=vegas,
                  live=bool(order), year=season, season=get_season_label(season))
