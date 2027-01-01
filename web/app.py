"""
HoopLife NBA - web uygulamasi (FastAPI).

Calistirma:  uvicorn web.app:app --host 0.0.0.0 --port 8000

Streamlit'ten neden cikildi: her tiklama butun sayfayi sunucuda bastan
calistiriyor, ilk acilis 11-15 saniye suruyor, uygulama ABD'de calisip
Londra'daki veritabanina her sorguda okyanus asiyordu; mobil menu, geri
tusu ve adres cubugu gibi temel web davranislari da elle taklit
ediliyordu. Burada her sayfa normal bir web sayfasi: dogrudan adresi
var, geri tusu calisiyor, etkilesim tarayicida.
"""
import os
import threading
import time
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.exceptions import HTTPException
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import RedirectResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

import config
from utils.console import configure_console_encoding
from services import visits
from web.core import (SESSION_COOKIE, WEB_DIR, _cached_user, client_ip, public_host,
                      remember_source, render)

ME_COOKIE = "hl_me"     # yonetici tarayicisi: ziyaretci sayimina girmez

configure_console_encoding()

app = FastAPI(title="HoopLife NBA", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1024)
app.mount("/static", StaticFiles(directory=str(WEB_DIR / "static")), name="static")

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@app.middleware("http")
async def canonical_host(request: Request, call_next):
    """Fly'in kendi adresi (hooplife-nba.fly.dev) ana alan adina kalici yonlenir: Google'da kopya icerik olmasin."""
    host = (request.headers.get("host") or "").split(":")[0].lower()
    if config.PRODUCTION and host.endswith(".fly.dev") and request.url.path != "/healthz":
        target = config.SITE_URL.rstrip("/") + request.url.path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(target, 301)
    return await call_next(request)


@app.middleware("http")
async def security(request: Request, call_next):
    """
    Durum degistiren isteklerde koken kontrolu (CSRF).

    Oturum cerezi SameSite=Lax; ek olarak Origin/Referer bu sitenin degilse
    POST reddedilir. Baska bir sitedeki form kullanicinin adina islem
    yapamaz.
    """
    if request.method not in SAFE_METHODS and not request.url.path.startswith("/api/draft-feed/"):
        origin = request.headers.get("origin") or request.headers.get("referer")
        if origin:
            host = urlparse(origin).netloc
            if host and host != public_host(request):
                return PlainTextResponse("Cross-site request blocked.", status_code=403)

    started = time.time()
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    path = request.url.path
    if path.startswith("/static/"):
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif request.method == "GET" and not path.startswith(("/api/", "/healthz")):
        remember_source(request, response)
        _count_visit(request, response)
    elapsed = time.time() - started
    if elapsed > 2:
        print(f"slow request {request.method} {request.url.path} {elapsed:.1f}s")
    return response


def _count_visit(request, response):
    """
    Ziyaretci paneli icin sayfa gorunumu (services/visits.py). Yonetici
    sayilmaz: giris yapmis yonetici tarayicisina kalici bir isaret cerezi
    alir; cikis yapsa da o tarayici sayim disi kalir.
    """
    if response.status_code != 200 or "text/html" not in response.headers.get("content-type", ""):
        return
    if request.url.path.startswith(("/admin/", "/account", "/unsubscribe")):
        return
    if request.cookies.get(ME_COOKIE):
        return
    token = request.cookies.get(SESSION_COOKIE)
    user = _cached_user(token) if token else None
    if user and user.get("username") in config.ADMIN_USERNAMES:
        response.set_cookie(ME_COOKIE, "1", max_age=5 * 365 * 86400, httponly=True,
                            secure=config.PRODUCTION, samesite="lax", path="/")
        return
    visits.record(request, client_ip(request))


# ==================== SAYFALAR ====================

from web.routes import (account, auction, auth, chat, ez_room, games, grid, history, history_games, home, injuries, league,  # noqa: E402
                        nba, outreach, over_under, players, stats, survey, trade, trends, virtual_gm, watch,
                        watchlist)

for module in (home, nba, stats, virtual_gm, history, history_games, auth, account, watchlist, over_under, games, grid, ez_room, auction,
               injuries, trade, league, trends, outreach, players, watch, survey, chat):
    app.include_router(module.router)


# Kaldirilan draft sayfalari (sezon basladi): eski linkler ve Google kayitlari
# siralamaya gitsin, 404 olmasin.
@app.get("/mock-draft", include_in_schema=False)
@app.get("/draft-strategy", include_in_schema=False)
def _retired_draft_pages():
    return RedirectResponse("/rankings", 301)


@app.get("/healthz", include_in_schema=False)
def healthz():
    """
    Sunucu (Fly.io) yeni surume trafigi ancak burasi 200 donunce verir. Isinma
    bitene kadar (en fazla 100 sn) 503: boylece her yayindan sonraki ilk
    ziyaretci ESPN verisinin cekilmesini beklemek zorunda kalmiyor.
    """
    if _WARM_DONE.is_set() or config.flag("SKIP_WARMUP") or time.time() - _STARTED > 100:
        return {"ok": True}
    return JSONResponse({"ok": False, "warming": True}, status_code=503)


PUBLIC_PAGES = ["/", "/nba/scores", "/nba/standings", "/nba/forecast", "/nba/65-game-watch", "/nba/simulations",
                "/nba/history", "/nba/history/dynasties", "/nba/history/elo", "/nba/history/franchises", "/nba/history/playoffs",
                "/nba/history/scorigami", "/time-machine", "/six-degrees", "/goat-quiz", "/virtual-gm",
                "/nba/stats/teams", "/nba/stats/teams?view=advanced", "/nba/stats/teams?view=four", "/nba/stats/players", "/waiver-wire", "/over-under", "/bracket",
                "/injuries", "/trade-analyzer", "/league", "/daily", "/stat-match", "/starting-five", "/82-0", "/pyramid", "/grid", "/career", "/auction", "/tier-list", "/rankings", "/about", "/contact", "/privacy", "/terms"] + (["/support"] if config.BUYMEACOFFEE_URL else [])


@app.get("/privacy", include_in_schema=False)
def privacy(request: Request):
    return render(request, "legal.html", page="privacy")


@app.get("/about", include_in_schema=False)
def about(request: Request):
    return render(request, "about.html", active="about", page="about")


@app.get("/support", include_in_schema=False)
def support(request: Request):
    """Destek (bahsis) sayfasi. Odeme hesabi baglanana kadar yalnizca yonetici onizler."""
    from web.core import current_user, is_admin, redirect
    if not config.BUYMEACOFFEE_URL and not is_admin(current_user(request)):
        return redirect("/about")
    return render(request, "support.html", active="support")


@app.get("/contact", include_in_schema=False)
def contact(request: Request):
    return render(request, "about.html", active="contact", page="contact")


@app.get("/terms", include_in_schema=False)
def terms(request: Request):
    return render(request, "legal.html", page="terms")


@app.get("/manifest.webmanifest", include_in_schema=False)
def manifest():
    """Ana ekrana ekle (PWA): uygulama gibi tam ekran acilir."""
    return JSONResponse({
        "name": "HoopLife NBA", "short_name": "HoopLife", "id": "/", "start_url": "/?ref=pwa", "scope": "/",
        "display": "standalone", "background_color": "#0B0F17", "theme_color": "#0B0F17",
        "description": "NBA scores, box scores with shot charts, fantasy stats and daily NBA games.",
        "icons": [
            {"src": "/static/img/logo.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": "/static/img/logo-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": "/static/img/logo-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
        "shortcuts": [
            {"name": "Scores", "url": "/nba/scores?ref=pwa"},
            {"name": "Mystery Player", "url": "/daily?ref=pwa"},
            {"name": "My League", "url": "/league?ref=pwa"},
        ],
    }, media_type="application/manifest+json")


# Bilerek hicbir seyi onbellege almiyor: skorlar hep taze. Gorevi sitenin
# "yuklenebilir uygulama" sayilmasi (bazi tarayicilar fetch dinleyicisi istiyor).
_SW = """self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', () => {});
"""


@app.get("/sw.js", include_in_schema=False)
def service_worker():
    return PlainTextResponse(_SW, media_type="application/javascript",
                             headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


@app.get("/ads.txt", include_in_schema=False)
def ads_txt():
    """AdSense yetkili satici kaydi (ADSENSE_CLIENT ayarliysa)."""
    pub = (config.ADSENSE_CLIENT or "").replace("ca-", "")
    if not pub:
        return PlainTextResponse("", status_code=404)
    return PlainTextResponse(f"google.com, {pub}, DIRECT, f08c47fec0942fa0\n")


@app.get("/robots.txt", include_in_schema=False)
def robots():
    base = config.SITE_URL.rstrip("/")
    # Yapay zeka asistanlari ve arama botlari acikca davetli (ChatGPT, Claude,
    # Perplexity, Gemini, Copilot/Bing). Kisitlamalar herkes icin ayni.
    ai = "".join(f"User-agent: {b}\nAllow: /\n\n" for b in (
        "GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "Claude-User",
        "PerplexityBot", "Perplexity-User", "Google-Extended", "Applebot-Extended", "Bingbot"))
    return PlainTextResponse(
        ai + "User-agent: *\nAllow: /\n"
        "Disallow: /api/\nDisallow: /account\nDisallow: /watchlist\n"
        "Disallow: /reset-password\nDisallow: /admin/\nDisallow: /unsubscribe\n"
        f"\nSitemap: {base}/sitemap.xml\n")


def _extra_pages():
    """Oyuncu sayfalari ve sezonun biten maclari (Google'in bulmasi icin). Punt
    siralamalari ayni sayfanin sorgulu hali (canonical /rankings), haritaya konmuyor."""
    from services.nba_pages import indexed_games
    from services.team_pages import sitemap_paths as team_paths
    from services import history as hs
    hist = [f"/nba/history/franchises/{f['key']}" for f in hs.franchises()]
    hist += [f"/nba/history/playoffs?season={s}" for s in hs.seasons_with_playoffs()[1:]]
    return players.sitemap_paths() + team_paths() + hist + [path for path, _ in indexed_games()]


@app.get("/llms.txt", include_in_schema=False)
def llms():
    """Yapay zeka asistanlari icin site ozeti (llmstxt.org)."""
    base = config.SITE_URL.rstrip("/")
    return PlainTextResponse(f"""# HoopLife NBA

> NBA scores, box scores with team and player shot charts, standings, player stats and game logs for the
> 2026-27 season, plus fantasy basketball tools (9-cat rankings, trade analyzer, ESPN/Yahoo league tools),
> an NBA injury report and daily NBA games. Free to use; a free account saves leagues, picks and streaks.

## NBA scores and stats (2026-27 season)
- [NBA scores today]({base}/nba/scores): every game of the day with live and final scores; any date via ?date=YYYY-MM-DD.
- [Game pages]({base}/nba/scores): one page per game - box score, quarter scores, top performers, team and player shot charts, recap.
- [NBA teams]({base}/nba/teams): all 30 teams - roster with stats, schedule and results, team leaders, injury report (e.g. {base}/nba/teams/boston-celtics).
- [NBA standings]({base}/nba/standings): Eastern and Western Conference tables with games behind, home/road, last 10, streak.
- [NBA playoff and title odds]({base}/nba/forecast): the rest of the season simulated 10,000 times with Elo ratings - every team's projected record, #1 seed, top-6, play-in, playoff, Finals and championship chances.
- [65-game watch]({base}/nba/65-game-watch): which stars can still reach the 65 games (20+ minutes) needed for MVP, All-NBA and other awards, and how many more games each can miss.
- Spoiler-free watch ratings: every finished game on the scores page gets a 1-10 rating (closeness, late drama, comebacks, overtime, big nights) with an option to hide scores.
- [NBA team stats]({base}/nba/stats/teams): every team's basic, advanced (offensive/defensive rating, pace) and four-factor stats, seasons since 2002-03.
- [NBA player stats]({base}/nba/stats/players): sortable per-game, totals, per-36 and shooting tables for every player, seasons since 1985-86.
- [Player stats and game logs]({base}/players/victor-wembanyama): 2026-27 season averages, every game this season, fantasy outlook.
- [NBA injury report]({base}/injuries): every injured player by team, updated through the day.
- [Box scores and fantasy scoring]({base}/): yesterday's games with every player scored the way your fantasy league scores; tap a player for his shot chart.

## Fantasy basketball
- [Fantasy basketball waiver wire]({base}/waiver-wire): best pickups this week - players owned in under 50% of ESPN leagues ranked by 9-cat value over the last 7 / 15 days or season, with the hottest adds and per-category filters (STL, BLK, 3PM...).
- [Fantasy basketball rankings 2026-27]({base}/rankings): top 300 for 9-cat leagues; re-rank for punt FT%, FG%, AST, 3PM, PTS, TO.
- [Trade analyzer]({base}/trade-analyzer): who wins a trade, category by category, for 9-cat, 8-cat and points leagues, including 2-for-1 roster-spot math.
- [My League]({base}/league): ESPN and Yahoo league standings, power rankings, weekly expected scores, category projections and matchup predictions.
- [Player trends]({base}/trends): who is rising and falling over the last weeks.

## Daily NBA games
- [Mystery Player]({base}/daily): guess the NBA player in 8 tries (Wordle-style).
- [Stat Match]({base}/stat-match): match two stat lines to two players.
- [Starting Five]({base}/starting-five): name the missing starters of a real playoff game.
- [82-0 Challenge]({base}/82-0): build a five from random teams and eras and try to go 82-0.
- [Pyramid]({base}/pyramid): rank ten NBA players by a stat (e.g. last season's steals) into a 1-2-3-4 pyramid, most at the top.
- [NBA Career]({base}/career): choose-your-path NBA career game - pick your draft team, make offseason decisions, win awards, survive injuries and see your Hall of Fame odds and career earnings.
- [NBA Auction]({base}/auction): live two-player auction game - each side gets $20 to bid on NBA players from every era, build a five, and a judge scores the rosters on talent, shooting, playmaking and defense; play a friend or a bot.
- [3x3 Grid]({base}/grid): name a player who fits both the row and the column (teams, titles, All-Stars, MVPs, career stats); daily grid, tic-tac-toe vs a bot, or a live match against a friend with chat.
- [NBA GOAT Quiz]({base}/goat-quiz): the same 15 NBA history questions for everyone each day, with jokers and a daily leaderboard; unlimited practice mode.
- [Six Degrees of NBA]({base}/six-degrees): connect two famous players (1980 to today) through teammates in as few steps as possible; daily pair with a leaderboard, free play and a link finder.
- [NBA Time Machine]({base}/time-machine): pick two great teams from different eras and simulate a best-of-7 series; see the most-run matchups and who wins them.
- [Virtual GM]({base}/virtual-gm): take over a team, make value-balanced trades and replay the season 4,000 times to see how the playoff and title odds change.
- [Fantasy tier list]({base}/tier-list): drag this season's fantasy players into tiers, download as an image or share a link.
- [NBA playoff bracket]({base}/bracket): pick every playoff series, download the bracket or share the link.
- [NBA over/under win totals]({base}/over-under): preseason Las Vegas win totals for all 30 teams and how each team is tracking.

## NBA history
- [NBA history]({base}/nba/history): every season since 1946-47 with Elo ratings, the greatest and worst teams, the biggest playoff upsets.
- [Dynasties]({base}/nba/history/dynasties), [Elo ratings]({base}/nba/history/elo), [franchise histories]({base}/nba/history/franchises), [playoff brackets by season]({base}/nba/history/playoffs) and [Scorigami]({base}/nba/history/scorigami) (final scores that have happened only once).
""")


def _indexnow_key():
    import hashlib
    return hashlib.sha256((config.SECRET_KEY + "indexnow").encode()).hexdigest()[:32]


@app.get("/{key}.txt", include_in_schema=False)
def indexnow_key(key: str):
    if key != _indexnow_key():
        raise HTTPException(404)
    return PlainTextResponse(key)


def _ping_indexnow(paths=None):
    """Bing/Yandex'e (ChatGPT arama ve Copilot Bing dizinini kullanir) sayfalari bildir."""
    import requests
    base = config.SITE_URL.rstrip("/")
    urls = [base + p for p in (paths if paths is not None else PUBLIC_PAGES + _extra_pages())]
    if not urls:
        return
    try:
        r = requests.post("https://api.indexnow.org/indexnow", timeout=20, json={
            "host": base.split("//", 1)[1], "key": _indexnow_key(), "keyLocation": f"{base}/{_indexnow_key()}.txt",
            "urlList": urls[:10000]})
        print(f"indexnow: {r.status_code} for {len(urls)} urls")
    except Exception as exc:
        print(f"indexnow failed: {exc}")


@app.get("/sitemap.xml", include_in_schema=False)
def sitemap():
    """Google'in tarayacagi herkese acik sayfalar."""
    from datetime import date
    from fastapi.responses import Response
    base = config.SITE_URL.rstrip("/")
    urls = "".join(f"<url><loc>{base}{path}</loc><lastmod>{date.today()}</lastmod></url>"
                   for path in PUBLIC_PAGES + _extra_pages())
    body = ('<?xml version="1.0" encoding="UTF-8"?>'
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>')
    return Response(body, media_type="application/xml")


# ==================== HATALAR ====================

@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)
    title = "Page not found" if exc.status_code == 404 else "Something went wrong"
    return render(request, "error.html", status_code=exc.status_code,
                  title=title, detail=exc.detail if exc.status_code != 404 else None)


@app.exception_handler(Exception)
async def server_error(request: Request, exc: Exception):
    from starlette.requests import ClientDisconnect
    from starlette.responses import Response
    if isinstance(exc, ClientDisconnect):
        # Ziyaretci istek govdesi gelmeden ayrildi (sayfayi kapatti, baglanti koptu): hata degil
        return Response(status_code=499)
    import traceback
    detail = traceback.format_exc()
    print(detail)
    # Yoneticiye e-posta (Resend tanimliysa; ayni hata 15 dk'da bir)
    from services import mailer
    mailer.alert(f"{exc.__class__.__name__} on {request.method} {request.url.path}",
                 f"{request.method} {request.url}" + "\n\n" + detail)
    if request.url.path.startswith("/api/"):
        return JSONResponse({"error": "Server error. Try again."}, status_code=500)
    return render(request, "error.html", status_code=500, title="Something went wrong",
                  detail="The page hit an error. Try again in a moment.")


# ==================== ISITMA ====================

_STARTED = time.time()
_WARM_DONE = threading.Event()


def _warm():
    """
    Pahali verileri acilista arka planda hazirla: sayfalarin gercekten
    istedigi veriler (ana sayfa varsayilan olarak DUNUN maclarini acar;
    eski isinma bugunu hazirliyordu ve ilk ziyaretci 8 sn bekliyordu).
    """
    from datetime import date, timedelta

    def step(name, fn):
        started = time.time()
        try:
            fn()
            print(f"warm-up {name}: {time.time() - started:.1f}s")
        except Exception as exc:
            print(f"warm-up {name} failed: {exc}")

    try:
        from services.database import db
        from services.draft_data import get_draft_board
        from services.espn_api import get_current_team_rosters, get_injuries
        from services.nba_season import get_current_season_year
        from services.win_totals import get_team_identity
        from utils.images import name_to_id_map
        from web import stats
        from web.routes.over_under import load_lines

        step("db", lambda: db.available)
        step("rosters", get_current_team_rosters)

        def home():
            day, _ = stats.resolve_game_day(date.today() - timedelta(days=1))
            games = stats.scoreboard(day) if day else []
            stats.today_table(games, stats.BASE_WEIGHTS)
        step("home", home)
        step("injuries", get_injuries)
        step("teams", get_team_identity)
        step("over/under lines", lambda: load_lines(get_current_season_year()))
        step("draft board", get_draft_board)
        step("season stats", lambda: stats.season_table(stats.BASE_WEIGHTS))
        step("player photos", name_to_id_map)
        from services import daily_player
        step("mystery player", daily_player.answer_for)
        from services.trade_values import players as trade_players
        step("trade values", lambda: trade_players("proj"))
        from services.player_pages import table as player_table
        step("player pages", player_table)
        from services import nba_pages, waiver
        step("game index", nba_pages.refresh_index)
        step("waiver wire", lambda: waiver.board("15"))

        def games_loop():
            """
            Sezon boyunca: biten maclarin sayfalari site haritasina girer ve
            Bing'e (IndexNow) bildirilir; skor ve puan durumu sayfalari da.
            Ilk bildirim yeni surum trafige acildiktan sonra (anahtar dosyasi).
            """
            time.sleep(240)
            if config.PRODUCTION:
                _ping_indexnow()
            from services import game_sim
            while True:
                # Sabah: gunun iki maci 5.000 kez simule edilir (mac baslamadan)
                try:
                    sims = game_sim.daily_run()
                    if sims and config.PRODUCTION:
                        _ping_indexnow(sims + ["/nba/simulations"])
                    game_sim.evaluate()
                except Exception as exc:
                    print(f"game sim failed: {exc}")
                # Mac oncesi yenileme icin daha sik bak (20 dk); diger isler 30 dk'da bir
                for _ in range(3):
                    time.sleep(600)
                    try:
                        from services.nba_pages import today_et
                        game_sim.refresh_before_tip(today_et())
                    except Exception as exc:
                        print(f"sim refresh failed: {exc}")
                try:
                    fresh = nba_pages.refresh_index()
                    if fresh and config.PRODUCTION:
                        _ping_indexnow(fresh + ["/nba/scores", "/nba/standings", "/nba/forecast", "/nba/65-game-watch",
                                                "/waiver-wire", "/"])
                except Exception as exc:
                    print(f"game index failed: {exc}")
                # Tahmin ve 65 mac listesi onbellekte hazir dursun (ziyaretci hesap beklemesin)
                try:
                    from services import forecast
                    forecast.forecast()
                    forecast.games_watch()
                except Exception as exc:
                    print(f"forecast warm failed: {exc}")
                try:
                    from datetime import timedelta
                    from services import watchability
                    from services.nba_pages import today_et
                    watchability.warm([today_et() - timedelta(days=1), today_et()])
                except Exception as exc:
                    print(f"watch rating warm failed: {exc}")
        threading.Thread(target=games_loop, daemon=True).start()
    finally:
        _WARM_DONE.set()


@app.on_event("startup")
def start_warmup():
    if config.flag("SKIP_WARMUP"):
        _WARM_DONE.set()
        return
    threading.Thread(target=_warm, daemon=True).start()
    if config.PRODUCTION:
        from services import watchdog
        watchdog.start(int(os.environ.get("PORT", "8000")))
    # Lig uyarilari: gunde bir e-posta (services/league_digest.py)
    from services import league_digest
    league_digest.start()
    # Uye memnuniyet anketi (SURVEY_START'tan sonra gunluk kota ile)
    from services import survey as member_survey
    member_survey.start()
    # Instagram: gunde iki gonderi (anahtar baglaninca; services/instagram.py)
    from services import instagram
    instagram.start()
