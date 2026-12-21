"""
Instagram gonderi icerikleri: veriden ozgun hikaye, Hardwood gorsel, insan gibi yazilmis metin.

  recap (3 kare):  1) Gecenin oyuncusu (takim renginde formasi, numarasi)
                   2) Modelin gecesi: HoopLife Elo modeline gore macin oncesi sanslar, gecenin surprizi,
                      modelin tutturdugu mac sayisi, en nadir skor (Scorigami arsivi), en yakin mac ve en farkli galibiyet
                   3) Skor defteri: tum skorlar ve her macta modelin favorisi (tuttu / tutmadi)
  grid (1 kare):   gunun 3x3 Grid'i, her karede kac oyuncu uyuyor, en zor kare
  mystery (1 kare): "Scouting report": konferans, pozisyon, boy, yas; takim, bolum ve numara karartilmis;
                   dunun cevabi damga olarak

Bugunun cevabi hicbir yerde yok. Fotograf ve logo yok: oyuncular ve takimlar renkleri ve yazilariyla cizilir.
Metinlerde emoji yok; acilis ve soru cumleleri gune gore degisir (her gun ayni kalip okunmasin).
"""
import random

import numpy as np
from datetime import timedelta

from PIL import Image, ImageDraw

from services import ig_art as A

SUFFIX = {"Jr.", "Sr.", "II", "III", "IV", "Jr", "Sr"}
STAT_WORDS = {"PTS": "points", "REB": "rebounds", "AST": "assists", "STL": "steals", "BLK": "blocks", "3PM": "threes"}
POS = {"PG": "Point guard", "SG": "Shooting guard", "G": "Guard", "SF": "Small forward", "PF": "Power forward",
       "F": "Forward", "C": "Center", "G-F": "Wing", "F-G": "Wing", "F-C": "Big", "C-F": "Big"}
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
                          **{k: _n(s, k) for k in ("PTS", "REB", "AST", "STL", "BLK", "TO", "FGM", "FGA", "3Pts", "3PTA", "FTM", "FTA")}})
    perfs.sort(key=lambda p: -p["gs"])
    seen, top = set(), []
    for p in perfs:
        if p["id"] not in seen:
            seen.add(p["id"])
            top.append(p)
    top = top[:3]
    for p in top:
        p["jersey"] = _jersey_no(p["id"])
    data = {"day": et_day, "games": games, "top": top, "model": None, "pending": len(pending)}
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
    lines += ["", "Box scores, playoff odds and nine daily NBA games: link in bio.", ""]
    tags = ["#NBA", "#NBAStats", f"#{nick(p['team']).replace(' ', '')}"]
    if m and m["upset"]:
        tags.append(f"#{nick(m['upset']['winner']).replace(' ', '')}")
    lines.append(" ".join(dict.fromkeys(tags)))
    return "\n".join(lines)


# ==================== 3x3 GRID ====================

def _hardest(g):
    best = None
    for i in range(3):
        for j in range(3):
            if best is None or g["counts"][i][j] < best[0]:
                best = (g["counts"][i][j], i, j)
    return best


def _short(cat):
    """Takim kategorisinde yalnizca takma ad (Chicago Bulls -> Bulls)."""
    if cat["kind"] == "team" and cat["short"].upper() in _teams():
        return nick(cat["short"].upper())
    return cat["label"]


def grid_image(g, n, day):
    from services import grid
    art = A.Art(A.paper(day.isoformat() + "-g"))
    A.header(art, f"DAILY PUZZLE  ·  {_date_label(day)}", "GRID ", accent=f"#{n}",
             sub="Name a player who fits both the row and the column.")
    rows, cols = [grid.label(k) for k in g["rows"]], [grid.label(k) for k in g["cols"]]
    hw, cell, hh = 214, 238, 150
    x0 = (W - hw - 3 * cell) / 2
    top = 300
    hardest = _hardest(g)

    def head(box, cat):
        bx0, by0, bx1, by1 = box
        cx, cy = (bx0 + bx1) / 2, (by0 + by1) / 2
        if cat["kind"] == "team":
            abbr = cat["short"].upper()
            col, alt = colors(abbr)
            tc = A.trim(col, alt)
            art.rect(box, fill=col)
            nk = nick(abbr)
            if abbr in _teams() and cat["label"].endswith(nk):
                city, team = cat["label"][: -len(nk)].strip(), nk
            else:
                words = cat["label"].split()
                city, team = " ".join(words[:-1]), words[-1]
            art.text((cx, cy - 22), city.upper(), "cond-b", art.fit(city.upper(), "cond-b", 22, bx1 - bx0 - 24, spacing=2), tc, anchor="mm", spacing=2)
            art.text((cx, cy + 18), team.upper(), "jersey", art.fit(team.upper(), "jersey", 36, bx1 - bx0 - 22), tc, anchor="mm")
        else:
            size = 30
            lines = art.wrap(cat["label"].upper(), "cond-x", size, bx1 - bx0 - 30)
            if len(lines) > 3:
                size = 25
                lines = art.wrap(cat["label"].upper(), "cond-x", size, bx1 - bx0 - 26)
            lh = size + 3
            y0 = cy - lh * (len(lines) - 1) / 2 - 6
            for k, ln in enumerate(lines):
                art.text((cx, y0 + k * lh), ln, "cond-x", size, A.PAINT, anchor="mm")
            art.rect((cx - 22, y0 + (len(lines) - 1) * lh + size * 0.7, cx + 22, y0 + (len(lines) - 1) * lh + size * 0.7 + 5), fill=A.BALL)

    for j, cat in enumerate(cols):
        cx0 = x0 + hw + j * cell
        head((cx0, top, cx0 + cell, top + hh), cat)
    for i, cat in enumerate(rows):
        cy0 = top + hh + i * cell
        head((x0, cy0, x0 + hw, cy0 + cell), cat)
        for j in range(3):
            cx0 = x0 + hw + j * cell
            cnt = g["counts"][i][j]
            if (i, j) == hardest[1:]:
                art.hatch((cx0, cy0, cx0 + cell, cy0 + cell), A.BALL + (70,), step=16, width=3)
                tw = art.tw("HARDEST", "cond-x", 24, spacing=3)
                art.rect((cx0 + cell / 2 - tw / 2 - 12, cy0 + cell / 2 - 22, cx0 + cell / 2 + tw / 2 + 12, cy0 + cell / 2 + 22), fill=A.CREAM)
                art.text((cx0 + cell / 2, cy0 + cell / 2 + 1), "HARDEST", "cond-x", 24, A.BALL_DK, anchor="mm", spacing=3)
            art.text((cx0 + 14, cy0 + 34), f"{cnt if cnt < 100 else '99+'}", "cond-x", 26, A.PAINT, anchor="ls")
            art.text((cx0 + 18 + art.tw(f"{cnt if cnt < 100 else '99+'}", "cond-x", 26), cy0 + 34), "FIT", "cond-b", 18, A.MUTED, anchor="ls", spacing=1)
    # murekkep cizgileri
    bx1, by1 = x0 + hw + 3 * cell, top + hh + 3 * cell
    for j in range(4):
        x = x0 + hw + j * cell
        art.line([(x, top), (x, by1)], A.PAINT, 4)
    for i in range(4):
        y = top + hh + i * cell
        art.line([(x0, y), (bx1, y)], A.PAINT, 4)
    art.rect((x0, top, bx1, by1), outline=A.PAINT, width=7)
    A.ball(art, x0 + hw / 2, top + hh / 2 - 14, 30)
    art.text((x0 + hw / 2, top + hh / 2 + 40), "9 GUESSES", "cond-x", 22, A.PAINT, anchor="mm", spacing=2)
    k, i, j = hardest
    t = f"Hardest square: {_short(rows[i])} x {_short(cols[j])}. Only {k} player{'s' if k != 1 else ''} fit."
    art.text((W / 2, by1 + 62), t, "sans-s", art.fit(t, "sans-s", 28, W - 96), A.INK, anchor="ms")
    A.sideline(art, "play daily · link in bio")
    return art.jpeg()


def grid_caption(g, n, day):
    from services import grid
    rng = _rng(day, "grid")
    rows = [grid.label(k)["label"] for k in g["rows"]]
    cols = [grid.label(k)["label"] for k in g["cols"]]
    k, i, j = _hardest(g)
    lead = rng.choice([
        f"Grid #{n} is up. Every square needs one player who fits both its row and its column.",
        f"Today's grid, #{n}. Pick a row, pick a column, name a player who fits both.",
        f"Grid #{n}. Nine squares, nine guesses, no repeats.",
    ])
    lines = [lead, "", f"Rows: {', '.join(rows)}", f"Columns: {', '.join(cols)}", "",
             f"The hard one is {rows[i]} and {cols[j]}: only {k} player{'s' if k != 1 else ''} in our database fit.",
             rng.choice(["Got it? Put your answer in the comments.", "Comment your pick for the hardest square.",
                         "How many can you fill without looking anything up?"]),
             "", "Play it with nine guesses: link in bio.", "", "#NBA #NBATrivia #BasketballTrivia"]
    return "\n".join(lines)


# ==================== MYSTERY PLAYER ====================

def _height(inches):
    return f"{inches // 12}'{inches % 12}\""


def hints(a):
    conf = _teams().get(a["team"], ("?",))[0]
    return [("CONFERENCE", f"{conf}ern"), ("POSITION", POS.get(a.get("pos") or "", a.get("pos") or "?")),
            ("HEIGHT", _height(a["height"])), ("AGE", str(a["age"]))]


def mystery_image(a, prev, n, day):
    art = A.Art(A.floor(day.isoformat() + "-p"))
    S = A.S
    bw, bh = 880, 1130
    board = Image.new("RGBA", (bw * S, bh * S), (0, 0, 0, 0))
    bd = ImageDraw.Draw(board)
    bd.rounded_rectangle((0, 0, bw * S - 1, bh * S - 1), radius=22 * S, fill=(118, 78, 44, 255))
    noise = np.random.default_rng(7).normal(0, 7, (bh * S, bw * S))
    arr = np.asarray(board, dtype=np.float32)
    arr[..., :3] += noise[..., None]
    board = Image.fromarray(np.uint8(np.clip(arr, 0, 255)))
    ImageDraw.Draw(board).rounded_rectangle((6 * S, 6 * S, bw * S - 6 * S, bh * S - 6 * S), radius=18 * S, outline=(150, 104, 62, 255), width=3 * S)
    art.paste(board, (100, 116), shadow=(0, 14, 16, 140))

    pw, ph = 790, 1040
    sheet = A.Art(A.paper(day.isoformat() + "-sheet", pw, ph))
    for yy in range(214, ph - 24, 46):
        sheet.line([(24, yy), (pw - 24, yy)], (205, 218, 234), 2)
    sheet.line([(78, 0), (78, ph)], (236, 178, 166), 2)
    sheet.text((100, 104), "SCOUTING REPORT", "jersey", 56, A.PAINT, anchor="ls")
    sheet.text((102, 146), f"MYSTERY PLAYER #{n}  ·  {day.strftime('%b').upper()} {day.day}", "cond-b", 24, A.MUTED, anchor="ls", spacing=3)
    sheet.rect((100, 168, pw - 36, 174), fill=A.PAINT)
    y = 238
    for k, v in hints(a):
        sheet.text((102, y), k, "cond-b", 22, A.MUTED, anchor="ls", spacing=3)
        sheet.text((100, y + 56), v, "jersey", sheet.fit(v, "jersey", 50, 360), A.PAINT, anchor="ls")
        y += 104
    rng = random.Random(f"redact-{day}")
    for k, wbar in (("TEAM", 250), ("DIVISION", 190), ("NUMBER", 92)):
        sheet.text((102, y + 8), k, "cond-b", 22, A.MUTED, anchor="ls", spacing=3)
        x0 = 250
        pts = [(x0 + rng.uniform(-3, 3), y - 22 + rng.uniform(-2, 2)), (x0 + wbar + rng.uniform(-4, 4), y - 24 + rng.uniform(-2, 2)),
               (x0 + wbar + rng.uniform(-4, 4), y + 14 + rng.uniform(-2, 2)), (x0 + rng.uniform(-3, 3), y + 12 + rng.uniform(-2, 2))]
        sheet.d.polygon([(px * S, py * S) for px, py in pts], fill=A.INK)
        y += 56
    sheet.text((102, y + 18), "CLASSIFIED UNTIL YOU GUESS", "cond-x", 22, A.BAD, anchor="ls", spacing=3)
    j = A.jersey(236, A.PAINT, A.PEACH, "?", "", angle=5)
    sheet.paste(j, (468, 206), shadow=(4, 8, 8, 110))
    if prev:
        st = A.stamp(["YESTERDAY'S PLAYER", prev["name"].upper()], color=A.BAD, angle=-6, size=38)
        sheet.paste(st, (pw / 2 + 60 - st.width / S / 2, ph - 82 - st.height / S / 2))
    page = sheet.img.convert("RGBA").rotate(-1.2, resample=Image.BICUBIC, expand=True)
    art.paste(page, (140, 168), shadow=(0, 6, 8, 120))
    clip = Image.new("RGBA", (300 * S, 110 * S), (0, 0, 0, 0))
    cd = ImageDraw.Draw(clip)
    for i in range(110 * S):
        t = i / (110 * S)
        v = int(206 - 60 * t)
        cd.line((0, i, 300 * S, i), fill=(v, v + 3, v + 8, 255))
    m = Image.new("L", clip.size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, 300 * S - 1, 110 * S - 1), radius=16 * S, fill=255)
    clip.putalpha(m)
    cd = ImageDraw.Draw(clip)
    cd.rounded_rectangle((18 * S, 14 * S, 282 * S, 52 * S), radius=10 * S, fill=(226, 229, 234, 255))
    for cx in (60, 240):
        cd.ellipse(((cx - 9) * S, 70 * S, (cx + 9) * S, 88 * S), fill=(120, 124, 130, 255))
    art.paste(clip, (390, 92), shadow=(0, 8, 8, 150))
    A.sideline(art, "guess in the comments")
    return art.jpeg()


def mystery_caption(a, prev, n, day):
    rng = _rng(day, "mystery")
    h = dict(hints(a))
    lead = rng.choice([
        f"Mystery Player #{n}. The scouting report is all you get.",
        f"Mystery Player #{n}. Four clues, one name.",
        f"Mystery Player #{n}. Who fits this report?",
    ])
    lines = [lead, "", f"Conference: {h['CONFERENCE']}", f"Position: {h['POSITION']}", f"Height: {h['HEIGHT']}",
             f"Age: {h['AGE']}", "", rng.choice(["Drop your guess in the comments.", "First guess in the comments?",
                                                 "Guess in the comments, then check it on the site."])]
    if prev:
        lines.append(f"Yesterday's answer was {prev['name']} ({nick(prev['team'])}).")
    lines += ["", "On the site you get eight guesses and team, division and jersey hints after each one: link in bio.", "",
              "#NBA #NBATrivia #GuessThePlayer"]
    return "\n".join(lines)


W, H = A.W, A.H
