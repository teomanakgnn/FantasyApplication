"""
HoopLife Pro: /pro (tanitim ve abonelik), Patreon baglama ve webhook, /archive (gecmis bulmacalar),
/career/history (uyenin biten kariyerleri).
"""
import hmac
import json
import secrets

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

import config
from services import archive, career_board, daily_player, grid, patreon, pyramid, starting_five
from services.database import db
from web.core import current_user, forget_user_cache, is_pro, login_required, redirect, render
from web.plans import PRO_FEATURES, PRO_PRICE

router = APIRouter()
STATE_COOKIE = "hl_pstate"
FREE_CAREERS = 3


@router.get("/pro")
def pro_page(request: Request):
    return render(request, "pro.html", active="pro", features=PRO_FEATURES, price=PRO_PRICE,
                  patreon_url=config.PATREON_URL, archive_total=archive.total())


# ==================== PATREON ====================

@router.get("/auth/patreon")
def patreon_start(request: Request):
    gate = login_required(request, "/pro")
    if gate:
        return gate
    if not patreon.enabled():
        return redirect("/pro", "Subscriptions are not open yet.", "info")
    state = secrets.token_urlsafe(24)
    response = RedirectResponse(patreon.authorize_url(state), status_code=303)
    response.set_cookie(STATE_COOKIE, state, max_age=900, httponly=True, secure=config.PRODUCTION, samesite="lax", path="/")
    return response


@router.get("/auth/patreon/callback")
def patreon_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    def done(message, kind="ok"):
        response = redirect("/pro", message, kind)
        response.delete_cookie(STATE_COOKIE, path="/")
        return response

    user = current_user(request)
    if not user or not patreon.enabled():
        return done("Sign in first, then connect Patreon.", "error")
    if error:
        return done("Patreon was not connected.", "info")
    saved = request.cookies.get(STATE_COOKIE) or ""
    if not code or not saved or not hmac.compare_digest(state.encode(), saved.encode()):
        return done("That Patreon link expired. Try again.", "error")
    try:
        pid, until = patreon.fetch_member(code)
    except Exception as exc:
        print(f"patreon connect failed: {exc.__class__.__name__}")
        return done("Could not reach Patreon. Try again in a minute.", "error")
    if not db.link_patreon(user["id"], pid, until):
        return done("Could not save the connection. Try again.", "error")
    forget_user_cache()
    if until:
        return done("Patreon connected. You have Pro, thank you!")
    return done("Patreon connected. Join the membership there and Pro switches on by itself.", "info")


@router.post("/account/patreon/unlink")
def patreon_unlink(request: Request):
    user = current_user(request)
    if not user:
        return redirect("/login")
    db.unlink_patreon(user["id"])
    forget_user_cache()
    return redirect("/pro", "Patreon disconnected from HoopLife. To stop paying, cancel the membership on Patreon.", "info")


@router.post("/api/patreon/webhook")
async def patreon_webhook(request: Request):
    """Uyelik basladi, yenilendi, degisti ya da bitti. Imza tutmuyorsa hicbir sey yapilmaz."""
    raw = await request.body()
    if len(raw) > 200_000 or not patreon.valid_signature(raw, request.headers.get("x-patreon-signature") or ""):
        return JSONResponse({"error": "bad signature"}, status_code=403)
    try:
        hit = patreon.from_webhook(request.headers.get("x-patreon-event") or "", json.loads(raw))
    except (ValueError, TypeError, AttributeError):
        return JSONResponse({"error": "bad body"}, status_code=400)
    if hit:
        # Hesap bagli degilse satir degismez: uye baglaninca durum Patreon'dan okunur
        saved = await run_in_threadpool(db.set_patreon_until, *hit)
        if saved is None:
            return JSONResponse({"error": "try again"}, status_code=503)        # Patreon tekrar gonderir
        forget_user_cache()
    return {"ok": True}


# ==================== ARSIV ====================

@router.get("/archive")
def archive_page(request: Request):
    pro = is_pro(current_user(request))
    return render(request, "archive.html", active="archive", games=archive.listing(pro), total=archive.total())


@router.get("/archive/{game}/{n}")
def archive_game(request: Request, game: str, n: int):
    day = archive.day_of(game, n)
    if not day:
        raise HTTPException(404, "Puzzle not found")
    gate = login_required(request)
    if gate:
        return gate
    if not archive.is_open(game, n, is_pro(current_user(request))):
        return redirect("/pro", "Older puzzles are part of Pro. Yesterday's are free.", "info")
    base = {"puzzle": n, "archive": True, "signed_in": True, "next_in": 0}
    if game == "daily":
        players = daily_player.search_list()
        ready = bool(players) and bool(daily_player.stored_answer(day))
        payload, name = {**base, "max": daily_player.MAX_GUESSES, "players": players, "server_stats": None}, "daily.html"
    elif game == "grid":
        g = grid.daily(day)
        ready = bool(g)
        payload, name = {**base, "mode": "home", "daily": grid.public(g) if g else None, "guesses": grid.GUESSES}, "grid.html"
    elif game == "starting5":
        view = starting_five.view(starting_five.daily_game_id(day))
        ready = bool(view)
        payload, name = {**base, "game": view, "names": starting_five.names()}, "starting_five.html"
    else:
        puzzle = pyramid.daily(day)
        ready = bool(puzzle)
        payload, name = {**base, "seed": f"pyramid-{day.isoformat()}", **(pyramid.public(puzzle) if puzzle else {})}, "pyramid.html"
    data = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    return render(request, name, active="archive", payload=data, ready=ready, puzzle=n, room=None, label="", archive_day=day)


# ==================== KARIYERLERIM ====================

@router.get("/career/history")
def career_history(request: Request):
    gate = login_required(request)
    if gate:
        return gate
    user = current_user(request)
    pro = is_pro(user)
    stats = db.career_totals(user["id"]) or {}
    rows = db.careers_of(user["id"], 200 if pro else FREE_CAREERS)
    for r in rows:
        r["name"] = career_board.public_name(r["name"])
    return render(request, "career_history.html", active="career", t=stats, rows=rows, free_limit=FREE_CAREERS)
