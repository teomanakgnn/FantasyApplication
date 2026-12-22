"""
Instagram gonderi icerikleri: veriden ozgun hikaye, Hardwood gorsel, insan gibi yazilmis metin.

  recap (3 kare):  1) Gecenin oyuncusu (dekupe fotografi, arkada forma numarasi; fotograf yoksa forma cizimi)
                   2) Modelin gecesi: HoopLife Elo modeline gore macin oncesi sanslar, gecenin surprizi,
                      modelin karnesi, en nadir skor (Scorigami arsivi), en yakin mac ve en farkli galibiyet
                   3) Skor defteri: tum skorlar ve her macta modelin favorisi (tuttu / tutmadi)
  stat (1 kare):   gunun istatistigi - sezonun nis kategorileri (true shooting, stocks, asist/top kaybi,
                   pas veren uzunlar, ...) gune gore doner; 1. buyuk fotografla, 2-5 yuvarlak portreyle

Oyun (Grid, Mystery Player) paylasilmaz: kullanici istemiyor. Metinlerde emoji yok; acilis ve soru
cumleleri gune gore degisir.
"""
import io
import random

import numpy as np
from datetime import timedelta

from PIL import Image, ImageDraw

from services import ig_art as A

SUFFIX = {"Jr.", "Sr.", "II", "III", "IV", "Jr", "Sr"}
STAT_WORDS = {"PTS": "points", "REB": "rebounds", "AST": "assists", "STL": "steals", "BLK": "blocks", "3PM": "threes"}
FALLBACK_COLORS = {"color": "#173A63", "alt": "#FFFFFF"}


# ==================== ORTAK ====================

def _teams():
    from services.daily_player import TEAMS
    return TEAMS


def nick(abbr):
    return _teams().get(abbr, ("", "", abbr))[2]


def poss(abbr):
    n = nick(abbr)
    return n + ("'" if n.endswith("s") else "'s")


def _identity():
    try:
        from services.win_totals import get_team_identity
        return get_team_identity() or {}
    except Exception:
        return {}


def colors(abbr):
    t = _identity().get(abbr) or FALLBACK_COLORS
    color = A.hexrgb(t.get("color"), A.PAINT)
    alt = A.hexrgb(t.get("alt"), A.WHITE)
    if A.lum(color) > 0.8 and A.contrast(color, alt) < 2:      # beyaz birincil renk: ikinciyi kullan
        color, alt = alt, color
    return color, alt


def surname(name):
    parts = [p for p in (name or "").split() if p not in SUFFIX]
    return parts[-1] if parts else name


def _jersey_no(pid):
    try:
        from services.daily_player import player_pool
        j = (player_pool().get(str(pid)) or {}).get("jersey")
        return "" if j is None else str(j)
    except Exception:
        return ""


def _rng(day, slot):
    return random.Random(f"cap-{day.isoformat()}-{slot}")


def _date_label(d):
    return f"{d.strftime('%A')} · {d.strftime('%b')} {d.day}".upper()


# ==================== DUN GECE: VERI ====================

def _n(stats, key):
    try:
        return int(str(stats.get(key, 0)).split("-")[0])
    except (TypeError, ValueError):
        return 0


def _pm(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return 0


def _game_score(s):
    """Hollinger game score: gecenin performanslarini tek sayiyla siralamak icin."""
    return (_n(s, "PTS") + 0.4 * _n(s, "FGM") - 0.7 * _n(s, "FGA") - 0.4 * (_n(s, "FTA") - _n(s, "FTM"))
            + 0.7 * _n(s, "OREB") + 0.3 * _n(s, "DREB") + _n(s, "STL") + 0.7 * _n(s, "AST")
            + 0.7 * _n(s, "BLK") - 0.4 * _n(s, "PF") - _n(s, "TO"))


def recap_data(et_day):
    from services import espn_api
    board = espn_api.get_scoreboard(et_day)
    games = [g for g in board if str(g.get("status", "")).startswith("Final")]
    # Hala suren ya da baslamamis mac varsa ozet hazir degil (ertelenen/iptal maclar sayilmaz)
    pending = [g for g in board if not str(g.get("status", "")).startswith("Final")
               and not any(w in str(g.get("status", "")) for w in ("Postponed", "Canceled", "Cancelled", "Suspended", "Forfeit"))]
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
                          "won": own > opp, "own": own, "oppsc": opp, "gs": _game_score(s), "MIN": str(s.get("MIN") or ""),
                          "PM": _pm(s.get("+/-")), "MINS": _n(s, "MIN"),
                          **{k: _n(s, k) for k in ("PTS", "REB", "OREB", "AST", "STL", "BLK", "TO", "FGM", "FGA", "3Pts", "3PTA", "FTM", "FTA")}})
    perfs.sort(key=lambda p: -p["gs"])
    seen, top = set(), []
    for p in perfs:
        if p["id"] not in seen:
            seen.add(p["id"])
            top.append(p)
    everyone = top
    top = top[:3]
    for p in top:
        p["jersey"] = _jersey_no(p["id"])
    data = {"day": et_day, "games": games, "top": top, "all": everyone, "model": None, "pending": len(pending)}
    try:
        data["model"] = model_view(games)
    except Exception as exc:
        print(f"instagram model view failed: {exc}")
    return data


def model_view(games):
    """Macin oncesi Elo sanslari (o geceden onceki maclarla), surpriz, modelin karnesi, Scorigami."""
    from services import forecast, history
    season_games = forecast.season_games()
    ids = {g["game_id"] for g in games}
    played = [g for g in season_games if g["id"] in ids]
    if not played:
        return None
    first = min(g["date"] for g in played)
    before = [g for g in season_games if g["date"] < first]
    elo = forecast._ratings(before, forecast.get_current_season_year())
    counts, _, _ = history.scorigami(before)
    rows = []
    for g in games:
        h, a = g["home_team"], g["away_team"]
        hs, as_ = int(g["home_score"] or 0), int(g["away_score"] or 0)
        p = forecast.p_home(elo.get(h, 1500.0), elo.get(a, 1500.0))
        fav = h if p >= 0.5 else a
        winner, loser = (h, a) if hs > as_ else (a, h)
        key = f"{max(hs, as_)}-{min(hs, as_)}"
        rows.append({"game": g, "home": h, "away": a, "hs": hs, "as": as_, "fav": fav, "fav_p": max(p, 1 - p),
                     "winner": winner, "loser": loser, "win_p": p if winner == h else 1 - p, "right": fav == winner,
                     "key": key, "seen": counts.get(key, 0), "margin": abs(hs - as_),
                     "winner_home": winner == h})
    upsets = [r for r in rows if not r["right"]]
    return {"rows": rows, "upset": min(upsets, key=lambda r: r["win_p"]) if upsets else None,
            "record": (sum(r["right"] for r in rows), len(rows)),
            "rarest": min(rows, key=lambda r: (r["seen"], -r["margin"])),
            "closest": min(rows, key=lambda r: r["margin"]), "biggest": max(rows, key=lambda r: r["margin"])}


def stat_blocks(p):
    """Uc buyuk sayi: PTS ve REB/AST/STL/BLK/3PM'den en dikkat cekici ikisi."""
    extra = [("REB", p["REB"], 1.0), ("AST", p["AST"], 1.15), ("STL", p["STL"], 2.6), ("BLK", p["BLK"], 2.6),
             ("3PM", p["3Pts"], 1.6)]
    extra.sort(key=lambda e: -e[1] * e[2])
    picked = sorted(extra[:2], key=lambda e: ["REB", "AST", "STL", "BLK", "3PM"].index(e[0]))
    return [("PTS", p["PTS"])] + [(k, v) for k, v, _ in picked]


def stat_words(p):
    """'33 points, 10 rebounds and 6 blocks' (+ dikkat ceken top calma/blok/uclukler)."""
    parts = [(k, v) for k, v in stat_blocks(p)]
    keys = {k for k, _ in parts}
    for k, v, need in (("STL", p["STL"], 3), ("BLK", p["BLK"], 3), ("3PM", p["3Pts"], 5)):
        if v >= need and k not in keys:
            parts.append((k, v))
    words = [f"{v} {STAT_WORDS[k] if v != 1 else STAT_WORDS[k].rstrip('s')}" for k, v in parts]
    return ", ".join(words[:-1]) + " and " + words[-1] if len(words) > 1 else words[0]


def shooting(p):
    s = f"{p['FGM']}-{p['FGA']} FG"
    if p["3Pts"]:
        s += f" · {p['3Pts']}-{p.get('3PTA', 0)} 3PT"
    if p["FTA"]:
        s += f" · {p['FTM']}-{p['FTA']} FT"
    return s


# ==================== DUN GECE: GORSEL ====================

def _slide_player(data, seed, total):
    p = data["top"][0]
    art = A.Art(A.floor(seed))
    color, alt = colors(p["team"])
    A.lane(art, 610, 1140, 530, 150)
    img = headshot(p["id"])
    if img:
        c = cutout(img, 470)
        art.paste(c, (872 - c.width / A.S / 2, 530 - c.height / A.S))
        art.rect((606, 526, 1144, 534), fill=A.WHITE)
    else:
        j = A.jersey(330, color, alt, p["jersey"], surname(p["name"]), angle=-6)
        art.paste(j, (845 - j.width / A.S / 2, 70), shadow=(8, 16, 12, 150))

    art.text((48, 78), "PLAYER OF THE NIGHT", "cond-x", 26, A.BALL, anchor="ls", spacing=4)
    art.text((48, 112), _date_label(data["day"]), "cond-b", 24, A.MUTED, anchor="ls", spacing=3)
    y = 258
    for i, (k, v) in enumerate(stat_blocks(p)):
        size = 150 if i == 0 else 116
        art.text((40, y), str(v), "jersey", size, A.BALL if i == 0 else A.PAINT, anchor="ls")
        x = 40 + art.tw(str(v), "jersey", size) + 18
        art.text((x, y - 8), {"3PM": "THREES"}.get(k, STAT_WORDS[k].upper()), "cond-x", 30, A.PAINT, anchor="ls", spacing=3)
        y += 138 if i == 0 else 128

    first = " ".join(w for w in p["name"].split()[:-1] if w not in SUFFIX)
    last = surname(p["name"])
    if first:
        art.text((46, 690), first.upper(), "jersey", 46, A.MUTED, anchor="ls")
    size = art.fit(last.upper(), "jersey", 150, W - 92)
    art.text((44, 702 + size * 0.86), last.upper(), "jersey", size, A.PAINT, anchor="ls")
    top = 702 + size * 0.86 + 34
    art.double_rule(top)

    cols = [("MIN", p.get("MIN") or "-"), ("FG", f"{p['FGM']}-{p['FGA']}"), ("3PT", f"{p['3Pts']}-{p.get('3PTA', 0)}"),
            ("FT", f"{p['FTM']}-{p['FTA']}"), ("REB", p["REB"]), ("AST", p["AST"]), ("STL", p["STL"]),
            ("BLK", p["BLK"]), ("TO", p["TO"]), ("PTS", p["PTS"])]
    bx0, by0, bx1 = 48, top + 36, W - 48
    cw = (bx1 - bx0) / len(cols)
    art.rect((bx0, by0, bx1, by0 + 132), fill=A.CREAM)
    art.rect((bx0, by0, bx1, by0 + 44), fill=A.PAINT)
    for i, (k, v) in enumerate(cols):
        cx = bx0 + cw * i + cw / 2
        art.text((cx, by0 + 23), k, "cond-x", 22, A.WHITE if k != "PTS" else A.PEACH, anchor="mm", spacing=1)
        vs = str(v)
        art.text((cx, by0 + 92), vs, "jersey", art.fit(vs, "jersey", 38, cw - 10), A.BALL if k == "PTS" else A.INK, anchor="mm")
        if i:
            art.line([(bx0 + cw * i, by0 + 54), (bx0 + cw * i, by0 + 124)], A.RULE, 2)
    y = by0 + 132 + 64
    x = 48
    pc, _ = colors(p["team"])
    oc, _ = colors(p["opp"])
    x += A.chip(art, (x, y - 14), p["team"], pc, size=30) + 14
    art.text((x, y), str(p["own"]), "jersey", 46, A.INK if p["won"] else A.DIM, anchor="ls")
    x += art.tw(str(p["own"]), "jersey", 46) + 14
    art.text((x, y), "-", "jersey", 46, A.DIM, anchor="ls")
    x += art.tw("-", "jersey", 46) + 14
    art.text((x, y), str(p["oppsc"]), "jersey", 46, A.DIM if p["won"] else A.INK, anchor="ls")
    x += art.tw(str(p["oppsc"]), "jersey", 46) + 14
    x += A.chip(art, (x, y - 14), p["opp"], oc, size=30) + 18
    art.text((x, y - 4), "FINAL", "cond-x", 24, A.MUTED, anchor="ls", spacing=3)
    rest = data["top"][1:3]
    if rest and y + 70 < H - 90:
        t = "Also big: " + ", ".join(f"{q['name']} ({' '.join(f'{v} {k}' for k, v in stat_blocks(q))})" for q in rest)
        for i, ln in enumerate(art.wrap(t, "sans-m", 26, W - 96)[:2]):
            art.text((48, y + 56 + i * 36), ln, "sans-m", 26, A.MUTED, anchor="ls")
    A.sideline(art, f"1 / {total}  ·  swipe")
    return art.jpeg()


def _team_line(r):
    return f"{nick(r['winner'])} {max(r['hs'], r['as'])}, {nick(r['loser'])} {min(r['hs'], r['as'])}"


def _ordinal(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _ledger(art, y, label, value, sub=None, h=112):
    art.text((48, y + 58), label, "cond-b", 40, A.INK, anchor="ls")
    vw = art.tw(value, "jersey", 46)
    art.text((W - 48, y + 58), value, "jersey", 46, A.PAINT, anchor="rs")
    x0, x1 = 48 + art.tw(label, "cond-b", 40) + 18, W - 48 - vw - 18
    x = x0
    while x < x1:
        art.ellipse((x - 2, y + 48, x + 2, y + 52), fill=A.DIM)
        x += 14
    if sub:
        art.text((48, y + 94), sub, "sans-m", 23, A.MUTED, anchor="ls")
    art.line([(48, y + h), (W - 48, y + h)], A.RULE, 2)


def _slide_model(data, seed, total):
    m = data["model"]
    art = A.Art(A.paper(seed + "-m"))
    A.header(art, f"HOOPLIFE ELO MODEL  ·  {_date_label(data['day'])}", "THE MODEL'S NIGHT")
    u = m["upset"]
    art.text((48, 272), "UPSET OF THE NIGHT" if u else "NO UPSETS", "cond-x", 26, A.PAINT, anchor="ls", spacing=4)
    if u:
        pct = f"{round(u['win_p'] * 100)}%"
        where = f"at the {nick(u['loser'])}" if not u["winner_home"] else f"at home against the {nick(u['loser'])}"
        body = f"The {nick(u['winner'])} had a {pct} chance {where} before tip-off."
        result = f"THEY WON {max(u['hs'], u['as'])}-{min(u['hs'], u['as'])}"
    else:
        pct = f"{m['record'][1]}-0"
        body = "Every pre-game favorite won. The model called the whole night."
        result = "A CLEAN SWEEP"
    size = art.fit(pct, "jersey", 230, 500)
    art.text((38, 290 + size * 0.86), pct, "jersey", size, A.BALL, anchor="ls")
    lines = art.wrap(body, "sans-s", 33, 450)
    y = 340
    for ln in lines:
        art.text((582, y), ln, "sans-s", 33, A.INK, anchor="ls")
        y += 44
    art.text((582, y + 22), result, "jersey", art.fit(result, "jersey", 44, 450), A.PAINT, anchor="ls")
    art.line([(48, 560), (W - 48, 560)], A.INK, 3)

    r, n = m["record"]
    ra, cl, bg = m["rarest"], m["closest"], m["biggest"]
    sure = max(m["rows"], key=lambda x: x["fav_p"])
    rows = [("Model's record", f"{r}-{n - r}", f"Favorites won {r} of {n} games"),
            ("Scorigami" if ra["seen"] == 0 else "Rarest final", ra["key"],
             f"{_team_line(ra)}  ·  " + ("first time in NBA history" if ra["seen"] == 0 else f"{_ordinal(ra['seen'] + 1)} time in NBA history")),
            ("Closest game", f"by {cl['margin']}", _team_line(cl)),
            ("Biggest win", f"by {bg['margin']}", _team_line(bg)),
            ("Safest pick", f"{round(sure['fav_p'] * 100)}%", f"{nick(sure['fav'])}  ·  " + ("it held" if sure["right"] else "it missed"))]
    y = 572
    for label, value, sub in rows:
        _ledger(art, y, label, value, sub)
        y += 112
    art.text((48, y + 52), "Odds: HoopLife Elo ratings, updated after every game this season.", "sans", 22, A.MUTED, anchor="ls")
    A.sideline(art, f"2 / {total}")
    return art.jpeg()


def _slide_scores(data, seed, total):
    m = data["model"]
    rows = m["rows"] if m else [{"home": g["home_team"], "away": g["away_team"], "hs": int(g["home_score"] or 0),
                                 "as": int(g["away_score"] or 0), "game": g} for g in data["games"]]
    art = A.Art(A.paper(seed + "-s"))
    A.header(art, "EVERY FINAL" + ("  ·  PRE-GAME PICK" if m else ""), "FINAL SCORES")
    art.text((48, 256), "AWAY", "cond-b", 22, A.DIM, anchor="ls", spacing=3)
    art.text((388, 256), "HOME", "cond-b", 22, A.DIM, anchor="ls", spacing=3)
    if m:
        art.text((W - 48, 256), "MODEL'S PICK", "cond-b", 22, A.DIM, anchor="rs", spacing=3)
    top, bottom = 272, 1186
    rh = min(90, (bottom - top) / max(len(rows), 1))
    sz = min(46, rh * 0.55)
    for i, r in enumerate(rows):
        y = top + rh * i + rh / 2
        art.line([(48, top + rh * (i + 1)), (W - 48, top + rh * (i + 1))], A.RULE, 2)
        hw, aw = r["hs"] > r["as"], r["as"] > r["hs"]
        A.chip(art, (48, y), r["away"], colors(r["away"])[0], size=min(28, rh * 0.34))
        art.text((300, y + 2), str(r["as"]), "jersey", sz, A.INK if aw else A.DIM, anchor="rm")
        art.text((344, y), "@", "cond-b", 24, A.DIM, anchor="mm")
        art.text((388, y + 2), str(r["hs"]), "jersey", sz, A.INK if hw else A.DIM, anchor="lm")
        A.chip(art, (520, y), r["home"], colors(r["home"])[0], size=min(28, rh * 0.34))
        status = str(r["game"].get("status", ""))
        if "/" in status:
            art.text((640, y), status.split("/", 1)[1], "cond-x", 22, A.BALL, anchor="lm", spacing=1)
        if m:
            A.chip(art, (842, y), r["fav"], colors(r["fav"])[0], size=min(24, rh * 0.3), anchor="r")
            art.text((856, y + 1), f"{round(r['fav_p'] * 100)}%", "cond-x", min(36, rh * 0.42), A.PAINT, anchor="lm")
            (A.check if r["right"] else A.cross)(art, W - 66, y, min(28, rh * 0.34))
    if m:
        r_, n_ = m["record"]
        art.text((48, 1232), f"Pick: the team our Elo model favored before tip-off. {r_} of {n_} held.", "sans", 22, A.MUTED, anchor="ls")
    A.sideline(art, f"{total} / {total}")
    return art.jpeg()


def recap_images(data, day):
    seed = day.isoformat()
    total = 3 if data["model"] else 2
    imgs = [_slide_player(data, seed, total)]
    if data["model"]:
        imgs.append(_slide_model(data, seed, total))
    imgs.append(_slide_scores(data, seed, total))
    return imgs


def recap_caption(data, day):
    rng = _rng(day, "recap")
    p = data["top"][0]
    weekday = data["day"].strftime("%A")
    verb = "win over" if p["won"] else "loss to"
    lead = rng.choice([
        f"{p['name']} had the best night in the league: {stat_words(p)} in the {poss(p['team'])} {p['own']}-{p['oppsc']} {verb} the {nick(p['opp'])}.",
        f"{weekday} night belonged to {p['name']}: {stat_words(p)} on {p['FGM']}-of-{p['FGA']} shooting, in a {p['own']}-{p['oppsc']} {verb} the {nick(p['opp'])}.",
        f"{stat_words(p).capitalize()}. That was {p['name']} on {weekday}, in a {p['own']}-{p['oppsc']} {verb} the {nick(p['opp'])}.",
    ])
    lines = [lead, ""]
    m = data["model"]
    if m:
        u = m["upset"]
        if u:
            where = "at the" if not u["winner_home"] else "at home against the"
            lines.append(f"Upset of the night: our Elo model gave the {nick(u['winner'])} a {round(u['win_p'] * 100)}% chance "
                         f"{where} {nick(u['loser'])}. They won {max(u['hs'], u['as'])}-{min(u['hs'], u['as'])}.")
        else:
            lines.append("No upsets: every pre-game favorite won.")
        r, n = m["record"]
        lines.append(f"The model went {r}-{n - r} on the night.")
        ra = m["rarest"]
        if ra["seen"] == 0:
            lines.append(f"Scorigami: {_team_line(ra)} is a final score the NBA had never seen before.")
        elif ra["seen"] <= 25:
            times = "once" if ra["seen"] == 1 else f"{ra['seen']} times"
            lines.append(f"Rarest final: {_team_line(ra)}. That score had happened only {times} in NBA history.")
        lines.append("")
    if m:
        lines.append(rng.choice(["Swipe for the model's picks and every final.", "Every final and the model's pick for each game are in the last slide."]))
    lines.append(rng.choice(["Who impressed you most?", "Who was your player of the night?", "Which game did you watch?",
                             "Did the model get your team right?" if m else "Which game did you watch?"]))
    lines += ["", "Box scores, player stats and playoff odds: link in bio.", ""]
    tags = ["#NBA", "#NBAStats", f"#{nick(p['team']).replace(' ', '')}"]
    if m and m["upset"]:
        tags.append(f"#{nick(m['upset']['winner']).replace(' ', '')}")
    lines.append(" ".join(dict.fromkeys(tags)))
    return "\n".join(lines)


# ==================== OYUNCU FOTOGRAFI ====================

HEADSHOT = "https://a.espncdn.com/i/headshots/nba/players/full/{}.png"


def headshot(pid):
    """Oyuncunun dekupe fotografi (seffaf PNG, kenarlara kirpilmis) ya da None."""
    try:
        from utils.share_card import _logo_bytes
        raw = _logo_bytes(HEADSHOT.format(pid))
        if not raw:
            return None
        img = Image.open(io.BytesIO(raw)).convert("RGBA")
    except Exception:
        return None
    box = img.getchannel("A").point(lambda v: 255 if v > 24 else 0).getbbox()
    if not box or (box[2] - box[0]) < 100:
        return None
    return img.crop(box)


def cutout(img, height):
    """Fotografi 1080 olcegindeki yukseklige getir (2x piksel)."""
    h = int(height * A.S)
    return img.resize((max(1, int(img.width * h / img.height)), h), Image.LANCZOS)


def face_disc(img, d, ring=A.CREAM2):
    """Yuvarlak kucuk portre (2x): fotografin ust kare kismi."""
    side = min(img.width, int(img.height * 0.92))
    x0 = (img.width - side) // 2
    sq = img.crop((x0, 0, x0 + side, side)).resize((int(d * A.S), int(d * A.S)), Image.LANCZOS)
    disc = Image.new("RGBA", sq.size, ring + (255,))
    disc.alpha_composite(sq)
    mask = Image.new("L", sq.size, 0)
    ImageDraw.Draw(mask).ellipse((0, 0, sq.width - 1, sq.height - 1), fill=255)
    disc.putalpha(mask)
    return disc


# ==================== GUNUN ISTATISTIGI ====================

def _guard(r):
    return (r.get("pos") or "") in ("PG", "SG", "G")


def _big(r):
    return (r.get("pos") or "") in ("C", "PF", "F-C", "C-F")


# anahtar, baslik, tanim, deger, bicim, ek sart, kucukten buyuge mi
STATS = [
    ("ts", "Most efficient scorers", "True shooting %, min. 12 shots a game", lambda r: r["ts"], "{:.1f}%", lambda r: r["fga"] >= 12, False),
    ("stocks", "Stocks leaders", "Steals plus blocks per game", lambda r: r["stl"] + r["blk"], "{:.1f}", lambda r: True, False),
    ("astto", "Safest passers", "Assists per turnover, min. 5 assists a game", lambda r: r["ast"] / max(r["tov"], 0.1), "{:.2f}", lambda r: r["ast"] >= 5, False),
    ("pps", "Points per shot", "Points per field goal attempt, min. 10 shots a game", lambda r: r["pts"] / r["fga"], "{:.2f}", lambda r: r["fga"] >= 10, False),
    ("ftr", "Living at the line", "Free throw attempts per shot, min. 10 shots a game", lambda r: r["fta"] / r["fga"], "{:.2f}", lambda r: r["fga"] >= 10, False),
    ("tp", "Deadeyes", "3-point %, min. 5 attempts a game", lambda r: r["tp"], "{:.1f}%", lambda r: r["tpa"] >= 5, False),
    ("greb", "Guards who rebound", "Rebounds per 36 minutes, guards only", lambda r: r["reb"] * 36 / r["min"], "{:.1f}", _guard, False),
    ("bigast", "Passing bigs", "Assists per game, power forwards and centers", lambda r: r["ast"], "{:.1f}", _big, False),
    ("p36", "Bench firepower", "Points per 36 minutes, under 24 minutes a game", lambda r: r["pts"] * 36 / r["min"], "{:.1f}", lambda r: 12 <= r["min"] < 24, False),
    ("gblk", "Guards who block shots", "Blocks per 36 minutes, guards only", lambda r: r["blk"] * 36 / r["min"], "{:.2f}", _guard, False),
    ("dd", "Double-double machines", "Double-doubles this season", lambda r: r["dd"], "{:.0f}", lambda r: True, False),
    ("lowto", "Ball security", "Turnovers per 36 minutes, min. 15 shots and free throws a game", lambda r: r["tov"] * 36 / r["min"], "{:.2f}", lambda r: r["fga"] + r["fta"] >= 15, True),
]


def stat_data(day, shift=0):
    """Gunun istatistik kategorisi (gune gore doner) ve ilk 5."""
    from services import stats_tables
    from services.nba_season import get_current_season_year
    table = stats_tables.player_table(get_current_season_year())
    if not table or not table.get("rows"):
        return None
    rows = table["rows"]
    min_gp = max(5, int(table["max_gp"] * 0.4))
    for k in range(len(STATS)):
        key, title, sub, fn, fmt, extra, asc = STATS[(day.toordinal() + shift + k) % len(STATS)]
        pool = [r for r in rows if r["gp"] >= min_gp and r["min"] >= (12 if key == "p36" else 18) and r["fga"] > 0 and extra(r)]
        if len(pool) < 5:
            continue
        pool.sort(key=lambda r: fn(r) * (1 if asc else -1))
        top = [dict(r, value=fn(r), shown=fmt.format(fn(r))) for r in pool[:5]]
        return {"key": key, "title": title, "sub": sub, "top": top, "min_gp": min_gp, "asc": asc, "pool": len(pool)}
    return None


def _stat_image(s, day):
    art = A.Art(A.paper(day.isoformat() + "-st"))
    A.header(art, f"STAT OF THE DAY  ·  {_date_label(day)}", s["title"].upper(), sub=s["sub"])
    hero = s["top"][0]
    box = (48, 296, W - 48, 706)
    art.rect(box, fill=A.PAINT)
    art.rect((box[0] + 14, box[1] + 14, box[2] - 14, box[3]), outline=A.WHITE, width=5)
    img = headshot(hero["id"])
    if img:
        c = cutout(img, 392)
        art.paste(c, (box[2] - 30 - c.width / A.S, box[3] - c.height / A.S))
    art.text((86, 372), "NO. 1", "cond-x", 26, A.PEACH, anchor="ls", spacing=4)
    first = " ".join(hero["name"].split()[:-1])
    if first:
        art.text((84, 424), first.upper(), "jersey", art.fit(first.upper(), "jersey", 40, 470), A.WHITE, anchor="ls")
    last = surname(hero["name"]).upper()
    art.text((82, 488), last, "jersey", art.fit(last, "jersey", 64, 500), A.WHITE, anchor="ls")
    A.chip(art, (86, 530), hero["team"], colors(hero["team"])[0], size=26)
    vs = hero["shown"]
    art.text((80, 672), vs, "jersey", art.fit(vs, "jersey", 150, 430), A.BALL, anchor="ls")

    y = 726
    for i, r in enumerate(s["top"][1:5], start=2):
        mid = y + 58
        art.text((62, mid + 2), str(i), "jersey", 40, A.DIM, anchor="lm")
        img = headshot(r["id"])
        if img:
            art.paste(face_disc(img, 88), (104, mid - 44))
        else:
            art.ellipse((104, mid - 44, 192, mid + 44), fill=A.CREAM2)
        name = r["name"]
        art.text((214, mid - 12), name, "cond-x", art.fit(name, "cond-x", 40, 520), A.INK, anchor="ls")
        A.chip(art, (216, mid + 24), r["team"], colors(r["team"])[0], size=22)
        art.text((W - 48, mid + 2), r["shown"], "jersey", 52, A.PAINT, anchor="rm")
        art.line([(48, y + 116), (W - 48, y + 116)], A.RULE, 2)
        y += 116
    note = f"Min. {s['min_gp']} games. {s['pool']} players qualify." + (" Lower is better." if s["asc"] else "")
    art.text((48, y + 46), note, "sans", 22, A.MUTED, anchor="ls")
    A.sideline(art, "stat of the day")
    return art.jpeg()


def _stat_caption(s, day):
    rng = _rng(day, "stat")
    hero = s["top"][0]
    lead = rng.choice([
        f"{s['title']}. {s['sub']}.",
        f"Stat of the day: {s['title'].lower()} ({s['sub'][0].lower() + s['sub'][1:]}).",
        f"{s['title']}, this season so far. {s['sub']}.",
    ])
    lines = [lead, ""] + [f"{i}. {r['name']} ({r['team']}) {r['shown']}" for i, r in enumerate(s["top"], 1)]
    lines += ["", rng.choice([f"{hero['name']} sits at No. 1 with {hero['shown']}.",
                              f"Nobody does it better than {hero['name']} right now: {hero['shown']}."]),
              rng.choice(["Who is missing from this list?", "Anyone here surprise you?", "Who climbs into the top five next?"]),
              "", "Full player stats and box scores: link in bio.", "",
              " ".join(dict.fromkeys(["#NBA", "#NBAStats", f"#{nick(hero['team']).replace(' ', '')}"]))]
    return "\n".join(lines)


def stat_post(day, shift=0):
    s = stat_data(day, shift)
    if not s:
        return None
    return {"kind": "stat", "title": f"Stat of the day: {s['title']}", "images": [_stat_image(s, day)],
            "caption": _stat_caption(s, day)}


W, H = A.W, A.H
