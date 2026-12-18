"""
Gunun hikayesi (/nba/story): dunku maclardan kisa bir haber.

Her sabah (ABD Dogu 06:00 sonrasi) dunku biten maclardan olgular toplanir:
skorlar, izlenme puani en yuksek mac, en buyuk bireysel geceler, tarihte ilk
kez gorulen skorlar (Scorigami), sampiyonluk olasiliklarindaki degisim.
Claude bu olgulardan bir haber yazar; istemde yalnizca bu veri var, sayi
uydurmamasi istenir. API yoksa ya da hata verirse sablon metin kullanilir.
Sonuc app_settings'te "story:YYYY-MM-DD" olarak saklanir.
"""
import json
from datetime import datetime, timedelta

import anthropic

import config
from services.nba_pages import EASTERN, games_on, nick, today_et

TIMEOUT = 60
SYSTEM = """You write the daily NBA story for a basketball stats site: a short news piece about last night's games.

Use only the facts in the request. Do not add any number, name, record, streak or claim that is not in the facts. If a fact is not given, leave it out.

Lead with the most interesting thing: usually the best game of the night (highest watch rating) or the biggest individual performance; a brand-new final score never seen in NBA history (a "scorigami") or a big swing in title odds are also good leads. Then cover two or three other games or notes briefly.

Write in plain, lively English for basketball fans. No markdown, no emoji, no hashtags, no exclamation marks. Headline: up to 12 words. Dek: one sentence. Body: three or four short paragraphs, 150 to 220 words in total."""
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["headline", "dek", "paragraphs"],
          "properties": {"headline": {"type": "string"}, "dek": {"type": "string"},
                         "paragraphs": {"type": "array", "items": {"type": "string"}}}}


def _key(day):
    return f"story:{day.isoformat()}"


def _top_lines(game_id):
    from web import stats
    rows = stats.boxscore(game_id, final=True) or []
    out = []
    for r in rows:
        try:
            pts, reb, ast = int(float(r.get("PTS") or 0)), int(float(r.get("REB") or 0)), int(float(r.get("AST") or 0))
            stl, blk = int(float(r.get("STL") or 0)), int(float(r.get("BLK") or 0))
        except (TypeError, ValueError):
            continue
        tens = sum(1 for v in (pts, reb, ast, stl, blk) if v >= 10)
        out.append({"player": r.get("PLAYER") or r.get("Name"), "team": r.get("TEAM"), "pts": pts, "reb": reb, "ast": ast,
                    "stl": stl, "blk": blk, "triple_double": tens >= 3})
    out.sort(key=lambda x: -(x["pts"] + 1.2 * x["reb"] + 1.5 * x["ast"] + 3 * (x["stl"] + x["blk"])))
    return out[:3]


def facts(day, wait=40):
    """Bir gunun (ABD Dogu) biten maclarindan olgular. wait: izlenme puanlari icin en fazla bekleme."""
    from services import watchability
    games = [g for g in games_on(day) if g.get("final")]
    if not games:
        return None
    ratings = watchability.ratings([g["game_id"] for g in games], timeout=wait)
    out = []
    for g in games:
        try:
            a, h = int(g.get("away_score") or 0), int(g.get("home_score") or 0)
        except ValueError:
            continue
        w = ratings.get(g["game_id"]) or {}
        out.append({"away": nick(g.get("away_team")), "home": nick(g.get("home_team")), "away_pts": a, "home_pts": h,
                    "status": g.get("status"), "watch_rating": w.get("score"), "watch_tags": w.get("tags") or [],
                    "top_players": _top_lines(g["game_id"]), "id": g["game_id"]})
    out.sort(key=lambda x: -(x["watch_rating"] or 0))
    f = {"date": day.strftime("%A, %B ") + str(day.day), "games": out}
    # Tarihte ilk kez gorulen skorlar
    try:
        from services import history as hs
        sg = hs.data()["scorigami"]
        f["scorigami"] = [f"{max(x['away_pts'], x['home_pts'])}-{min(x['away_pts'], x['home_pts'])} ({x['away']} at {x['home']})"
                          for x in out if f"{max(x['away_pts'], x['home_pts'])}-{min(x['away_pts'], x['home_pts'])}" not in sg]
    except Exception:
        f["scorigami"] = []
    # Sampiyonluk olasiliklari: bugunku tahmin ve onceki gunun kaydi
    try:
        from services import forecast
        from services.database import db
        fc = forecast.forecast()
        now = {r["abbr"]: round(r["title"] * 100, 1) for r in fc["teams"]} if fc else {}
        prev = json.loads(db.get_setting(f"odds:{(day - timedelta(days=1)).isoformat()}") or "{}") if db.available else {}
        if now and db.available:
            db.set_setting(f"odds:{day.isoformat()}", json.dumps(now))
        moves = []
        for abbr, p in now.items():
            if abbr in prev and abs(p - prev[abbr]) >= 2:
                moves.append({"team": nick(abbr), "title_odds_now": p, "title_odds_before": prev[abbr]})
        f["title_odds_moves"] = sorted(moves, key=lambda m: -abs(m["title_odds_now"] - m["title_odds_before"]))[:3]
        f["title_favorites"] = [{"team": nick(a), "title_odds": p} for a, p in sorted(now.items(), key=lambda kv: -kv[1])[:3]]
    except Exception as exc:
        print(f"story odds failed: {exc}")
    return f


def _n(v, word):
    return f"{v} {word}{'' if v == 1 else 's'}"


def _line(p):
    parts = [_n(p["pts"], "point")]
    if p["reb"] >= 5:
        parts.append(_n(p["reb"], "rebound"))
    if p["ast"] >= 5:
        parts.append(_n(p["ast"], "assist"))
    if p["blk"] >= 4:
        parts.append(_n(p["blk"], "block"))
    if p["stl"] >= 4:
        parts.append(_n(p["stl"], "steal"))
    text = ", ".join(parts[:-1]) + (" and " if len(parts) > 1 else "") + parts[-1]
    return text + (", a triple-double" if p["triple_double"] else "")


def _result(x):
    home_won = x["home_pts"] > x["away_pts"]
    w, l = (x["home"], x["away"]) if home_won else (x["away"], x["home"])
    return w, l, max(x["home_pts"], x["away_pts"]), min(x["home_pts"], x["away_pts"])


def _template(f):
    """API yoksa: olgulardan duz ama dolu bir metin (yalnizca verideki bilgiler)."""
    games = f["games"]
    g = games[0]
    win, lose, hi, lo = _result(g)
    tags = g.get("watch_tags") or []
    how = ("came back to beat" if "comeback" in tags else "outlasted" if "overtime" in tags else
           "held off" if hi - lo <= 4 else "beat")
    lead = f"The {win} {how} the {lose} {hi}-{lo}" + (" in overtime" if "overtime" in tags else "")
    lead += f", the best game of the night at {g['watch_rating']} out of 10 on our watch rating." if g.get("watch_rating") else "."
    star = max(g["top_players"], key=lambda p: p["pts"]) if g["top_players"] else None
    if star:
        lead += f" {star['player']} led the way with {_line(star)}."
        for p in g["top_players"]:
            if p is not star and p["triple_double"]:
                same = p["team"] == star["team"]
                lead += (f" {p['player']} added {_line(p)}." if same
                         else f" For the {nick(p['team'] or '')}, {p['player']} had {_line(p)}.")
    paras = [lead]
    # Gecenin en buyuk bireysel performanslari (ilk mac disinda)
    others = sorted(((p, x) for x in games[1:] for p in x["top_players"]), key=lambda px: -(px[0]["pts"] + 5 * px[0]["triple_double"]))
    seen, notes = set(), []
    for p, x in others:
        if p["player"] in seen or (p["pts"] < 30 and not p["triple_double"]):
            continue
        seen.add(p["player"])
        w, l, h2, l2 = _result(x)
        side = "in a win" if (p["team"] and nick(p["team"]) == w) else "in a loss"
        notes.append(f"{p['player']} put up {_line(p)} {side} ({w} {h2}, {l} {l2}).")
        if len(notes) == 2:
            break
    if notes:
        paras.append(" ".join(notes))
    rest = [x for x in games[1:]]
    if rest:
        paras.append("Around the league: " + "; ".join(f"{w} {h2}, {l} {l2}" for w, l, h2, l2 in map(_result, rest)) + ".")
    extra = []
    if f.get("scorigami"):
        extra.append("Scorigami: " + ", ".join(f["scorigami"]) + (" was" if len(f["scorigami"]) == 1 else " were")
                     + " a final score never seen before in NBA history.")
    for m in f.get("title_odds_moves") or []:
        up = m["title_odds_now"] > m["title_odds_before"]
        extra.append(f"The {m['team']}' title odds {'rose' if up else 'fell'} from {m['title_odds_before']}% to {m['title_odds_now']}%.")
    if not f.get("title_odds_moves") and f.get("title_favorites"):
        fav = f["title_favorites"][0]
        extra.append(f"The {fav['team']} remain the title favorites at {fav['title_odds']}% in our forecast.")
    if extra:
        paras.append(" ".join(extra))
    head = (f"{win} rally past {lose}" if "comeback" in tags else f"{win} survive {lose} in overtime" if "overtime" in tags
            else f"{win} edge {lose}, {hi}-{lo}" if hi - lo <= 5 else f"{win} beat {lose}, {hi}-{lo}")
    # Gecenin en buyuk bireysel performansi 40+ sayiysa baslik onun
    big = max(((p, x) for x in games for p in x["top_players"]), key=lambda px: px[0]["pts"], default=None)
    if big and big[0]["pts"] >= 40:
        p, x = big
        w, l, _, _ = _result(x)
        mine = nick(p["team"] or "")
        head = (f"{p['player']} scores {p['pts']} as the {w} beat the {l}" if mine == w
                else f"{p['player']} scores {p['pts']} in a loss to the {w}")
    return {"headline": head, "dek": f"{_n(len(games), 'game')} on {f['date']}: the best one, the big nights and what changed.",
            "paragraphs": paras, "ai": False}


def _claude(f):
    if not config.ANTHROPIC_API_KEY:
        return None
    client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY, timeout=TIMEOUT, max_retries=1)
    slim = dict(f, games=[{k: v for k, v in g.items() if k != "id"} for g in f["games"]])
    try:
        msg = client.messages.create(
            model=config.AUCTION_AI_MODEL, max_tokens=4000, system=SYSTEM,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[{"role": "user", "content": json.dumps(slim, ensure_ascii=False)}])
        if msg.stop_reason != "end_turn":
            print(f"story stopped: {msg.stop_reason}")
            return None
        out = json.loads(next(b.text for b in msg.content if b.type == "text"))
        out["ai"] = True
        return out
    except (anthropic.APIError, StopIteration, ValueError) as exc:
        print(f"story API failed: {exc}")
        return None


def build(day, force=False):
    """Bir gunun hikayesini uretir ve saklar. Zaten varsa dokunmaz."""
    from services.database import db
    if not db.available:
        return None
    if not force and db.get_setting(_key(day)):
        return json.loads(db.get_setting(_key(day)))
    f = facts(day)
    if not f:
        return None
    story = _claude(f) or _template(f)
    story.update(day=day.isoformat(), date=f["date"],
                 games=[{"id": g["id"], "away": g["away"], "home": g["home"], "away_pts": g["away_pts"], "home_pts": g["home_pts"],
                         "watch": g["watch_rating"]} for g in f["games"]],
                 scorigami=f.get("scorigami") or [], built=datetime.now(EASTERN).isoformat(timespec="minutes"))
    db.set_setting(_key(day), json.dumps(story, ensure_ascii=False))
    return story


def maybe_build():
    """Arka plan: Dogu 06:00'dan sonra dunun hikayesi yoksa uret."""
    if datetime.now(EASTERN).hour < 6:
        return None
    return build(today_et() - timedelta(days=1))


def get(day):
    from services.database import db
    if not db.available:
        return None
    raw = db.get_setting(_key(day))
    return json.loads(raw) if raw else None


def latest(days=10):
    """Son hikayeler (yeniden eskiye)."""
    out = []
    d = today_et()
    for i in range(0, days + 1):
        s = get(d - timedelta(days=i))
        if s:
            out.append(s)
    return out


def recent():
    """Ana sayfa karti: bugunun ya da dunun hikayesi (en fazla iki sorgu)."""
    d = today_et()
    return get(d - timedelta(days=1)) or get(d - timedelta(days=2))
