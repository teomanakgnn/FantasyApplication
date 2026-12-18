"""
NBA tarihi (1946-47'den bugune): hanedanlar, sampiyonluk ve playoff
kuraklıklari, Elo gecmisi, franchise sayfalari, playoff agaclari, Scorigami,
Zaman Makinesi ve "Taraftar Hayatin".

Veri services/history.json (scripts/build_history.py ile uretilir; 2014-15'e
kadar FiveThirtyEight arsivi CC BY 4.0, sonrasi ESPN). Bu sezonun maclari
canli olarak services/forecast.season_games'ten eklenir.
"""
import json
import os
from functools import lru_cache

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE_NOTE = "Results 1946-47 to 2014-15 from FiveThirtyEight's NBA Elo archive (CC BY 4.0); later seasons from ESPN."
LOGO = "https://a.espncdn.com/i/teamlogos/nba/500/{abbr}.png"


@lru_cache(maxsize=1)
def data():
    with open(os.path.join(HERE, "history.json"), encoding="utf-8") as f:
        return json.load(f)


def label(season):
    """2008 -> '2007-08'."""
    season = int(season)
    return f"{season - 1}-{str(season)[2:]}"


def last_season():
    return data()["last_season"]


def franchises(active_only=True):
    out = []
    for key, f in data()["franchises"].items():
        if active_only and not f["active"]:
            continue
        out.append(dict(f, key=key, logo=LOGO.format(abbr=f["abbr"]) if f["abbr"] else None,
                        nick=f["name"].split()[-1] if f["name"] else key))
    out.sort(key=lambda f: f["name"])
    return out


def franchise(key):
    f = data()["franchises"].get(key)
    if not f:
        return None
    return dict(f, key=key, logo=LOGO.format(abbr=f["abbr"]) if f["abbr"] else None)


def name_in(key, season):
    """Franchise'in o sezonki adi."""
    f = data()["franchises"].get(key) or {}
    for a, b, nm in f.get("names") or []:
        if a <= int(season) <= b:
            return nm
    return f.get("name") or key


def short(key):
    f = data()["franchises"].get(key) or {}
    return (f.get("name") or key).split()[-1] if f.get("active") else (f.get("names") or [[0, 0, key]])[-1][2]


def titles(key):
    return [int(s) for s, c in data()["champions"].items() if c == key]


STAGE = {0: "Won the title", 1: "Lost in the Finals", 2: "Lost in the conference finals", 3: "Lost in the second round",
         4: "Lost in the first round"}


def finish(row):
    """Sezon sonucu metni: sampiyon / finalde kaybetti / ... / playoff yok."""
    if row.get("ch"):
        return "Won the title"
    st = row.get("st", -1)
    if st < 0:
        return "Missed the playoffs"
    if st == 0:
        return "Lost in the Finals"
    return {1: "Lost in the semifinals" if row.get("_old") else "Lost in the conference finals",
            2: "Lost in the second round", 3: "Lost in the first round"}.get(st, "Lost in the first round")


# ==================== HANEDANLAR VE KURAKLIK ====================

def dynasties():
    """Ayni franchise'in en fazla 3 sezon arayla gelen sampiyonluklari bir donem sayilir (2+ sampiyonluk)."""
    d = data()
    out = []
    for key, f in d["franchises"].items():
        ts = sorted(titles(key))
        groups, cur = [], []
        for t in ts:
            if cur and t - cur[-1] > 3:
                groups.append(cur)
                cur = []
            cur.append(t)
        if cur:
            groups.append(cur)
        for g in groups:
            if len(g) < 2:
                continue
            a, b = g[0], g[-1]
            rows = {int(s): r for s, r in f["seasons"].items()}
            span = [rows[s] for s in range(a, b + 1) if s in rows]
            finals = sum(1 for r in span if r.get("st") == 0)
            w = sum(r["w"] for r in span)
            l = sum(r["l"] for r in span)
            curve = [{"s": s, "e": rows[s]["e"], "ch": rows[s].get("ch", 0)} for s in range(a - 4, b + 5) if s in rows]
            out.append({"key": key, "name": name_in(key, b), "abbr": f["abbr"], "titles": g, "n": len(g), "start": a, "end": b,
                        "finals": finals, "w": w, "l": l, "peak": max(rows[s]["ep"] for s in range(a, b + 1) if s in rows),
                        "curve": curve, "logo": LOGO.format(abbr=f["abbr"]) if f["abbr"] else None})
    out.sort(key=lambda x: (-x["n"], -x["peak"]))
    return out


def droughts():
    """Bugunku 30 franchise: son sampiyonluk, son final, son playoff ve suren kuraklik."""
    last = last_season()
    out = []
    for f in franchises():
        rows = {int(s): r for s, r in f["seasons"].items()}
        first = min(rows)
        ts = titles(f["key"])
        last_title = max(ts) if ts else None
        finals = [s for s, r in rows.items() if r.get("st") == 0]
        po = [s for s, r in rows.items() if r.get("st", -1) >= 0]
        out.append({"key": f["key"], "name": f["name"], "nick": f["nick"], "abbr": f["abbr"], "logo": f["logo"],
                    "first": first, "titles": len(ts), "last_title": last_title,
                    "title_wait": last - (last_title if last_title else first - 1),
                    "last_finals": max(finals) if finals else None, "last_po": max(po) if po else None,
                    "po_wait": last - (max(po) if po else first - 1)})
    return out


def longest_waits(n=15):
    """Iki sampiyonluk (ya da kurulus ile ilk sampiyonluk) arasindaki en uzun bekleyisler; suren beklemeler dahil."""
    last = last_season()
    out = []
    for f in franchises():
        rows = sorted(int(s) for s in f["seasons"])
        ts = sorted(titles(f["key"]))
        prev = rows[0] - 1
        for t in ts:
            out.append({"key": f["key"], "name": f["name"], "logo": f["logo"], "from": prev, "to": t, "years": t - prev,
                        "ongoing": False, "first": prev == rows[0] - 1})
            prev = t
        out.append({"key": f["key"], "name": f["name"], "logo": f["logo"], "from": prev, "to": None, "years": last - prev,
                    "ongoing": True, "first": not ts})
    out.sort(key=lambda x: -x["years"])
    return out[:n]


# ==================== ELO ====================

def team_seasons():
    for key, f in data()["franchises"].items():
        for s, r in f["seasons"].items():
            yield key, int(s), r


def greatest(n=25):
    rows = sorted(team_seasons(), key=lambda x: -x[2]["ep"])[:n]
    return [_ts(k, s, r) for k, s, r in rows]


def worst(n=15):
    rows = sorted((x for x in team_seasons() if x[2]["w"] + x[2]["l"] >= 40), key=lambda x: x[2]["e"])[:n]
    return [_ts(k, s, r) for k, s, r in rows]


def _ts(key, season, r):
    f = data()["franchises"][key]
    return {"key": key, "season": season, "label": label(season), "name": name_in(key, season), "w": r["w"], "l": r["l"],
            "ep": r["ep"], "e": r["e"], "mov": r.get("mov"), "finish": finish(r), "ch": r.get("ch", 0),
            "active": f["active"], "logo": LOGO.format(abbr=f["abbr"]) if f["abbr"] else None}


def upsets(playoffs=False, n=20):
    rows = data()["po_upsets" if playoffs else "upsets"][:n]
    return [dict(u, win_name=name_in(u["win"], u["season"]), lose_name=name_in(u["lose"], u["season"])) for u in rows]


def elo_series(key):
    f = data()["franchises"].get(key)
    if not f:
        return []
    return [{"s": int(s), "e": r["e"], "ep": r["ep"], "el": r["el"], "ch": r.get("ch", 0), "w": r["w"], "l": r["l"],
             "st": r.get("st", -1)} for s, r in sorted(f["seasons"].items(), key=lambda x: int(x[0]))]


# ==================== PLAYOFF AGACLARI ====================

def playoff_rounds(season):
    """Bir sezonun serileri, turlara gore (ilk tur once). Tur adi final uzakligina gore."""
    lst = data()["series"].get(str(season))
    if not lst:
        return None
    by = {}
    for s in lst:
        by.setdefault(s["stage"], []).append(dict(s, win_name=name_in(s["win"], season), lose_name=name_in(s["lose"], season),
                                                  win_abbr=(data()["franchises"][s["win"]].get("abbr")),
                                                  lose_abbr=(data()["franchises"][s["lose"]].get("abbr"))))
    names = {0: "NBA Finals", 1: "Conference Finals" if season >= 1971 else "Division Finals",
             2: "Conference Semifinals" if season >= 1971 else "Division Semifinals", 3: "First Round"}
    if season <= 1949:
        names = {0: "BAA Finals" if season < 1950 else "NBA Finals", 1: "Semifinals", 2: "Quarterfinals"}
    # Agac sirasi: finalden geriye, her serinin iki besleyicisi yan yana (sutunlar hizalanir)
    order = {st: [] for st in by}

    def walk(series, stage):
        order[stage].append(series)
        feeders = [x for x in by.get(stage + 1, []) if x["win"] in (series["win"], series["lose"])]
        for f in sorted(feeders, key=lambda x: (x["win"] != series["win"], x["start"])):
            walk(f, stage + 1)
    for final in by.get(0, []):
        walk(final, 0)
    out = []
    for stage in sorted(by, reverse=True):
        placed = order.get(stage) or []
        rest = [x for x in sorted(by[stage], key=lambda s: s["start"]) if x not in placed]
        out.append({"stage": stage, "name": names.get(stage, f"Round {max(by) - stage + 1}"), "series": placed + rest})
    return out


def seasons_with_playoffs():
    return sorted((int(s) for s in data()["series"]), reverse=True)


# ==================== SCORIGAMI ====================

def scorigami(current_games=None):
    """Butun final skorlari: (kazanan, kaybeden) -> sayi. Bu sezonun maclari eklenir;
    tarihte ilk kez gorulen skorlar 'yeni' olarak isaretlenir."""
    base = data()["scorigami"]
    counts = {k: v[0] for k, v in base.items()}
    new = []
    for g in current_games or []:
        if g.get("state") != "post" or g.get("hs") is None or g.get("as") is None or g["hs"] == g["as"]:
            continue
        w, l = max(g["hs"], g["as"]), min(g["hs"], g["as"])
        key = f"{w}-{l}"
        if key not in base:
            new.append({"key": key, "date": g["date"][:10], "home": g["home"], "away": g["away"], "hs": g["hs"], "as": g["as"]})
        counts[key] = counts.get(key, 0) + 1
    return counts, base, new


# ==================== ZAMAN MAKINESI ====================

def team_season(key, season):
    f = data()["franchises"].get(key)
    if not f:
        return None
    r = f["seasons"].get(str(season))
    if not r:
        return None
    return dict(_ts(key, int(season), r), pf=r.get("pf"), pa=r.get("pa"), abbr=f["abbr"])


def season_options():
    """Zaman makinesi seciminde: franchise -> sezonlar (yeniden eskiye), kapanmis takimlar dahil."""
    out = []
    for key, f in data()["franchises"].items():
        seasons = sorted((int(s) for s in f["seasons"]), reverse=True)
        out.append({"key": key, "name": f["name"], "active": f["active"], "seasons": seasons,
                    "names": f["names"]})
    out.sort(key=lambda x: (not x["active"], x["name"]))
    return out


# ==================== TARAFTAR HAYATIN ====================

def fan_life(key, born):
    """Dogum yilindan bu yana bir takim: sampiyonluklar, finaller, playoff, en iyi/kotu sezon, en uzun kuraklik."""
    f = franchise(key)
    if not f:
        return None
    last = last_season()
    first_season = int(born) + 1           # dogdugun yil biten sezon degil, sonraki sezon
    rows = [(int(s), r) for s, r in sorted(f["seasons"].items(), key=lambda x: int(x[0])) if int(s) >= first_season]
    if not rows:
        return None
    w = sum(r["w"] for _, r in rows)
    l = sum(r["l"] for _, r in rows)
    champs = [s for s, r in rows if r.get("ch")]
    finals_lost = [s for s, r in rows if r.get("st") == 0 and not r.get("ch")]
    po = [s for s, r in rows if r.get("st", -1) >= 0]
    best = max(rows, key=lambda x: (x[1]["w"] / max(x[1]["w"] + x[1]["l"], 1), x[1]["ep"]))
    worst_ = min(rows, key=lambda x: (x[1]["w"] / max(x[1]["w"] + x[1]["l"], 1), x[1]["e"]))
    longest, cur, start = 0, 0, None
    drought = None
    for s, r in rows:
        if r.get("st", -1) < 0:
            cur += 1
            if cur == 1:
                start = s
            if cur > longest:
                longest, drought = cur, (start, s)
        else:
            cur = 0
    # Yaralar: playoffta favoriyken elenmeler (daha iyi sezon rekoru, kaybedilen seri)
    scars = []
    for s, _ in rows:
        for se in data()["series"].get(str(s)) or []:
            if se["lose"] != key:
                continue
            opp = data()["franchises"][se["win"]]["seasons"].get(str(s)) or {}
            me = f["seasons"][str(s)]
            if me["w"] - opp.get("w", 0) >= 5:
                scars.append({"season": s, "label": label(s), "opp": name_in(se["win"], s), "ww": se["ww"], "lw": se["lw"],
                              "my_w": me["w"], "opp_w": opp.get("w"), "stage": se["stage"]})
    scars.sort(key=lambda x: -(x["my_w"] - (x["opp_w"] or 0)))
    seasons_n = len(rows)
    return {
        "team": f, "born": int(born), "from": rows[0][0], "to": last, "seasons": seasons_n, "w": w, "l": l,
        "pct": w / max(w + l, 1), "champs": champs, "finals_lost": finals_lost, "po": len(po),
        "best": {"season": best[0], "label": label(best[0]), "w": best[1]["w"], "l": best[1]["l"], "finish": finish(best[1])},
        "worst": {"season": worst_[0], "label": label(worst_[0]), "w": worst_[1]["w"], "l": worst_[1]["l"]},
        "drought": {"n": longest, "from": drought[0], "to": drought[1]} if drought else None,
        "scars": scars[:3],
        "curve": [{"s": s, "e": r["e"], "ch": r.get("ch", 0), "po": r.get("st", -1) >= 0} for s, r in rows],
        "joy": round(100 * (len(champs) * 10 + len(finals_lost) * 4 + len(po)) / max(seasons_n * 10, 1)),
    }
