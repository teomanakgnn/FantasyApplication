"""
Web katmaninin ortak parcalari: sablonlar, oturum, flash mesajlari.

Oturum
------
Giris yapinca rastgele bir anahtar uretilir, veritabaninda yalnizca
ozeti tutulur (services/database.py) ve tarayiciya HttpOnly bir cerez
olarak verilir. JavaScript cereze ulasamaz; URL'de hic gorunmez.

Eski surumde oturum iki yoldan geri yukleniyordu ve ikisi de sorunluydu:
  * localStorage'daki anahtar URL'e yazilip sayfa yenileniyordu - tarayici
    bu yonlendirmeyi engelledigi icin "beni hatirla" hic calismiyordu.
  * "Cihaz izi" (tarayici + ekran + saat dilimi) ile otomatik giris -
    ayni telefonu kullanan iki kisi birbirinin hesabina girebiliyordu.
Ikisi de kaldirildi; cerez bu isi tek basina ve guvenli yapiyor.
"""
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlparse

from fastapi import Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

import config
from services import patreon
from services.database import INTERNAL_REF, db

WEB_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(WEB_DIR / "templates"))

SESSION_COOKIE = "hl_session"
FLASH_COOKIE = "hl_flash"
SOURCE_COOKIE = "hl_src"      # ilk gelis kaynagi (utm / ref / yonlendiren site)
CODE_COOKIE = "hl_code"       # linkle gelen Pro davet kodu
INVITE_COOKIE = "hl_inv"      # bir uyenin kisisel davet linkiyle gelis
SIGNUP_COOKIE = "hl_signup"   # yeni kayit: analitik/reklam donusumu icin tek seferlik
SESSION_MAX_AGE = 30 * 24 * 3600

# Statik dosyalarin onbellek kirici surumu: her acilista degisir.
ASSET_VERSION = str(int(time.time()))

# Yan menu: tek baglantilar ve acilir gruplar. Grup acik baslar: "open" True ise ya da
# icindeki bir sayfadaysan. Kullanicinin actigi/kapattigi gruplar tarayicida hatirlanir.
# Gunluk oyunlar: menude en ustte ve her sayfanin basindaki "Today" seridinde
THEME_COOKIE = "hl_theme"
# ad -> (css dosyasi, html sinifi, tarayici cubugu rengi, Google Fonts aileleri)
THEMES = {
    "program": ("theme-print.css", "th-print", "#EEE7D8",
                "family=Archivo:wdth,wght@62..125,400..800&family=Big+Shoulders+Display:wght@700;800;900&family=DM+Mono:wght@500"),
    "classic": (None, "", "#0B0F17", None),
    "motion": ("theme-motion.css", "th-motion", "#F5F6FA",
               "family=Sora:wght@600;700;800&family=Figtree:wght@400..800"),
    "hardwood": ("theme-hardwood.css", "th-hardwood", "#F2E4CE",
                 "family=Graduate&family=Work+Sans:wght@400..700&family=Saira+Condensed:wght@600;700"),
    "riso": ("theme-riso.css", "th-riso", "#FBFAF6",
             "family=Bricolage+Grotesque:opsz,wght@12..96,400..800&family=Martian+Mono:wght@500"),
}
THEME_LABELS = {"program": "Program", "classic": "Classic", "riso": "Riso", "motion": "Motion", "hardwood": "Hardwood"}
# Secicide sira, kisa tarif ve uc renkli onizleme
THEME_INFO = [
    ("program", "Printed game program", ("#EEE7D8", "#1A150F", "#D4470C")),
    ("hardwood", "On the court", ("#F2E4CE", "#173A63", "#E2671B")),
    ("riso", "Colorful zine", ("#FBFAF6", "#FF48B0", "#0078BF")),
    ("classic", "The original dark look", ("#0B0F17", "#E8ECF4", "#D0112B")),
    ("motion", "Animated (admin preview)", ("#F5F6FA", "#14172B", "#5B4BFF")),
]
PUBLIC_THEMES = {"program", "classic", "hardwood", "riso"}
PREVIEW_THEMES = {"motion"}


def is_admin(user):
    return bool(user and user.get("username") in config.ADMIN_USERNAMES)


def theme_of(request, user):
    name = request.cookies.get(THEME_COOKIE) or "program"
    if name not in THEMES or (name in PREVIEW_THEMES and not is_admin(user)):
        name = "program"
    return name


def _theme_context(request, user):
    name = theme_of(request, user)
    css, cls, color, fonts = THEMES[name]
    return {"theme": name, "theme_css": css, "theme_class": cls, "theme_color": color, "theme_fonts": fonts,
            "alt_theme": name != "classic", "site_admin": is_admin(user),
            "theme_label": THEME_LABELS[name],
            "theme_swatch": next(sw for k, _, sw in THEME_INFO if k == name),
            "theme_choices": [(k, THEME_LABELS[k], note, sw) for k, note, sw in THEME_INFO
                              if k in PUBLIC_THEMES or is_admin(user)]}

DAILY_GAMES = [
    ("daily", "/daily", "Mystery Player"),
    ("grid", "/grid", "3x3 Grid"),
    ("goat", "/goat-quiz", "GOAT Quiz"),
    ("sixdeg", "/six-degrees", "Six Degrees"),
    ("statmatch", "/stat-match", "Stat Match"),
    ("starting5", "/starting-five", "Starting Five"),
    ("pyramid", "/pyramid", "Pyramid"),
    ("eightytwo", "/82-0", "82-0 Challenge"),
]

# "Today" seridi: gunluk oyunlar + gunun kariyeri (menude kariyer "More games" altinda kalir)
TODAY_GAMES = DAILY_GAMES + [("career", "/career", "Daily Career")]

NAV = [
    ("home", "/", "Home"),
    {"key": "daily", "label": "Daily games", "open": True, "items": DAILY_GAMES + [("archive", "/archive", "Past Puzzles")]},
    {"key": "nba", "label": "NBA", "open": True, "items": [
        ("scores", "/nba/scores", "Scores"),
        ("replays", "/nba/replays", "Replay Guide"),
        ("standings", "/nba/standings", "Standings"),
        ("forecast", "/nba/forecast", "Playoff Odds"),
        ("stats", "/nba/stats/players", "Stats"),
        ("teams", "/nba/teams", "Teams"),
        ("injuries", "/injuries", "Injury Report"),
        ("games65", "/nba/65-game-watch", "65-Game Watch"),
    ]},
    {"key": "fantasy", "label": "Fantasy", "items": [
        ("rankings", "/rankings", "Rankings 2026-27"),
        ("waiver", "/waiver-wire", "Waiver Wire"),
        ("trade", "/trade-analyzer", "Trade Analyzer"),
        ("league", "/league", "My League"),
        ("trends", "/trends", "Player Trends"),      # menude yalnizca Pro uyeye (base.html): digerleri kilitli sayfa goruyordu
        ("ou", "/over-under", "Over / Under"),
    ]},
    {"key": "play", "label": "More games", "items": [
        ("career", "/career", "NBA Career"),
        ("auction", "/auction", "NBA Auction"),
        ("vgm", "/virtual-gm", "Virtual GM"),
        ("timemachine", "/time-machine", "Time Machine"),
        ("bracket", "/bracket", "Playoff Bracket"),
    ]},
    {"key": "history", "label": "History", "items": [
        ("history", "/nba/history", "Overview"),
        ("dynasties", "/nba/history/dynasties", "Dynasty Tracker"),
        ("elo", "/nba/history/elo", "Greatest Teams"),
        ("franchises", "/nba/history/franchises", "Franchises"),
        ("playoffs", "/nba/history/playoffs", "Playoff History"),
        ("scorigami", "/nba/history/scorigami", "Scorigami"),
    ]},
]

# ==================== OTURUM ====================

# Ayni oturum anahtari icin her istekte veritabanina gitmemek icin kisa
# sureli bellek: kullanici bilgisi 60 saniye saklanir. Cikis ve plan
# degisikligi bunu hemen temizler.
_user_cache = {}
_USER_TTL = 60


# Uyenin son gorulme zamani: oturum aylarca acik kaldigi icin last_login geri
# donusu olcemiyor. Kullanici basina en fazla 15 dakikada bir yazilir.
_seen_at = {}
_SEEN_EVERY = 900


def _mark_seen(user):
    uid, now = user.get("id"), time.time()
    if not uid or now - _seen_at.get(uid, 0) < _SEEN_EVERY:
        return
    _seen_at[uid] = now
    try:
        db.touch_last_seen(uid)
    except Exception as exc:
        print(f"last_seen failed: {exc}")


# Uyenin dili: tarayicinin Accept-Language basligindan, surec basina uye
# basina bir kez (degistiyse) yazilir. Anket ve ileride e-postalar icin.
_lang_seen = {}


def _note_lang(user, request):
    uid = user.get("id")
    if not uid:
        return
    from services.survey import pick_lang
    lang = pick_lang(request.headers.get("accept-language")) or "en"
    if _lang_seen.get(uid) == lang:
        return
    _lang_seen[uid] = lang
    try:
        db.set_user_lang(uid, lang)
    except Exception as exc:
        print(f"lang failed: {exc}")


def _cached_user(token):
    hit = _user_cache.get(token)
    if hit and time.time() - hit[0] < _USER_TTL:
        return hit[1]
    user = db.validate_session_by_token(token) if token else None
    if user:
        _user_cache[token] = (time.time(), user)
        _mark_seen(user)
    else:
        _user_cache.pop(token, None)
    if len(_user_cache) > 5000:
        _user_cache.clear()
    return user


def forget_user_cache(token=None):
    if token:
        _user_cache.pop(token, None)
    else:
        _user_cache.clear()


def current_user(request: Request):
    """Istegin kullanicisi (veya None). Istek basina bir kez hesaplanir."""
    if hasattr(request.state, "user"):
        return request.state.user
    token = request.cookies.get(SESSION_COOKIE)
    user = _cached_user(token) if token else None
    if user:
        _note_lang(user, request)
    request.state.user = user
    request.state.session_token = token if user else None
    return user


def is_pro(user):
    return bool(user and user.get("is_pro"))


# Reklam yalnizca okunacak icerigi olan sayfalarda: skorlar, mac karti, puan durumu, tahminler, oyuncu ve takim
# sayfalari, tarih. Oyun ekranlari, hesap/giris/yonetim, yasal metinler ve canli odalar reklamsiz: AdSense
# "yayinci icerigi olmayan ekranlarda reklam" saydigi icin siteyi reddediyordu (27.12.2026).
AD_PAGES = {"home", "scores", "replays", "teams", "standings", "forecast", "games65", "injuries", "rankings", "stats",
            "history", "franchises", "dynasties", "playoffs", "scorigami", "elo", "waiver", "about"}


def ads_for(request, user, active):
    """Bu istekte reklam gosterilir mi: AdSense ayarli, Pro ya da yonetici degil, icerik sayfasi."""
    if not config.ADSENSE_CLIENT or is_pro(user) or is_admin(user):
        return None
    path = request.url.path
    if (active or "") not in AD_PAGES or path.startswith(("/admin", "/account", "/login", "/register", "/password", "/auth")) \
            or "/room/" in path:
        return None
    # AEA + Birlesik Krallik + Isvicre: AdSense'in Google izin mesaji (Privacy & messaging) cikar, bizim kutumuz gizlenir
    from services.visits import country
    eu = country(client_ip(request))[0] in EU_CONSENT
    return {"client": config.ADSENSE_CLIENT, "slot": config.ADSENSE_SLOT, "eu": eu}


EU_CONSENT = {"AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT", "LV", "LT", "LU", "MT", "NL",
              "PL", "PT", "RO", "SK", "SI", "ES", "SE", "IS", "LI", "NO", "GB", "CH"}


def set_session_cookie(response, token, remember=True):
    response.set_cookie(
        SESSION_COOKIE, token,
        max_age=SESSION_MAX_AGE if remember else None,
        httponly=True, secure=config.PRODUCTION, samesite="lax", path="/")


def clear_session_cookie(response):
    response.delete_cookie(SESSION_COOKIE, path="/")


def public_host(request: Request):
    """Tarayicinin gordugu alan adi."""
    return request.headers.get("host")


def client_ip(request: Request):
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


# ==================== KAYNAK ====================

def _clean(value, size=40):
    return re.sub(r"[^A-Za-z0-9._-]", "", str(value or ""))[:size].lower()


def remember_source(request: Request, response):
    """
    Ziyaretcinin siteye ilk nereden geldigini 60 gunluk cerezde saklar;
    kayit olursa hesaba yazilir. Boylece "hangi kanal kayit getirdi"
    sorusu GA'ya bagli kalmadan cevaplanabiliyor.

    Oncelik: ?utm_source=... / ?ref=... , yoksa yonlendiren site
    (reddit.com, google.com...). Ilk gelis kazanir, sonra degismez.
    ?code=XYZ ile gelen davet kodu da kayit formuna tasinir.
    """
    q = request.query_params
    # Site ici baglanti etiketi (rel-home-scores...) bir kanal degil: yazilirsa gercek kaynak kaybolur
    ref = q.get("ref") if not re.match(INTERNAL_REF, (q.get("ref") or "").lower()) else None
    inv = re.sub(r"[^a-z0-9]", "", (q.get("inv") or "").lower())[:12]
    if inv and not request.cookies.get(INVITE_COOKIE):
        response.set_cookie(INVITE_COOKIE, inv, max_age=60 * 86400, httponly=True,
                            secure=config.PRODUCTION, samesite="lax", path="/")
    code = re.sub(r"[^A-Za-z0-9_-]", "", q.get("code") or "")[:32]
    if code:
        response.set_cookie(CODE_COOKIE, code.upper(), max_age=30 * 86400, httponly=True,
                            secure=config.PRODUCTION, samesite="lax", path="/")
    if request.cookies.get(SOURCE_COOKIE):
        return
    source = None
    if inv:
        source = f"friend-invite/{_clean(ref)}" if ref else "friend-invite"
    elif q.get("utm_source") or ref:
        parts = [q.get("utm_source") or ref, q.get("utm_medium"), q.get("utm_campaign")]
        source = "/".join(_clean(x) for x in parts if _clean(x))
    else:
        referer = request.headers.get("referer") or ""
        host = urlparse(referer).netloc.lower()
        if host and host != (public_host(request) or "").lower():
            source = "ref:" + _clean(host.removeprefix("www."), 60)
    if source:
        response.set_cookie(SOURCE_COOKIE, source[:120], max_age=60 * 86400, httponly=True,
                            secure=config.PRODUCTION, samesite="lax", path="/")


# ==================== FLASH ====================

def flash(response, message, kind="ok"):
    """
    Bir sonraki sayfada bir kez gosterilecek mesaj.

    Eski surumde "Kaydedildi" gibi mesajlar yazilip hemen sayfa yeniden
    cizildigi icin kullanici hicbirini goremiyordu.
    """
    response.set_cookie(FLASH_COOKIE, quote(json.dumps({"m": message, "k": kind})),
                        max_age=60, httponly=True, secure=config.PRODUCTION,
                        samesite="lax", path="/")
    return response


def pop_flash(request: Request):
    raw = request.cookies.get(FLASH_COOKIE)
    if not raw:
        return None
    try:
        from urllib.parse import unquote
        data = json.loads(unquote(raw))
        request.state.clear_flash = True
        return {"message": str(data.get("m", ""))[:300], "kind": data.get("k", "ok")}
    except Exception:
        request.state.clear_flash = True
        return None


def redirect(url, message=None, kind="ok"):
    response = RedirectResponse(url, status_code=303)
    if message:
        flash(response, message, kind)
    return response


# ==================== SABLON ====================

# Yilbasi penceresi: 1 Ocak 23:59 ABD Dogu saatine kadar (5 saat geride: 2 Ocak 05:00 UTC). Giris, yonetim ve
# canli oda sayfalarinda acilmaz (isi bolmesin).
NEW_YEAR_END = datetime(2027, 1, 2, 5, 0, tzinfo=timezone.utc)
NEW_YEAR_SKIP = re.compile(r"^/(admin|login|register|forgot|reset|verify|auth|share|unsubscribe|survey|account|privacy|terms|api)|^/watch(/|$)|/room/")


def new_year_until(path, now=None):
    """Pencere bu sayfada aciksa bitis ani (ms), degilse None."""
    if (now or datetime.now(timezone.utc)) >= NEW_YEAR_END or NEW_YEAR_SKIP.search(path):
        return None
    return int(NEW_YEAR_END.timestamp() * 1000)


def render(request: Request, template, active=None, status_code=200, **context):
    user = current_user(request)
    context.update({
        "request": request,
        "user": user,
        "pro": is_pro(user),
        "patreon_on": patreon.enabled(),
        "nav": NAV,
        "daily_games": TODAY_GAMES,
        "ads": ads_for(request, user, active),
        "site_verify": {"google": config.GOOGLE_SITE_VERIFICATION, "bing": config.BING_SITE_VERIFICATION},
        # Varsayilan tema "Program"; isteyen tek dugmeyle eski koyu temaya doner (cerezde hatirlanir).
        # Deneme temalari (PREVIEW_THEMES) yalnizca yoneticiye.
        **_theme_context(request, user),
        "active": active,
        "new_year": new_year_until(request.url.path) if status_code == 200 else None,
        "flash": pop_flash(request),
        "asset_version": ASSET_VERSION,
        "ga_id": config.GOOGLE_ANALYTICS_ID,
        "ads_id": config.GOOGLE_ADS_ID,
        "ads_signup_label": config.GOOGLE_ADS_SIGNUP_LABEL,
        # Kayittan sonraki ilk sayfa: donusum olayi bir kez gonderilir
        "signup_event": bool(request.cookies.get(SIGNUP_COOKIE)),
        "site_url": config.SITE_URL.rstrip("/"),
        "puzzles": _puzzles(),
        "streaks": _streaks(user),
        "google_enabled": bool(config.GOOGLE_CLIENT_ID and config.GOOGLE_CLIENT_SECRET),
        "invite": ((user.get("invite_code") or db.invite_code(user["id"])) if user and db.available else None),
    })
    response = templates.TemplateResponse(request, template, context, status_code=status_code)
    if getattr(request.state, "clear_flash", False):
        response.delete_cookie(FLASH_COOKIE, path="/")
    if context["signup_event"]:
        response.delete_cookie(SIGNUP_COOKIE, path="/")
    return response


def _streaks(user):
    """Giris yapan kullanicinin sunucudaki serileri; Mystery Player kendi istatistiginden."""
    if not user or not db.available:
        return None
    try:
        out = db.get_streaks(user["id"])
        mp = db.get_daily_stats(user["id"])
        if mp:
            out["daily_native"] = {"last": int(mp.get("last") or 0), "lastWin": int(mp.get("lastWin") or 0),
                                   "streak": int(mp.get("streak") or 0)}
        return out
    except Exception:
        return None


def _puzzles():
    """Gunluk oyunlarin bugunku numarasi: menude 'bugun oynanmadi' rozeti icin."""
    try:
        from services import career_board, daily_player, eighty_two, game_boards, grid, minigames, pyramid, starting_five
        return {"daily": daily_player.puzzle_number(), "statmatch": minigames.stat_match_number(),
                "starting5": starting_five.puzzle_number(), "eightytwo": eighty_two.puzzle_number(),
                "pyramid": pyramid.puzzle_number(), "grid": grid.puzzle_number(),
                "goat": game_boards.daily_number(), "sixdeg": game_boards.daily_number(),
                "career": career_board.daily_number()}
    except Exception:
        return {}


def login_required(request: Request, next_url=None):
    """Giris yoksa giris sayfasina yonlendirme cevabi, varsa None."""
    if current_user(request):
        return None
    target = next_url or request.url.path
    return redirect(f"/login?next={quote(target)}", "Sign in to continue.", "info")


# ==================== FORMAT ====================

def _num(value, decimals=1):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "-"
    if decimals == 0:
        return f"{number:.0f}"
    return f"{number:.{decimals}f}"


templates.env.filters["num"] = _num
templates.env.filters["faq_entity"] = lambda qa: {"@type": "Question", "name": qa[0],
                                                  "acceptedAnswer": {"@type": "Answer", "text": qa[1]}}
templates.env.globals["min"] = min
# Oyuncu fotografi: kimlikten (ESPN) ESPN headshot adresi
templates.env.globals["face"] = lambda pid, w=110, h=80: (
    f"https://a.espncdn.com/combiner/i?img=/i/headshots/nba/players/full/{pid}.png&w={w}&h={h}" if pid else "/static/img/player.svg")
templates.env.globals["max"] = max
templates.env.globals["coffee_url"] = config.BUYMEACOFFEE_URL
templates.env.globals["support_links"] = config.SUPPORT_LINKS if config.BUYMEACOFFEE_URL else []
