"""
Instagram: her gun iki otomatik gonderi.

  recap  16:00 UTC (11:00 ET): dun gecenin en iyi 4 performansi ve tum skorlar (ET tarihi).
                               Mac yoksa (yaz, All-Star arasi) gunun digeri bulmaca gonderisi.
  puzzle 00:30 UTC (19:30 ET): yeni gunun bulmacasi (Londra gunu 00:00 UTC'de degisir).
                               Cift gunler 3x3 Grid kategorileri, tek gunler Mystery Player
                               ipuclari ve dunun cevabi. Cevap asla gosterilmez.

Gorsel /ig/{gun}/{slot}.jpg adresinden herkese acik: Instagram resmi bu adresten ceker.

Yayin Instagram API ile (Instagram Login; graph.instagram.com). Anahtar /admin/instagram'dan
yapistirilir (app_settings "ig_token") ya da IG_ACCESS_TOKEN secret'i. Uzun omurlu anahtar 60 gun
gecerli, 6 gunde bir kendiliginden yenilenir. Facebook sayfa anahtari (EAA...) da olur: o zaman
graph.facebook.com ve IG_USER_ID kullanilir.

Ayni gun ve slot iki kez gonderilmez: app_settings'te "ig_post:{gun}:{slot}" anahtari atomik
olarak alinir. Yayindan once dusen deneme (gorsel kabul edilmedi vb.) en fazla 3 kez tekrarlanir;
yayin cagrisi gittikten sonraki hata tekrarlanmaz (cift gonderi olmasin).
"""
import io
import json
import os
import threading
import time
from datetime import date, datetime, timedelta, timezone

import requests
from PIL import Image, ImageDraw

import config
from services.database import db
from utils.share_card import BG, CARD, DIM, LINE, MUTED, TEXT, _brand, _font, _logo

W, H = 1080, 1350
M = 48
ACCENT = (255, 128, 64)
WIN = (232, 236, 244)
SLOTS = {"recap": (16, 0), "puzzle": (0, 30)}
WINDOW_H = 3                       # slot saatinden sonra bu kadar saat icinde gonderilir (makine yeniden baslarsa)
MAX_TRIES = 3
REFRESH_DAYS = 6
LOGO = "https://a.espncdn.com/i/teamlogos/nba/500/{}.png"
HEADSHOT = "https://a.espncdn.com/i/headshots/nba/players/full/{}.png"
TAGS = "#NBA #Basketball #Hoops"
POS = {"PG": "Point guard", "SG": "Shooting guard", "G": "Guard", "SF": "Small forward", "PF": "Power forward",
       "F": "Forward", "C": "Center", "G-F": "Guard-forward", "F-C": "Forward-center", "F-G": "Guard-forward",
       "C-F": "Forward-center"}

_BUILT = {}
_LOCK = threading.Lock()


def _site():
    return config.SITE_URL.rstrip("/")


def _short_site():
    return _site().split("//", 1)[-1].removeprefix("app.").removeprefix("www.")


def utc_today():
    return datetime.now(timezone.utc).date()


# ==================== CIZIM YARDIMCILARI ====================

def _fit(draw, text, weight, size, max_w, min_size=18):
    """Yazi max_w'ye sigana kadar kuculur."""
    while size > min_size and draw.textlength(text, font=_font(weight, size)) > max_w:
        size -= 2
    return _font(weight, size)


def _wrap(draw, text, font, max_w):
    words, lines, cur = text.split(), [], ""
    for w in words:
        nxt = (cur + " " + w).strip()
        if draw.textlength(nxt, font=font) <= max_w or not cur:
            cur = nxt
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _paste(canvas, img, x, y):
    if img:
        canvas.paste(img, (int(x), int(y)), img)


def _canvas(title, subtitle):
    canvas = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(canvas)
    brand = _brand(64)
    tx = M
    if brand:
        _paste(canvas, brand, M, 46)
        tx = M + brand.width + 22
    draw.text((tx, 48), title, font=_fit(draw, title, "ExtraBold", 46, W - tx - M), fill=TEXT)
    draw.text((tx, 104), subtitle, font=_font("Medium", 26), fill=MUTED)
    return canvas, draw


def _footer(draw, left):
    draw.line((M, H - 84, W - M, H - 84), fill=LINE, width=2)
    draw.text((M, H - 44), left, font=_font("Medium", 22), fill=DIM, anchor="lm")
    draw.text((W - M, H - 44), _short_site(), font=_font("ExtraBold", 28), fill=TEXT, anchor="rm")


def _label(draw, x, y, text, anchor="la"):
    draw.text((x, y), text, font=_font("Bold", 20), fill=DIM, anchor=anchor)


def _jpeg(canvas):
    out = io.BytesIO()
    canvas.save(out, format="JPEG", quality=92, optimize=True)
    return out.getvalue()


def _headshot(pid, box_w, box_h):
    img = _logo(HEADSHOT.format(pid), max(box_w, box_h) * 2)
    if not img:
        return None
    img.thumbnail((box_w, box_h), Image.LANCZOS)
    return img


# ==================== DUN GECE ====================

def _n(stats, key):
    try:
        return int(str(stats.get(key, 0)).split("-")[0])
    except (TypeError, ValueError):
        return 0


def _game_score(s):
    """Hollinger game score: performanslari tek sayiyla siralamak icin."""
    return (_n(s, "PTS") + 0.4 * _n(s, "FGM") - 0.7 * _n(s, "FGA") - 0.4 * (_n(s, "FTA") - _n(s, "FTM"))
            + 0.7 * _n(s, "OREB") + 0.3 * _n(s, "DREB") + _n(s, "STL") + 0.7 * _n(s, "AST")
            + 0.7 * _n(s, "BLK") - 0.4 * _n(s, "PF") - _n(s, "TO"))


def recap_data(et_day):
    """ET gunundeki biten maclar ve en iyi performanslar."""
    from services import espn_api
    games = [g for g in espn_api.get_scoreboard(et_day) if str(g.get("status", "")).startswith("Final")]
    perfs = []
    for g in games:
        hs, as_ = int(g["home_score"] or 0), int(g["away_score"] or 0)
        for s in espn_api.get_cached_boxscore(g["game_id"]) or []:
            if s.get("MIN") in ("--", "0", 0, None) or not s.get("ID"):
                continue
            home = s["TEAM"] == g["home_team"]
            own, opp = (hs, as_) if home else (as_, hs)
            perfs.append({"id": s["ID"], "name": s["PLAYER"], "team": s["TEAM"],
                          "opp": g["away_team"] if home else g["home_team"], "home": home,
                          "won": own > opp, "own": own, "oppsc": opp, "gs": _game_score(s),
                          **{k: _n(s, k) for k in ("PTS", "REB", "AST", "STL", "BLK", "TO", "FGM", "FGA", "3Pts", "FTM", "FTA")}})
    perfs.sort(key=lambda p: -p["gs"])
    seen, top = set(), []
    for p in perfs:                      # ayni oyuncu iki kez gelmesin (cift kayit)
        if p["id"] not in seen:
            seen.add(p["id"])
            top.append(p)
    return {"day": et_day, "games": games, "top": top[:4]}


def _stat_blocks(p):
    """Kartin sagindaki uc buyuk sayi: PTS, ve REB/AST/STL/BLK/3PM'den en dikkat cekici ikisi."""
    extra = [("REB", p["REB"], 1.0), ("AST", p["AST"], 1.15), ("STL", p["STL"], 2.6), ("BLK", p["BLK"], 2.6),
             ("3PM", p["3Pts"], 1.6)]
    extra.sort(key=lambda e: -e[1] * e[2])
    picked = sorted(extra[:2], key=lambda e: ["REB", "AST", "STL", "BLK", "3PM"].index(e[0]))
    return [("PTS", p["PTS"])] + [(k, v) for k, v, _ in picked]


def _line(p):
    parts = [f"{v} {k}" for k, v in _stat_blocks(p)]
    for k, v, need in (("STL", p["STL"], 3), ("BLK", p["BLK"], 3), ("3PM", p["3Pts"], 5)):
        if v >= need and f"{v} {k}" not in parts:
            parts.append(f"{v} {k}")
    return ", ".join(parts)


def _result(p, long=False):
    from services.daily_player import TEAMS
    opp = TEAMS.get(p["opp"], ("", "", p["opp"]))[2] if long else p["opp"]
    if long:
        return f"{'win over' if p['won'] else 'loss to'} the {opp}, {p['own']}-{p['oppsc']}"
    return f"{'W' if p['won'] else 'L'} {p['own']}-{p['oppsc']} {'vs' if p['home'] else 'at'} {opp}"


def _draw_recap(data):
    d = data["day"]
    canvas, draw = _canvas("LAST NIGHT IN THE NBA",
                           f"{d.strftime('%A, %B')} {d.day} · {len(data['games'])} games")
    _label(draw, M, 168, "TOP PERFORMANCES")
    y = 200
    for i, p in enumerate(data["top"]):
        draw.rounded_rectangle((M, y, W - M, y + 136), radius=18, fill=CARD)
        if i == 0:
            draw.rounded_rectangle((M, y, M + 6, y + 136), radius=3, fill=ACCENT)
        head = _headshot(p["id"], 164, 120)
        if head:
            _paste(canvas, head, M + 14 + (164 - head.width) / 2, y + 136 - head.height)
        x = M + 196
        blocks = _stat_blocks(p)
        bw = 104
        name_w = W - M - x - bw * len(blocks) - 16
        draw.text((x, y + 38), p["name"], font=_fit(draw, p["name"], "Bold", 36, name_w), fill=TEXT, anchor="lm")
        logo = _logo(LOGO.format(p["team"]), 30)
        lx = x
        if logo:
            _paste(canvas, logo, x, y + 64)
            lx = x + 38
        draw.text((lx, y + 80), _result(p), font=_font("Medium", 22), fill=MUTED, anchor="lm")
        shoot = f"{p['FGM']}-{p['FGA']} FG"
        if p["3Pts"]:
            shoot += f" · {p['3Pts']} 3PM"
        if p["FTA"]:
            shoot += f" · {p['FTM']}-{p['FTA']} FT"
        draw.text((x, y + 112), shoot, font=_font("Medium", 20), fill=DIM, anchor="lm")
        for j, (k, v) in enumerate(blocks):
            cx = W - M - 16 - bw * (len(blocks) - j) + bw / 2
            draw.text((cx, y + 62), str(v), font=_font("ExtraBold", 46), fill=ACCENT if j == 0 else TEXT, anchor="mm")
            draw.text((cx, y + 104), k, font=_font("Bold", 17), fill=DIM, anchor="mm")
        y += 150

    games = data["games"]
    top = max(y + 14, 820)
    _label(draw, M, top, "FINAL SCORES")
    rows = (len(games) + 1) // 2
    avail = H - 100 - (top + 34)
    rh = min(76, avail // max(rows, 1))
    cw = (W - 2 * M - 16) // 2
    sfont, afont = _font("ExtraBold", min(26, rh - 22)), _font("Bold", min(22, rh - 24))
    for i, g in enumerate(games):
        x = M + (i % 2) * (cw + 16)
        gy = top + 34 + (i // 2) * rh
        draw.rounded_rectangle((x, gy, x + cw, gy + rh - 8), radius=12, fill=CARD)
        mid = gy + (rh - 8) / 2
        hs, as_ = int(g["home_score"] or 0), int(g["away_score"] or 0)
        ls = min(30, rh - 22)
        for side, abbr, sc, won in (("l", g["away_team"], as_, as_ > hs), ("r", g["home_team"], hs, hs > as_)):
            logo = _logo(LOGO.format(abbr), ls)
            if side == "l":
                _paste(canvas, logo, x + 12, mid - (logo.height / 2 if logo else 0))
                draw.text((x + 22 + ls, mid), abbr, font=afont, fill=TEXT if won else MUTED, anchor="lm")
                draw.text((x + cw / 2 - 30, mid), str(sc), font=sfont, fill=WIN if won else DIM, anchor="rm")
            else:
                _paste(canvas, logo, x + cw - 12 - (logo.width if logo else 0), mid - (logo.height / 2 if logo else 0))
                draw.text((x + cw - 22 - ls, mid), abbr, font=afont, fill=TEXT if won else MUTED, anchor="rm")
                draw.text((x + cw / 2 + 30, mid), str(sc), font=sfont, fill=WIN if won else DIM, anchor="lm")
        status = str(g.get("status", ""))
        mark = status.split("/", 1)[1] if "/" in status else "-"
        draw.text((x + cw / 2, mid), mark, font=_font("Bold", 16), fill=ACCENT if mark != "-" else DIM, anchor="mm")
    _footer(draw, "Box scores and daily NBA games at")
    return _jpeg(canvas)


def _recap_caption(data):
    from services.daily_player import TEAMS
    d = data["day"]
    lines = [f"Last night in the NBA, {d.strftime('%B')} {d.day}.", "", "Top performances:"]
    for i, p in enumerate(data["top"], 1):
        lines.append(f"{i}. {p['name']} ({p['team']}): {_line(p)} in a {_result(p, long=True)}")
    lines += ["", f"{len(data['games'])} games, every final score is on the card. Who was your player of the night?",
              "", "Box scores, playoff odds and nine daily NBA games: link in bio.", ""]
    teams = []
    for p in data["top"]:
        name = TEAMS.get(p["team"], ("", "", ""))[2].replace(" ", "")
        if name and f"#{name}" not in teams:
            teams.append(f"#{name}")
    lines.append(" ".join([TAGS, "#NBAStats"] + teams[:4]))
    return "\n".join(lines)


# ==================== 3x3 GRID ====================

def _draw_grid(g, n):
    from services import grid
    canvas, draw = _canvas(f"HOOPLIFE GRID #{n}", "Name a player for every square")
    hw, gap, top = 236, 12, 196
    cell = (W - 2 * M - hw - 3 * gap) // 3
    hh = 176
    rows, cols = [grid.label(k) for k in g["rows"]], [grid.label(k) for k in g["cols"]]

    def header(box, c):
        x0, y0, x1, y1 = box
        draw.rounded_rectangle(box, radius=16, fill=CARD)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        if c["kind"] == "team":
            logo = _logo(LOGO.format(c["logo"]), 96)
            if logo:
                _paste(canvas, logo, cx - logo.width / 2, cy - logo.height / 2 - 16)
            draw.text((cx, y1 - 26), c["label"], font=_fit(draw, c["label"], "Bold", 22, x1 - x0 - 20), fill=TEXT, anchor="mm")
        else:
            font = _font("ExtraBold", 28)
            lines = _wrap(draw, c["label"], font, x1 - x0 - 28)
            if len(lines) > 3:
                font = _font("ExtraBold", 22)
                lines = _wrap(draw, c["label"], font, x1 - x0 - 24)
            lh = font.size + 6
            for i, ln in enumerate(lines):
                draw.text((cx, cy - lh * (len(lines) - 1) / 2 + i * lh), ln, font=font, fill=ACCENT, anchor="mm")

    for j, c in enumerate(cols):
        x0 = M + hw + gap + j * (cell + gap)
        header((x0, top, x0 + cell, top + hh), c)
    for i, r in enumerate(rows):
        y0 = top + hh + gap + i * (cell + gap)
        header((M, y0, M + hw, y0 + cell), r)
        for j in range(3):
            x0 = M + hw + gap + j * (cell + gap)
            draw.rounded_rectangle((x0, y0, x0 + cell, y0 + cell), radius=16, outline=LINE, width=3, fill=BG)
            draw.text((x0 + cell / 2, y0 + cell / 2 - 14), "?", font=_font("ExtraBold", 84), fill=LINE, anchor="mm")
            cnt = g["counts"][i][j]
            draw.text((x0 + cell / 2, y0 + cell - 30), f"{cnt} possible" if cnt < 100 else "99+ possible",
                      font=_font("Medium", 19), fill=DIM, anchor="mm")
    y = top + hh + gap + 3 * (cell + gap) + 18
    for ln in ("Each player has to fit both the row and the column.", "Nine guesses. Rarer answers score better."):
        draw.text((W / 2, y), ln, font=_font("Medium", 26), fill=MUTED, anchor="mm")
        y += 40
    _footer(draw, "Play today's grid at")
    return _jpeg(canvas)


def _grid_caption(g, n):
    from services import grid
    rows = ", ".join(grid.label(k)["label"] for k in g["rows"])
    cols = ", ".join(grid.label(k)["label"] for k in g["cols"])
    return "\n".join([
        f"HoopLife Grid #{n}. Name one player for each square: he has to fit both the row and the column.", "",
        f"Rows: {rows}", f"Columns: {cols}", "",
        "Which square is the hardest? Drop your answers in the comments, then play the full grid with nine guesses: link in bio.",
        "", f"{TAGS} #NBATrivia #NBAGrid #BasketballTrivia"])


# ==================== MYSTERY PLAYER ====================

def _height(inches):
    return f"{inches // 12}'{inches % 12}\""


def _hints(a):
    from services.daily_player import TEAMS
    conf = TEAMS.get(a["team"], ("?",))[0]
    return [("CONFERENCE", f"{conf}ern"), ("POSITION", POS.get(a.get("pos") or "", a.get("pos") or "?")),
            ("HEIGHT", _height(a["height"])), ("AGE", str(a["age"]))]


def _draw_mystery(a, prev, n):
    from services.daily_player import TEAMS
    canvas, draw = _canvas(f"MYSTERY PLAYER #{n}", "Can you name today's player?")
    r = 190
    cx, cy = W // 2, 425
    sil = Image.new("RGB", (2 * r, 2 * r), CARD)              # bas ve omuz silueti, daireye kirpilir
    sd = ImageDraw.Draw(sil)
    sd.ellipse((r - 66, r - 128, r + 66, r + 4), fill=LINE)
    sd.ellipse((r - 150, r + 40, r + 150, r + 340), fill=LINE)
    sd.text((r, r - 62), "?", font=_font("ExtraBold", 110), fill=CARD, anchor="mm")
    mask = Image.new("L", (2 * r, 2 * r), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, 2 * r - 1, 2 * r - 1), fill=255)
    canvas.paste(sil, (cx - r, cy - r), mask)
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=LINE, width=4)
    tw, th, gap = (W - 2 * M - 16) / 2, 132, 16
    y0 = 662
    for i, (k, v) in enumerate(_hints(a)):
        x = M + (i % 2) * (tw + gap)
        y = y0 + (i // 2) * (th + gap)
        draw.rounded_rectangle((x, y, x + tw, y + th), radius=18, fill=CARD)
        draw.text((x + 28, y + 40), k, font=_font("Bold", 20), fill=DIM, anchor="lm")
        draw.text((x + 28, y + 88), v, font=_fit(draw, v, "ExtraBold", 48, tw - 56), fill=ACCENT, anchor="lm")
    y = y0 + 2 * (th + gap) + 4
    draw.text((W / 2, y + 18), "Team, division and jersey number stay hidden.", font=_font("Medium", 24), fill=MUTED, anchor="mm")
    if prev:
        y += 72
        draw.rounded_rectangle((M, y, W - M, y + 150), radius=18, fill=CARD)
        head = _headshot(prev["id"], 180, 132)
        if head:
            _paste(canvas, head, M + 16 + (180 - head.width) / 2, y + 150 - head.height)
        x = M + 214
        _label(draw, x, y + 34, "YESTERDAY'S ANSWER", anchor="lm")
        draw.text((x, y + 80), prev["name"], font=_fit(draw, prev["name"], "ExtraBold", 40, W - M - x - 20), fill=TEXT, anchor="lm")
        team = TEAMS.get(prev["team"], ("", "", prev["team"]))[2]
        draw.text((x, y + 120), team, font=_font("Medium", 24), fill=MUTED, anchor="lm")
    _footer(draw, "Guess with full clues at")
    return _jpeg(canvas)


def _mystery_caption(a, prev, n):
    from services.daily_player import TEAMS
    lines = [f"Mystery Player #{n}. Today's player:"] + [f"{k.capitalize()}: {v}" for k, v in _hints(a)]
    lines += ["", "Who is it? Guess in the comments."]
    if prev:
        team = TEAMS.get(prev["team"], ("", "", prev["team"]))[2]
        lines.append(f"Yesterday's answer: {prev['name']} ({team}).")
    lines += ["", "Play with eight guesses and team, division and jersey clues: link in bio.", "",
              f"{TAGS} #NBATrivia #GuessThePlayer #WhoAmI"]
    return "\n".join(lines)


# ==================== GONDERI ====================

def puzzle_kind(day):
    return "grid" if day.toordinal() % 2 == 0 else "mystery"


def _puzzle(day, kind):
    from services import daily_player, grid
    if kind == "grid":
        g = grid.daily(day)
        if g:
            n = grid.puzzle_number(day)
            return {"kind": "grid", "title": f"3x3 Grid #{n}", "image": _draw_grid(g, n), "caption": _grid_caption(g, n)}
    a = daily_player.answer_for(day)
    if not a:
        return None
    prev = daily_player.answer_for(day - timedelta(days=1))
    n = daily_player.puzzle_number(day)
    return {"kind": "mystery", "title": f"Mystery Player #{n}", "image": _draw_mystery(a, prev, n),
            "caption": _mystery_caption(a, prev, n)}


def build(day, slot):
    """{kind, title, image (JPEG), caption} ya da None. Bellekte tutulur (dun gecenin verisi degismez)."""
    key = (day, slot)
    with _LOCK:
        hit = _BUILT.get(key)
        if hit and time.time() - hit[0] < (6 * 3600 if hit[1] else 600):
            return hit[1]
    post = None
    if slot == "recap":
        data = recap_data(day - timedelta(days=1))
        if data["games"] and data["top"]:
            post = {"kind": "recap", "title": "Last night in the NBA", "image": _draw_recap(data),
                    "caption": _recap_caption(data)}
        else:
            other = "mystery" if puzzle_kind(day) == "grid" else "grid"
            post = _puzzle(day, other)
    elif slot == "puzzle":
        post = _puzzle(day, puzzle_kind(day))
    with _LOCK:
        if len(_BUILT) > 40:
            _BUILT.pop(min(_BUILT, key=lambda k: _BUILT[k][0]), None)
        _BUILT[key] = (time.time(), post)
    return post


def image_url(day, slot, post):
    v = abs(hash(post["caption"])) % 100000
    return f"{_site()}/ig/{day.isoformat()}/{slot}.jpg?v={v}"


# ==================== INSTAGRAM API ====================

def _token():
    return (db.get_setting("ig_token") if db.available else None) or os.environ.get("IG_ACCESS_TOKEN", "").strip() or None


def _host(tok):
    return "https://graph.facebook.com/v23.0" if tok.startswith("EAA") else "https://graph.instagram.com/v23.0"


def _err(resp):
    try:
        e = resp.json().get("error") or {}
        return f"{e.get('type', 'Error')}: {e.get('message', resp.text[:200])}"
    except Exception:
        return f"HTTP {resp.status_code}: {resp.text[:200]}"


_ACCOUNT = {"tok": None, "v": None}


def account(tok=None):
    """{user_id, username} ya da {error}. Anahtar degismedikce bellekte."""
    tok = tok or _token()
    if not tok:
        return None
    if _ACCOUNT["tok"] == tok and _ACCOUNT["v"]:
        return _ACCOUNT["v"]
    host = _host(tok)
    try:
        if tok.startswith("EAA"):
            uid = os.environ.get("IG_USER_ID", "").strip()
            if not uid:
                return {"error": "Facebook page tokens also need the IG_USER_ID secret."}
            r = requests.get(f"{host}/{uid}", params={"fields": "username", "access_token": tok}, timeout=15)
            out = {"user_id": uid, "username": r.json().get("username")} if r.ok else {"error": _err(r)}
        else:
            r = requests.get(f"{host}/me", params={"fields": "user_id,username", "access_token": tok}, timeout=15)
            j = r.json() if r.ok else {}
            out = {"user_id": os.environ.get("IG_USER_ID", "").strip() or str(j.get("user_id") or j.get("id")),
                   "username": j.get("username")} if r.ok else {"error": _err(r)}
    except requests.RequestException as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}
    if "error" not in out:
        _ACCOUNT.update(tok=tok, v=out)
    return out


def connect(tok):
    """Yonetici sayfasindan yapistirilan anahtari dogrula ve kaydet."""
    tok = (tok or "").strip()
    if not tok:
        return {"error": "Paste an access token."}
    acc = account(tok)
    if not acc or acc.get("error"):
        return acc or {"error": "Token not accepted."}
    db.set_setting("ig_token", tok)
    db.set_setting("ig_token_at", datetime.now(timezone.utc).isoformat())
    return acc


def refresh_token():
    """Instagram Login anahtari 60 gun gecerli; REFRESH_DAYS'te bir yenilenir."""
    tok = _token()
    if not tok or tok.startswith("EAA") or not db.available:
        return None
    at = db.get_setting("ig_token_at")
    try:
        if at and datetime.now(timezone.utc) - datetime.fromisoformat(at) < timedelta(days=REFRESH_DAYS):
            return None
    except ValueError:
        pass
    r = requests.get("https://graph.instagram.com/refresh_access_token",
                     params={"grant_type": "ig_refresh_token", "access_token": tok}, timeout=15)
    if not r.ok:
        print(f"instagram token refresh failed: {_err(r)}")
        return False
    new = r.json().get("access_token")
    if new:
        db.set_setting("ig_token", new)
        db.set_setting("ig_token_at", datetime.now(timezone.utc).isoformat())
        _ACCOUNT.update(tok=None, v=None)
    return True


class _NotSent(Exception):
    """Yayin cagrisindan once dustu: tekrar denenebilir."""


def publish(day, slot):
    """Gonderiyi Instagram'a koyar. {media_id, permalink} doner; hata firlatir."""
    tok = _token()
    acc = account(tok) if tok else None
    if not acc or acc.get("error"):
        raise _NotSent((acc or {}).get("error") or "Instagram is not connected.")
    post = build(day, slot)
    if not post:
        raise _NotSent("Nothing to post (no data).")
    host, uid = _host(tok), acc["user_id"]
    r = requests.post(f"{host}/{uid}/media", data={"image_url": image_url(day, slot, post), "caption": post["caption"],
                                                   "access_token": tok}, timeout=60)
    if not r.ok:
        raise _NotSent(_err(r))
    cid = r.json()["id"]
    for _ in range(20):
        s = requests.get(f"{host}/{cid}", params={"fields": "status_code", "access_token": tok}, timeout=15)
        code = (s.json() if s.ok else {}).get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise _NotSent(f"Media container {code}")
        time.sleep(3)
    r = requests.post(f"{host}/{uid}/media_publish", data={"creation_id": cid, "access_token": tok}, timeout=60)
    if not r.ok:
        raise RuntimeError(_err(r))
    mid = r.json()["id"]
    link = None
    try:
        p = requests.get(f"{host}/{mid}", params={"fields": "permalink", "access_token": tok}, timeout=15)
        link = p.json().get("permalink") if p.ok else None
    except requests.RequestException:
        pass
    return {"media_id": mid, "permalink": link, "kind": post["kind"]}


# ==================== ZAMANLAYICI ====================

def _key(day, slot):
    return f"ig_post:{day.isoformat()}:{slot}"


def log(day, slot):
    raw = db.get_setting(_key(day, slot)) if db.available else None
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def _save(day, slot, **entry):
    db.set_setting(_key(day, slot), json.dumps(entry))


def recent_log(limit=20):
    rows = db.settings_like("ig_post:", limit) if db.available else []
    out = []
    for r in rows:
        try:
            _, day, slot = r["key"].split(":")
            out.append(dict(json.loads(r["value"] or "{}"), day=day, slot=slot))
        except ValueError:
            continue
    return out


def paused():
    return db.available and db.get_setting("ig_paused") == "1"


def run_slot(day, slot, manual=False):
    """Bir slotu bir kez gonder (ayni gun/slot zaten gittiyse dokunmaz). Kaydi doner."""
    cur = log(day, slot)
    tries = (cur or {}).get("tries", 0)
    status = (cur or {}).get("status")
    if status == "posted":
        return cur
    if not manual and (status in ("pending", "failed") or (status == "retry" and tries >= MAX_TRIES)):
        return cur
    if manual and status == "pending":
        try:
            if datetime.now(timezone.utc) - datetime.fromisoformat(cur["at"]) < timedelta(minutes=15):
                return cur
        except (KeyError, ValueError):
            pass
    now = datetime.now(timezone.utc).isoformat()
    pending = json.dumps({"status": "pending", "at": now, "tries": tries + 1})
    if cur:
        _save(day, slot, status="pending", at=now, tries=tries + 1)
    elif not db.claim_setting(_key(day, slot), pending):
        return log(day, slot)
    try:
        res = publish(day, slot)
        entry = dict(status="posted", at=now, tries=tries + 1, **res)
    except _NotSent as exc:
        entry = dict(status="retry", at=now, tries=tries + 1, error=str(exc)[:300])
    except Exception as exc:          # yayin cagrisi gitti ama yanit bozuk: tekrar deneme (cift gonderi riski)
        entry = dict(status="failed", at=now, tries=tries + 1, error=f"{type(exc).__name__}: {str(exc)[:300]}")
    _save(day, slot, **entry)
    print(f"instagram {day} {slot}: {entry['status']} {entry.get('error', entry.get('permalink', ''))}")
    return entry


def tick(now=None):
    now = now or datetime.now(timezone.utc)
    if not _token() or paused():
        return
    try:
        refresh_token()
    except Exception as exc:
        print(f"instagram refresh error: {exc}")
    for slot, (h, m) in SLOTS.items():
        at = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if at <= now < at + timedelta(hours=WINDOW_H):
            run_slot(at.date(), slot)


def _loop():
    time.sleep(90)                     # acilista isinma bitsin
    while True:
        try:
            tick()
        except Exception as exc:
            print(f"instagram tick failed: {exc}")
        time.sleep(300)


def start():
    if not db.available or not config.PRODUCTION:
        return
    threading.Thread(target=_loop, daemon=True, name="instagram").start()


def schedule_for(day):
    """Yonetici sayfasi: o gunun iki slotu, saatleri ve durumlari."""
    out = []
    for slot, (h, m) in SLOTS.items():
        out.append({"slot": slot, "time": f"{h:02d}:{m:02d} UTC", "at": datetime(day.year, day.month, day.day, h, m, tzinfo=timezone.utc),
                    "log": log(day, slot)})
    return out
