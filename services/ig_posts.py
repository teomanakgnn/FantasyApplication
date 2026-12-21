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
    data = {"day": et_day, "games": games, "top": top, "model": None}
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
    c = A.floor(seed)
    d = A.lane(c, 200, 880, 392, ft_radius=150)
    A.spaced(d, (540, 62), "PLAYER OF THE NIGHT", A.font("cond-x", 36), A.PEACH, spacing=7, anchor="m")
    A.spaced(d, (540, 106), _date_label(data["day"]), A.font("cond-b", 26), A.WHITE, spacing=4, anchor="m")
    color, alt = colors(p["team"])
    A.jersey(c, 540, 140, 286, color, alt, p["jersey"], surname(p["name"]))
    d = ImageDraw.Draw(c)
    d.text((540, 594), p["name"].upper(), font=A.fit(d, p["name"].upper(), "jersey", 66, 960), fill=A.PAINT, anchor="mm")
    res = f"{nick(p['team'])} {'beat' if p['won'] else 'fell to'} the {nick(p['opp'])} {p['own']}-{p['oppsc']}".upper()
    A.spaced(d, (540, 648), res, A.fit(d, res, "cond-b", 30, 900, spacing=2), A.MUTED, spacing=2, anchor="m")

    box = (70, 690, 1010, 918)
    A.sheet(c, box)
    blocks = stat_blocks(p)
    cw = (box[2] - box[0]) / 3
    for i, (k, v) in enumerate(blocks):
        cx = box[0] + cw * i + cw / 2
        d.text((cx, 788), str(v), font=A.font("jersey", 112), fill=A.BALL if i == 0 else A.PAINT, anchor="mm")
        A.spaced(d, (cx, 876), {"3PM": "THREES"}.get(k, STAT_WORDS[k].upper()), A.font("cond-b", 28), A.MUTED, spacing=4, anchor="m")
        if i:
            d.line((box[0] + cw * i, 726, box[0] + cw * i, 896), fill=A.RULE, width=3)
    d.text((540, 950), shooting(p), font=A.font("sans-m", 28), fill=A.MUTED, anchor="mm")

    rest = data["top"][1:3]
    if rest:
        box = (70, 984, 1010, 984 + 62 + 88 * len(rest))
        A.sheet(c, box, stripe=A.BALL)
        A.spaced(d, (100, 1026), "ALSO BIG LAST NIGHT", A.font("cond-x", 24), A.BALL_DK, spacing=4)
        y = 1080
        for q in rest:
            col, _ = colors(q["team"])
            cw_ = A.chip(c, (100, y), q["team"], col, size=30)
            d.text((100 + cw_ + 18, y), q["name"], font=A.fit(d, q["name"], "cond-x", 40, 440), fill=A.INK, anchor="lm")
            line = "  ".join(f"{v} {k}" for k, v in stat_blocks(q))
            d.text((980, y), line, font=A.font("jersey", 32), fill=A.PAINT, anchor="rm")
            y += 88
    A.sideline(c, right=f"1 / {total}  ·  swipe")
    return A.jpeg(c)


def _team_line(r):
    return f"{nick(r['winner'])} {max(r['hs'], r['as'])}, {nick(r['loser'])} {min(r['hs'], r['as'])}"


def _slide_model(data, seed, total):
    m = data["model"]
    c = A.floor(seed + "-m")
    d = A.apron(c, 210, "THE MODEL'S NIGHT", "HoopLife Elo · odds before tip-off")
    box = (70, 268, 1010, 752)
    A.sheet(c, box, stripe=A.BALL)
    u = m["upset"]
    if u:
        A.spaced(d, (540, 322), "UPSET OF THE NIGHT", A.font("cond-x", 32), A.BALL_DK, spacing=6, anchor="m")
        d.text((540, 468), f"{round(u['win_p'] * 100)}%", font=A.font("jersey", 200), fill=A.BALL, anchor="mm")
        where = "at the" if not u["winner_home"] else "at home against the"
        t = f"The {poss(u['winner'])} chance {where} {nick(u['loser'])}"
        d.text((540, 600), t, font=A.fit(d, t, "sans-m", 34, 860), fill=A.INK, anchor="mm")
        won = f"THEY WON BY {u['margin']}"
        A.spaced(d, (540, 660), won, A.font("cond-x", 44), A.PAINT, spacing=3, anchor="m")
        wc, _ = colors(u["winner"])
        lc, _ = colors(u["loser"])
        A.chip(c, (514, 712), u["winner"], wc, size=28, anchor="r")
        d.text((540, 712), "@" if not u["winner_home"] else "vs", font=A.font("cond-b", 28), fill=A.DIM, anchor="mm")
        A.chip(c, (566, 712), u["loser"], lc, size=28)
    else:
        A.spaced(d, (540, 322), "NO UPSETS", A.font("cond-x", 32), A.BALL_DK, spacing=6, anchor="m")
        n = m["record"][1]
        d.text((540, 470), f"{n}-0", font=A.font("jersey", 200), fill=A.BALL, anchor="mm")
        d.text((540, 610), "Every pre-game favorite won.", font=A.font("sans-m", 34), fill=A.INK, anchor="mm")

    right, n = m["record"]
    for i, (lab, big, small) in enumerate((
            ("MODEL RECORD", f"{right}-{n - right}", f"favorites won {right} of {n}"),
            (("SCORIGAMI" if m["rarest"]["seen"] == 0 else "RAREST FINAL"), m["rarest"]["key"],
             "first time ever in the NBA" if m["rarest"]["seen"] == 0 else
             f"{m['rarest']['seen']} time{'s' if m['rarest']['seen'] != 1 else ''} before in NBA history"))):
        x0 = 70 + i * 480
        b = (x0, 792, x0 + 460, 1040)
        A.sheet(c, b)
        cx = x0 + 230
        A.spaced(d, (cx, 846), lab, A.font("cond-x", 26), A.MUTED, spacing=4, anchor="m")
        d.text((cx, 930), big, font=A.fit(d, big, "jersey", 92, 420), fill=A.PAINT, anchor="mm")
        d.text((cx, 1004), small, font=A.fit(d, small, "sans-m", 24, 420), fill=A.MUTED, anchor="mm")

    b = (70, 1080, 1010, 1220)
    A.sheet(c, b, stripe=None, fill=A.CREAM2)
    for i, (lab, r, val) in enumerate((("CLOSEST", m["closest"], f"by {m['closest']['margin']}"),
                                       ("BIGGEST WIN", m["biggest"], f"by {m['biggest']['margin']}"))):
        x = 100 + i * 470
        A.spaced(d, (x, 1118), lab, A.font("cond-x", 22), A.BALL_DK, spacing=4)
        t = f"{nick(r['winner'])} over the {nick(r['loser'])}, {val}"
        d.text((x, 1170), t, font=A.fit(d, t, "cond-b", 32, 420), fill=A.INK, anchor="lm")
    d.line((540, 1100, 540, 1200), fill=A.RULE, width=3)
    A.sideline(c, right=f"2 / {total}")
    return A.jpeg(c)


def _slide_scores(data, seed, total):
    m = data["model"]
    rows = m["rows"] if m else [{"home": g["home_team"], "away": g["away_team"], "hs": int(g["home_score"] or 0),
                                 "as": int(g["away_score"] or 0), "game": g} for g in data["games"]]
    c = A.floor(seed + "-s")
    d = A.apron(c, 190, "FINAL SCORES", _date_label(data["day"]))
    box = (56, 240, 1024, 1222)
    A.sheet(c, box)
    A.spaced(d, (96, 290), "AWAY", A.font("cond-b", 22), A.DIM, spacing=4)
    A.spaced(d, (470, 290), "HOME", A.font("cond-b", 22), A.DIM, spacing=4)
    if m:
        A.spaced(d, (990, 290), "MODEL'S PICK", A.font("cond-b", 22), A.DIM, spacing=4, anchor="r")
    top, bottom = 318, 1196
    rh = min(86, (bottom - top) / max(len(rows), 1))
    sf = A.font("jersey", min(46, rh * 0.56))
    for i, r in enumerate(rows):
        y = top + rh * i + rh / 2
        if i:
            d.line((84, top + rh * i, 996, top + rh * i), fill=A.RULE, width=2)
        hw, aw = r["hs"] > r["as"], r["as"] > r["hs"]
        ac, _ = colors(r["away"])
        hc, _ = colors(r["home"])
        A.chip(c, (96, y), r["away"], ac, size=min(30, rh * 0.36))
        d.text((330, y + 2), str(r["as"]), font=sf, fill=A.INK if aw else A.DIM, anchor="rm")
        d.text((390, y), "@", font=A.font("cond-b", 26), fill=A.DIM, anchor="mm")
        d.text((450, y + 2), str(r["hs"]), font=sf, fill=A.INK if hw else A.DIM, anchor="lm")
        A.chip(c, (580, y), r["home"], hc, size=min(30, rh * 0.36))
        status = str(r["game"].get("status", ""))
        if "/" in status:
            d.text((540, y), status.split("/", 1)[1], font=A.font("cond-x", 20), fill=A.BALL, anchor="mm")
        if m:
            fc, _ = colors(r["fav"])
            A.chip(c, (790, y), r["fav"], fc, size=min(26, rh * 0.32), anchor="r")
            d.text((808, y + 1), f"{round(r['fav_p'] * 100)}%", font=A.font("cond-x", min(36, rh * 0.44)), fill=A.PAINT, anchor="lm")
            (A.check if r["right"] else A.cross)(d, 960, y, min(30, rh * 0.38))
    A.sideline(c, right=f"{total} / {total}")
    return A.jpeg(c)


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
    c = A.floor(day.isoformat() + "-g")
    d = A.apron(c, 196, f"GRID #{n}", "Name a player for every square")
    rows, cols = [grid.label(k) for k in g["rows"]], [grid.label(k) for k in g["cols"]]
    m, gap, hw, hh = 56, 14, 222, 150
    cell = (W - 2 * m - hw - 3 * gap) // 3
    top = 236
    hardest = _hardest(g)

    def header(box, cat):
        x0, y0, x1, y1 = box
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        if cat["kind"] == "team":
            abbr = cat["short"]
            col, alt = colors(abbr.upper())
            A.shadow(c, box, 14)
            d.rounded_rectangle(box, radius=14, fill=col)
            A.pebble(c, box, alpha=12)
            tc = A.trim(col, alt)
            nk = nick(abbr.upper())
            if abbr.upper() in _teams() and cat["label"].endswith(nk):
                city, team = cat["label"][: -len(nk)].strip(), nk
            else:
                words = cat["label"].split()
                city, team = " ".join(words[:-1]), words[-1]
            A.spaced(d, (cx, cy - 30), city.upper(), A.fit(d, city.upper(), "cond-b", 24, x1 - x0 - 24, spacing=2), tc, spacing=2, anchor="m")
            d.text((cx, cy + 18), team.upper(), font=A.fit(d, team.upper(), "jersey", 40, x1 - x0 - 24), fill=tc, anchor="mm")
        else:
            A.sheet(c, box, stripe=A.BALL, radius=14)
            f = A.font("cond-x", 34)
            lines = A.wrap(d, cat["label"].upper(), f, x1 - x0 - 30)
            if len(lines) > 3:
                f = A.font("cond-x", 27)
                lines = A.wrap(d, cat["label"].upper(), f, x1 - x0 - 26)
            lh = f.size + 4
            for k, ln in enumerate(lines):
                d.text((cx, cy + 6 - lh * (len(lines) - 1) / 2 + k * lh), ln, font=f, fill=A.PAINT, anchor="mm")

    for j, cat in enumerate(cols):
        x0 = m + hw + gap + j * (cell + gap)
        header((x0, top, x0 + cell, top + hh), cat)
    for i, cat in enumerate(rows):
        y0 = top + hh + gap + i * (cell + gap)
        header((m, y0, m + hw, y0 + cell), cat)
        for j in range(3):
            x0 = m + hw + gap + j * (cell + gap)
            hard = (i, j) == hardest[1:]
            fill = A.BALL if hard else A.PAINT
            A.shadow(c, (x0, y0, x0 + cell, y0 + cell), 8, blur=8, offset=5, alpha=60)
            d.rounded_rectangle((x0, y0, x0 + cell, y0 + cell), radius=8, fill=fill)
            A.pebble(c, (x0, y0, x0 + cell, y0 + cell), alpha=14)
            d.rounded_rectangle((x0 + 12, y0 + 12, x0 + cell - 12, y0 + cell - 12), radius=4, outline=A.WHITE, width=5)
            q = (255, 210, 180) if hard else (70, 104, 146)
            d.text((x0 + cell / 2, y0 + cell / 2 - 12), "?", font=A.font("jersey", 96), fill=q, anchor="mm")
            cnt = g["counts"][i][j]
            lab = ("HARDEST · " if hard else "") + (f"{cnt} FIT" if cnt < 100 else "99+ FIT")
            A.spaced(d, (x0 + cell / 2, y0 + cell - 40), lab, A.font("cond-x", 22), A.WHITE if hard else A.PEACH, spacing=2, anchor="m")
    y = top + hh + gap + 3 * (cell + gap) + 6
    box = (m, y, W - m, 1230)
    A.sheet(c, box, stripe=None, fill=A.CREAM2)
    k, i, j = hardest
    t = f"Hardest square: {_short(rows[i])} x {_short(cols[j])}. Only {k} player{'s' if k != 1 else ''} fit."
    nf = A.font("sans-s", 27)
    lines = A.wrap(d, t, nf, W - 2 * m - 70)
    for idx, ln in enumerate(lines[:2]):
        d.text((540, (y + 1230) / 2 + (idx - (len(lines[:2]) - 1) / 2) * 38), ln, font=nf, fill=A.INK, anchor="mm")
    A.sideline(c, right="9 guesses · play daily")
    return A.jpeg(c)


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
    c = A.floor(day.isoformat() + "-p")
    d = ImageDraw.Draw(c)
    board = (96, 120, 984, 1226)
    A.shadow(c, board, 22, blur=18, offset=12, alpha=110)
    d.rounded_rectangle(board, radius=22, fill=(132, 88, 48))
    A.pebble(c, board, alpha=18, step=4)
    d.rounded_rectangle((board[0] + 6, board[1] + 6, board[2] - 6, board[3] - 6), radius=18, outline=(160, 112, 66), width=3)

    pw, ph = 800, 1036
    paper = Image.new("RGBA", (pw, ph), A.CREAM + (255,))
    pd = ImageDraw.Draw(paper)
    for yy in range(186, ph - 30, 46):
        pd.line((30, yy, pw - 30, yy), fill=(214, 224, 236), width=2)
    pd.line((88, 0, 88, ph), fill=(240, 190, 180), width=2)
    pd.text((110, 70), "SCOUTING REPORT", font=A.font("jersey", 54), fill=A.PAINT, anchor="lm")
    A.spaced(pd, (112, 124), f"MYSTERY PLAYER #{n}  ·  {day.strftime('%b').upper()} {day.day}", A.font("cond-b", 26), A.MUTED, spacing=3)
    pd.rectangle((110, 152, pw - 40, 157), fill=A.PAINT)
    y = 210
    for k, v in hints(a):
        A.spaced(pd, (112, y), k, A.font("cond-b", 24), A.MUTED, spacing=3)
        pd.text((112, y + 56), v, font=A.fit(pd, v, "jersey", 52, 380), fill=A.PAINT, anchor="lm")
        y += 112
    for k, wbar in (("TEAM", 250), ("DIVISION", 190), ("NUMBER", 90)):
        A.spaced(pd, (112, y), k, A.font("cond-b", 24), A.MUTED, spacing=3)
        pd.rectangle((260, y - 18, 260 + wbar, y + 18), fill=A.INK)
        y += 56
    A.spaced(pd, (112, y + 10), "CLASSIFIED UNTIL YOU GUESS", A.font("cond-x", 22), A.BAD, spacing=3)
    A.jersey(paper, 610, 196, 250, A.PAINT, A.PEACH, "?", "")
    if prev:
        A.stamp(paper, (pw / 2 + 60, ph - 92), ["YESTERDAY'S PLAYER", prev["name"].upper()], color=A.BAD, angle=-6, size=42)
    paper = paper.rotate(-1.3, resample=Image.BICUBIC, expand=True)
    A.shadow(c, (140, 176, 140 + pw, 176 + ph - 30), 4, blur=10, offset=6, alpha=80)
    c.paste(paper, (140, 168), paper)
    clip = (410, 96, 670, 186)
    A.shadow(c, clip, 14, blur=8, offset=6, alpha=90)
    d.rounded_rectangle(clip, radius=14, fill=(178, 182, 188))
    d.rounded_rectangle((clip[0] + 10, clip[1] + 10, clip[2] - 10, clip[3] - 30), radius=8, fill=(204, 208, 214))
    d.ellipse((520, 110, 560, 150), fill=(132, 88, 48))
    A.sideline(c, right="guess in the comments")
    return A.jpeg(c)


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


W = A.W
