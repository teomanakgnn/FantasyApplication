"""
Haftalik donen Instagram formatlari (recap ve stat ig_posts.py'de):

  slate    Bu gecenin maclari: HoopLife Elo modeline gore sanslar, gecenin yazi-turasi
  night    Gecenin sayilari: dun gecenin kutu skorlarindan bes nis rakam (true shooting, stocks, +/-...)
  duel     Iki oyuncu karsi karsiya: gunun istatistik kategorisinin ilk ikisi, sezon ortalamalari
  hotcold  En sicak ve en soguk takimlar: son 10 mac, seri, sayi farki
  odds     Sampiyonluk ve playoff sanslari: binlerce simule edilmis sezon

Her biri veri yoksa None doner; zamanlayici baska formata gecer.
"""
import random
from datetime import datetime, timedelta, timezone

from services import ig_art as A
from services.ig_posts import (_date_label, colors, cutout, face_disc, headshot, nick, recap_data,
                               stat_data, surname)

W, H = A.W, A.H


def _rng(day, key):
    return random.Random(f"{key}-{day.isoformat()}")


def _tags(*teams):
    return " ".join(dict.fromkeys(["#NBA", "#NBAStats"] + [f"#{nick(t).replace(' ', '')}" for t in teams if t]))


def _plug():
    return "Box scores, player stats and playoff odds: link in bio."


# ==================== BU GECE ====================

def slate_data(et_day):
    from services import forecast
    from services.nba_pages import EASTERN
    season = forecast.get_current_season_year()
    games = forecast.season_games(season)
    done = [g for g in games if g["state"] == "post"]
    elo = forecast._ratings(done, season)
    out = []
    for g in games:
        try:
            when = datetime.fromisoformat(g["date"].replace("Z", "+00:00")).astimezone(EASTERN)
        except ValueError:
            continue
        if when.date() != et_day or g["state"] == "post":
            continue
        p = forecast.p_home(elo.get(g["home"], 1500.0), elo.get(g["away"], 1500.0))
        out.append({"home": g["home"], "away": g["away"], "p_home": p, "fav": g["home"] if p >= 0.5 else g["away"],
                    "fav_p": max(p, 1 - p), "tip": when.strftime("%I:%M %p").lstrip("0"), "when": when})
    if not out:
        return None
    out.sort(key=lambda r: r["when"])
    flip = min(out, key=lambda r: abs(r["p_home"] - 0.5))
    lock = max(out, key=lambda r: r["fav_p"])
    return {"day": et_day, "games": out, "flip": flip, "lock": lock}


def slate_image(s, day):
    art = A.Art(A.paper(day.isoformat() + "-sl"))
    A.header(art, f"TONIGHT  ·  {_date_label(s['day'])}", "TONIGHT'S GAMES",
             sub="Win chances from the HoopLife Elo model. Tip times US Eastern.")
    top, bottom = 292, 1150
    rows = s["games"]
    rh = min(200, (bottom - top) / len(rows))
    for i, r in enumerate(rows):
        y = top + rh * i + rh / 2
        art.line([(48, top + rh * (i + 1)), (W - 48, top + rh * (i + 1))], A.RULE, 2)
        cs = min(36, rh * 0.32)
        A.chip(art, (48, y), r["away"], colors(r["away"])[0], size=cs)
        art.text((48 + cs * 3.3, y), "at", "cond-b", cs * 0.8, A.DIM, anchor="lm")
        A.chip(art, (48 + cs * 4.4, y), r["home"], colors(r["home"])[0], size=cs)
        art.text((48 + cs * 8.6, y), r["tip"], "cond-b", min(32, rh * 0.32), A.MUTED, anchor="lm")
        # olasilik cubugu: sol deplasman, sag ev sahibi
        bx0, bx1 = 470, W - 48
        pa = 1 - r["p_home"]
        mid = bx0 + (bx1 - bx0) * pa
        bh = min(52, rh * 0.36)
        art.rect((bx0, y - bh / 2, mid, y + bh / 2), fill=colors(r["away"])[0])
        art.rect((mid, y - bh / 2, bx1, y + bh / 2), fill=colors(r["home"])[0])
        art.rect((mid - 2, y - bh / 2 - 4, mid + 2, y + bh / 2 + 4), fill=A.CREAM)
        art.text((bx0 + 10, y + 1), f"{round(pa * 100)}%", "cond-x", bh * 0.8, A.on(colors(r["away"])[0]), anchor="lm")
        art.text((bx1 - 10, y + 1), f"{round(r['p_home'] * 100)}%", "cond-x", bh * 0.8, A.on(colors(r["home"])[0]), anchor="rm")
        if r is s["flip"]:
            art.text((bx0 + (bx1 - bx0) / 2, y - bh / 2 - 8), "COIN FLIP", "cond-x", 18, A.BALL_DK, anchor="ms", spacing=2)
    f, lk = s["flip"], s["lock"]
    art.text((48, 1196), f"Coin flip: {nick(f['away'])} at {nick(f['home'])}. Safest pick: {nick(lk['fav'])}, {round(lk['fav_p'] * 100)}%.",
             "sans-s", art.fit(f"Coin flip: {nick(f['away'])} at {nick(f['home'])}. Safest pick: {nick(lk['fav'])}, {round(lk['fav_p'] * 100)}%.", "sans-s", 25, W - 96),
             A.INK, anchor="ls")
    A.sideline(art, "tonight")
    return art.jpeg()


def slate_caption(s, day):
    rng = _rng(day, "slate")
    f, lk = s["flip"], s["lock"]
    lines = [rng.choice([f"{len(s['games'])} games tonight. Here is how our model sees them.",
                         f"Tonight's slate: {len(s['games'])} games, and the odds before tip-off.",
                         f"{len(s['games'])} games on the board tonight."]), ""]
    for r in s["games"]:
        lines.append(f"{r['away']} at {r['home']} ({r['tip']} ET): {nick(r['fav'])} {round(r['fav_p'] * 100)}%")
    lines += ["", f"Coin flip of the night: {nick(f['away'])} at {nick(f['home'])}, "
                  f"{round(max(f['p_home'], 1 - f['p_home']) * 100)}-{round(min(f['p_home'], 1 - f['p_home']) * 100)}.",
              f"Safest pick: the {nick(lk['fav'])} at {round(lk['fav_p'] * 100)}%.",
              rng.choice(["Which upset are you calling?", "Who are you taking in the coin flip?", "Where is the model wrong tonight?"]),
              "", "Odds come from HoopLife Elo ratings, updated after every game.", _plug(), "", _tags(f["home"], f["away"])]
    return "\n".join(lines)


# ==================== GECENIN SAYILARI ====================

def _ts(p):
    tsa = 2 * (p["FGA"] + 0.44 * p["FTA"])
    return 100 * p["PTS"] / tsa if tsa else 0


def night_data(et_day):
    data = recap_data(et_day)
    if data.get("pending") or not data["games"] or not data.get("all"):
        return None
    ps = data["all"]
    items = []

    def add(cands, key, fmt):
        cands = [p for p in cands if p["id"] not in {i["p"]["id"] for i in items}]
        if cands:
            p = max(cands, key=key)
            items.append(fmt(p) | {"p": p})

    add([p for p in ps if p["FGA"] >= 15], _ts,
        lambda p: {"num": f"{_ts(p):.1f}%", "title": "True shooting",
                   "line": f"{p['name']}: {p['PTS']} points on {p['FGA']} shots" + (f" and {p['FTA']} free throws" if p["FTA"] else "")})
    add([p for p in ps if p["STL"] + p["BLK"] >= 4], lambda p: p["STL"] + p["BLK"],
        lambda p: {"num": str(p["STL"] + p["BLK"]), "title": "Stocks", "line": f"{p['name']}: {p['STL']} steals, {p['BLK']} blocks"})
    add([p for p in ps if p["PM"] >= 12], lambda p: p["PM"],
        lambda p: {"num": f"+{p['PM']}", "title": "Plus-minus", "line": f"{p['name']} was on the floor for a {p['PM']}-point swing"})
    add([p for p in ps if p["TO"] == 0 and p["AST"] >= 5], lambda p: p["AST"],
        lambda p: {"num": f"{p['AST']}-0", "title": "Assists, no turnovers", "line": f"{p['name']} in {p['MINS']} minutes"})
    add([p for p in ps if p["OREB"] >= 5], lambda p: p["OREB"],
        lambda p: {"num": str(p["OREB"]), "title": "Offensive rebounds", "line": f"{p['name']} kept {p['OREB']} possessions alive"})
    add([p for p in ps if p["3Pts"] >= 5], lambda p: p["3Pts"],
        lambda p: {"num": str(p["3Pts"]), "title": "Threes", "line": f"{p['name']}: {p['3Pts']} of {p['3PTA']} from deep"})
    add([p for p in ps if p["PTS"] >= 15 and 0 < p["MINS"] <= 26], lambda p: p["PTS"] / p["MINS"],
        lambda p: {"num": str(p["PTS"]), "title": "Points in a hurry", "line": f"{p['name']} scored {p['PTS']} in {p['MINS']} minutes"})
    if len(items) < 3:
        return None
    return {"day": et_day, "items": items[:5], "games": len(data["games"])}


def night_image(n, day):
    art = A.Art(A.paper(day.isoformat() + "-nn"))
    A.header(art, f"LAST NIGHT  ·  {_date_label(n['day'])}", "THE NIGHT IN NUMBERS",
             sub=f"The box score lines nobody is talking about, from {n['games']} games.")
    top = 300
    rh = min(186, (1236 - top) / len(n["items"]))
    for i, it in enumerate(n["items"]):
        y = top + rh * i
        art.text((44, y + rh * 0.62), it["num"], "jersey", art.fit(it["num"], "jersey", 96, 300), A.BALL if i == 0 else A.PAINT, anchor="ls")
        img = headshot(it["p"]["id"])
        if img:
            art.paste(face_disc(img, 86), (360, y + rh / 2 - 46))
        x = 466
        art.text((x, y + rh / 2 - 8), it["title"].upper(), "cond-x", 30, A.INK, anchor="ls", spacing=2)
        line = it["line"]
        ls = art.wrap(line, "sans-m", 24, W - 48 - x)
        for k, ln in enumerate(ls[:2]):
            art.text((x, y + rh / 2 + 28 + k * 30), ln, "sans-m", 24, A.MUTED, anchor="ls")
        art.line([(48, y + rh - 2), (W - 48, y + rh - 2)], A.RULE, 2)
    A.sideline(art, "night in numbers")
    return art.jpeg()


def night_caption(n, day):
    rng = _rng(day, "night")
    lines = [rng.choice(["The night in numbers.", "Five numbers from last night that deserve a second look.",
                         "Beyond the headline scorers: last night in numbers."]), ""]
    for it in n["items"]:
        lines.append(f"{it['num']}  {it['title']}. {it['line']}.")
    lines += ["", rng.choice(["Which one surprised you most?", "What did we miss?", "Who had the quietest great game?"]),
              "", _plug(), "", _tags(*[it["p"]["team"] for it in n["items"][:3]])]
    return "\n".join(lines)


# ==================== DUELLO ====================

DUEL_ROWS = [("PTS", lambda r: r["pts"], "{:.1f}"), ("REB", lambda r: r["reb"], "{:.1f}"), ("AST", lambda r: r["ast"], "{:.1f}"),
             ("TS%", lambda r: r["ts"], "{:.1f}"), ("3P%", lambda r: r["tp"], "{:.1f}"),
             ("STOCKS", lambda r: r["stl"] + r["blk"], "{:.1f}"), ("TOV", lambda r: r["tov"], "{:.1f}")]


def duel_data(day, shift=0):
    s = stat_data(day, shift)
    if not s:
        return None
    a, b = s["top"][0], s["top"][1]
    rows = []
    for k, fn, fmt in DUEL_ROWS:
        va, vb = fn(a), fn(b)
        better = (va < vb) if k == "TOV" else (va > vb)
        rows.append({"k": k, "a": fmt.format(va), "b": fmt.format(vb), "va": va, "vb": vb,
                     "win": "a" if better and va != vb else "b" if va != vb else None})
    score = (sum(r["win"] == "a" for r in rows), sum(r["win"] == "b" for r in rows))
    return {"cat": s, "a": a, "b": b, "rows": rows, "score": score}


def duel_image(d, day):
    art = A.Art(A.paper(day.isoformat() + "-du"))
    A.header(art, f"PLAYER DUEL  ·  {_date_label(day)}", f"{surname(d['a']['name']).upper()} VS {surname(d['b']['name']).upper()}",
             sub=f"The top two in {d['cat']['title'].lower()}. Season averages.")
    top, ph = 286, 430
    for side, p, x0, x1 in (("a", d["a"], 48, W / 2 - 6), ("b", d["b"], W / 2 + 6, W - 48)):
        col, _ = colors(p["team"])
        art.rect((x0, top, x1, top + ph), fill=col)
        img = headshot(p["id"])
        if img:
            c = cutout(img, 330)
            art.paste(c, ((x0 + x1) / 2 - c.width / A.S / 2, top + ph - 92 - c.height / A.S))
        art.rect((x0, top + ph - 92, x1, top + ph), fill=A.PAINT)
        nm = p["name"].upper()
        art.text(((x0 + x1) / 2, top + ph - 52), nm, "jersey", art.fit(nm, "jersey", 34, x1 - x0 - 30), A.WHITE, anchor="mm")
        art.text(((x0 + x1) / 2, top + ph - 18), f"{nick(p['team']).upper()}  ·  {d['cat']['top'][0 if side == 'a' else 1]['shown']}",
                 "cond-b", 20, A.PEACH, anchor="mm", spacing=2)
    art.ellipse((W / 2 - 44, top + ph / 2 - 80, W / 2 + 44, top + ph / 2 + 8), fill=A.BALL, outline=A.CREAM, width=5)
    art.text((W / 2, top + ph / 2 - 34), "VS", "jersey", 34, A.WHITE, anchor="mm")
    y = top + ph + 20
    rh = 62
    for r in d["rows"]:
        cy = y + rh / 2
        art.text((W / 2, cy), r["k"], "cond-x", 24, A.MUTED, anchor="mm", spacing=2)
        tot = (abs(r["va"]) + abs(r["vb"])) or 1
        half = W / 2 - 48 - 150
        wa, wb = half * abs(r["va"]) / tot * 1.6, half * abs(r["vb"]) / tot * 1.6
        wa, wb = min(wa, half), min(wb, half)
        ca = A.BALL if r["win"] == "a" else A.RULE
        cb = A.BALL if r["win"] == "b" else A.RULE
        art.rect((W / 2 - 70 - wa, cy - 9, W / 2 - 70, cy + 9), fill=ca)
        art.rect((W / 2 + 70, cy - 9, W / 2 + 70 + wb, cy + 9), fill=cb)
        art.text((48, cy + 2), r["a"], "jersey", 34, A.INK if r["win"] == "a" else A.DIM, anchor="lm")
        art.text((W - 48, cy + 2), r["b"], "jersey", 34, A.INK if r["win"] == "b" else A.DIM, anchor="rm")
        art.line([(48, y + rh), (W - 48, y + rh)], A.RULE, 2)
        y += rh
    sa, sb = d["score"]
    lead = d["a"] if sa > sb else d["b"] if sb > sa else None
    t = f"{surname(lead['name'])} takes it, {max(sa, sb)}-{min(sa, sb)}." if lead else f"Dead even, {sa}-{sb}."
    art.text((W / 2, y + 52), t, "jersey", 40, A.PAINT, anchor="ms")
    A.sideline(art, "player duel")
    return art.jpeg()


def duel_caption(d, day):
    rng = _rng(day, "duel")
    a, b = d["a"], d["b"]
    lines = [rng.choice([f"{a['name']} or {b['name']}?", f"Player duel: {a['name']} vs {b['name']}.",
                         f"The top two in {d['cat']['title'].lower()}, side by side."]), ""]
    for r in d["rows"]:
        lines.append(f"{r['k']}: {r['a']} vs {r['b']}")
    sa, sb = d["score"]
    lines += ["", f"{d['cat']['title']} ({d['cat']['sub'][0].lower() + d['cat']['sub'][1:]}): "
                  f"{a['name']} {d['cat']['top'][0]['shown']}, {b['name']} {d['cat']['top'][1]['shown']}.",
              rng.choice(["Who are you taking?", "Pick one for the rest of the season.", "Which side are you on?"]),
              "", _plug(), "", _tags(a["team"], b["team"])]
    return "\n".join(lines)


# ==================== SICAK / SOGUK ====================

def hotcold_data():
    from services import forecast
    games = [g for g in forecast.season_games() if g["state"] == "post" and g["hs"] is not None]
    teams = {}
    for g in games:
        for t, own, opp in ((g["home"], g["hs"], g["as"]), (g["away"], g["as"], g["hs"])):
            teams.setdefault(t, []).append((own > opp, own - opp))
    rows = []
    for t, res in teams.items():
        if len(res) < 10:
            continue
        last = res[-10:]
        w = sum(1 for x in last if x[0])
        streak, kind = 0, res[-1][0]
        for x in reversed(res):
            if x[0] != kind:
                break
            streak += 1
        rows.append({"team": t, "w": w, "l": 10 - w, "diff": sum(x[1] for x in last) / 10,
                     "streak": f"{'W' if kind else 'L'}{streak}", "rec": (sum(x[0] for x in res), sum(not x[0] for x in res)),
                     "seq": [bool(x[0]) for x in last]})
    if len(rows) < 6:
        return None
    rows.sort(key=lambda r: (-r["w"], -r["diff"]))
    return {"hot": rows[:3], "cold": rows[-3:][::-1]}


def hotcold_image(h, day):
    art = A.Art(A.paper(day.isoformat() + "-hc"))
    A.header(art, f"FORM GUIDE  ·  {_date_label(day)}", "HOT & COLD", sub="The last ten games: record, streak and point margin.")
    y = 290
    for label, rows, color in (("HOT", h["hot"], A.BALL), ("COLD", h["cold"], (52, 104, 168))):
        art.text((48, y + 34), label, "jersey", 46, color, anchor="ls")
        art.rect((48 + art.tw(label, "jersey", 46) + 18, y + 18, W - 48, y + 24), fill=color)
        y += 58
        for r in rows:
            col, alt = colors(r["team"])
            art.rect((48, y, 300, y + 120), fill=col)
            tc = alt if A.contrast(col, alt) >= 3.5 else A.on(col)
            art.text((174, y + 46), nick(r["team"]).upper(), "jersey", art.fit(nick(r["team"]).upper(), "jersey", 34, 230), tc, anchor="mm")
            art.text((174, y + 86), f"{r['rec'][0]}-{r['rec'][1]}", "cond-b", 24, tc, anchor="mm", spacing=2)
            art.rect((300, y, W - 48, y + 120), fill=A.CREAM)
            for k, (lab, val) in enumerate((("LAST 10", f"{r['w']}-{r['l']}"), ("STREAK", r["streak"]),
                                             ("MARGIN", f"{r['diff']:+.1f}"))):
                cx = 300 + (W - 48 - 300) / 3 * (k + 0.5)
                art.text((cx, y + 44), lab, "cond-b", 20, A.MUTED, anchor="mm", spacing=2)
                art.text((cx, y + 88), val, "jersey", 44, color if k == 0 else A.PAINT, anchor="mm")
            y += 132
        y += 22
    A.sideline(art, "form guide")
    return art.jpeg()


def hotcold_caption(h, day):
    rng = _rng(day, "hotcold")
    lines = [rng.choice(["Who is rolling and who is sliding? The last ten games.", "Form guide: the hottest and coldest teams right now.",
                         "Hot and cold, last ten games."]), "", "Hot:"]
    lines += [f"{nick(r['team'])}: {r['w']}-{r['l']}, {r['streak']}, {r['diff']:+.1f} per game" for r in h["hot"]]
    lines += ["", "Cold:"] + [f"{nick(r['team'])}: {r['w']}-{r['l']}, {r['streak']}, {r['diff']:+.1f} per game" for r in h["cold"]]
    lines += ["", rng.choice(["Which streak ends first?", "Buying or selling the hot teams?", "Who turns it around?"]),
              "", _plug(), "", _tags(h["hot"][0]["team"], h["cold"][0]["team"])]
    return "\n".join(lines)


# ==================== SAMPIYONLUK SANSLARI ====================

def odds_data():
    from services import forecast
    f = forecast.forecast()
    if not f or not f.get("teams"):
        return None
    teams = sorted(f["teams"], key=lambda t: -t["title"])[:8]
    if teams[0]["title"] <= 0:
        return None
    return {"teams": teams, "sims": f["sims"], "left": f["left"]}


def odds_image(o, day):
    art = A.Art(A.paper(day.isoformat() + "-od"))
    A.header(art, f"HOOPLIFE MODEL  ·  {_date_label(day)}", "TITLE ODDS",
             sub=f"{o['sims']:,} simulated seasons, {o['left']} games still to play.")
    art.text((W - 48, 290), "PLAYOFFS", "cond-b", 20, A.DIM, anchor="rs", spacing=2)
    art.text((620, 290), "TITLE", "cond-b", 20, A.DIM, anchor="rs", spacing=2)
    top, rh = 306, 116
    mx = o["teams"][0]["title"]
    for i, t in enumerate(o["teams"]):
        y = top + rh * i
        col, alt = colors(t["abbr"])
        art.text((48, y + rh / 2 + 2), str(i + 1), "jersey", 40, A.DIM, anchor="lm")
        A.chip(art, (100, y + rh / 2 - 18), t["abbr"], col, size=26)
        art.text((100, y + rh / 2 + 30), f"{t['nick'].upper()}  {t['w']}-{t['l']}", "cond-b", 22, A.MUTED, anchor="ls", spacing=1)
        bx0, bx1 = 330, 620
        art.rect((bx0, y + rh / 2 - 14, bx1, y + rh / 2 + 14), fill=A.CREAM2)
        art.rect((bx0, y + rh / 2 - 14, bx0 + (bx1 - bx0) * t["title"] / mx, y + rh / 2 + 14), fill=A.BALL if i == 0 else A.PAINT)
        art.text((bx1 + 14, y + rh / 2 + 2), f"{t['title'] * 100:.1f}%", "jersey", 40, A.BALL if i == 0 else A.PAINT, anchor="lm")
        art.text((W - 48, y + rh / 2 + 2), f"{t['playoffs'] * 100:.0f}%", "cond-x", 32, A.INK, anchor="rm")
        art.line([(48, y + rh), (W - 48, y + rh)], A.RULE, 2)
    A.sideline(art, "title odds")
    return art.jpeg()


def odds_caption(o, day):
    rng = _rng(day, "odds")
    t = o["teams"]
    lines = [rng.choice([f"Title odds after {o['sims']:,} simulated seasons.", "Who wins it all? Our model's title odds.",
                         "The championship picture, by the numbers."]), ""]
    lines += [f"{i}. {x['nick']} ({x['w']}-{x['l']}): {x['title'] * 100:.1f}% title, {x['playoffs'] * 100:.0f}% playoffs"
              for i, x in enumerate(t, 1)]
    lines += ["", f"The {t[0]['nick']} lead the field. {o['left']} games still to play.",
              rng.choice(["Too high, too low?", "Who is the model sleeping on?", "Which team is overrated here?"]),
              "", "Full playoff odds for all 30 teams: link in bio.", "", _tags(t[0]["abbr"], t[1]["abbr"])]
    return "\n".join(lines)


# ==================== GONDERI ====================

def build(kind, day):
    """Gonderi: {kind, title, images, caption} ya da None."""
    et_today = day                         # 16:00 ve 22:00 UTC'de ABD Dogu tarihi ayni gun
    if kind == "slate":
        s = slate_data(et_today)
        return s and {"kind": kind, "title": "Tonight's games", "images": [slate_image(s, day)], "caption": slate_caption(s, day)}
    if kind == "night":
        n = night_data(et_today - timedelta(days=1))
        return n and {"kind": kind, "title": "The night in numbers", "images": [night_image(n, day)], "caption": night_caption(n, day)}
    if kind == "duel":
        d = duel_data(day)
        return d and {"kind": kind, "title": "Player duel", "images": [duel_image(d, day)], "caption": duel_caption(d, day)}
    if kind == "hotcold":
        h = hotcold_data()
        return h and {"kind": kind, "title": "Hot & cold", "images": [hotcold_image(h, day)], "caption": hotcold_caption(h, day)}
    if kind == "odds":
        o = odds_data()
        return o and {"kind": kind, "title": "Title odds", "images": [odds_image(o, day)], "caption": odds_caption(o, day)}
    return None
