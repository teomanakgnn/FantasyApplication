"""
Tarih oyunlari: Six Degrees (takim arkadasi zinciri), Can You Be the GOAT?
(tarih bilgi yarismasi) ve Zaman Makinesi icin takim-sezon verisi.
"""
import json
import os
import random
import re
import unicodedata
from collections import deque
from functools import lru_cache

from services import history as hs

HERE = os.path.dirname(os.path.abspath(__file__))

# ==================== SIX DEGREES ====================


@lru_cache(maxsize=1)
def degrees():
    with open(os.path.join(HERE, "degrees.json"), encoding="utf-8") as f:
        return json.load(f)


def _norm(text):
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9 ]+", "", text.lower()).strip()


@lru_cache(maxsize=1)
def _index():
    d = degrees()
    names = {pid: _norm(p["n"]) for pid, p in d["players"].items()}
    return names


def search(q, limit=8):
    q = _norm(q)
    if len(q) < 2:
        return []
    d = degrees()
    hits = []
    for pid, nm in _index().items():
        if nm.startswith(q) or (" " + q) in (" " + nm):
            p = d["players"][pid]
            hits.append((0 if nm.startswith(q) else 1, -p["c"], pid))
    hits.sort()
    return [player(pid) for _, _, pid in hits[:limit]]


def player(pid):
    p = degrees()["players"].get(str(pid))
    if not p:
        return None
    years = sorted(int(s.split("-")[0]) for s in p["s"])
    return {"id": str(pid), "name": p["n"], "from": years[0], "to": years[-1]}


_ALIAS = {"GSW": "GS", "NOP": "NO", "NOH": "NO", "NYK": "NY", "SAS": "SA", "UTA": "UTAH", "WAS": "WSH", "PHO": "PHX",
          "BRK": "BKN", "NJN": "BKN", "SEA": "OKC", "VAN": "MEM", "CHH": "CHA", "CHO": "CHA", "NOK": "NO"}


@lru_cache(maxsize=1)
def _abbr_fran():
    return {f["abbr"]: f["key"] for f in hs.franchises()}


def _team_label(key):
    """'2013-CHA' -> '2012-13 Charlotte Bobcats' (o sezonki ad)."""
    year, team = key.split("-", 1)
    fran = _abbr_fran().get(_ALIAS.get(team, team))
    season = int(year)
    if fran and season <= hs.last_season():
        return f"{hs.label(season)} {hs.name_in(fran, season)}"
    if fran:
        return f"{hs.label(season)} {hs.franchise(fran)['name']}"
    return f"{hs.label(season)} {team}"


def shared(a, b):
    """Iki oyuncunun birlikte oynadigi takim-sezonlar."""
    d = degrees()["players"]
    if a not in d or b not in d:
        return []
    common = sorted(set(d[a]["s"]) & set(d[b]["s"]))
    return [{"key": k, "label": _team_label(k)} for k in common]


def path(a, b, max_depth=8):
    """En kisa takim arkadasi zinciri (BFS). [(oyuncu, birlikte oynadiklari takim-sezon), ...]"""
    d = degrees()
    if a not in d["players"] or b not in d["players"]:
        return None
    if a == b:
        return [{"player": player(a), "via": None}]
    prev = {a: None}
    q = deque([(a, 0)])
    found = False
    while q and not found:
        cur, depth = q.popleft()
        if depth >= max_depth:
            continue
        for key in d["players"][cur]["s"]:
            for nb in d["rosters"].get(key, ()):
                if nb in prev:
                    continue
                prev[nb] = (cur, key)
                if nb == b:
                    found = True
                    break
                q.append((nb, depth + 1))
            if found:
                break
    if b not in prev:
        return None
    chain = []
    cur = b
    while cur is not None:
        link = prev[cur]
        chain.append({"player": player(cur), "via": _team_label(link[1]) if link else None})
        cur = link[0] if link else None
    return chain[::-1]


@lru_cache(maxsize=1)
def _stars():
    """Oyun eslesmeleri icin taninan oyuncular: All-Star secimleri ve kariyer sayisi.
    Az bilinen oyuncular baslangic ya da hedef olmaz (zincirin ortasinda olabilir)."""
    d = degrees()["players"]
    fame = lambda p: p.get("as", 0) * 2500 + p.get("c", 0)
    pool = [pid for pid, p in d.items() if p.get("as", 0) >= 3 or p.get("c", 0) >= 17000]
    pool.sort(key=lambda pid: -fame(d[pid]))
    return pool[:200]


def challenge(rng=None):
    """Rastgele iki taninan oyuncu; en kisa zincir 2-3 adim (araya 1-2 oyuncu)."""
    rng = rng or random.Random()
    stars = _stars()
    for _ in range(80):
        a, b = rng.sample(stars, 2)
        if shared(a, b):
            continue                      # dogrudan takim arkadasi: fazla kolay
        p = path(a, b)
        if p and 3 <= len(p) <= 4:
            return {"a": player(a), "b": player(b), "best": len(p) - 1}
    a, b = rng.sample(stars, 2)
    p = path(a, b)
    return {"a": player(a), "b": player(b), "best": (len(p) - 1) if p else None}


# ==================== ZAMAN MAKINESI ====================

def time_machine_team(key, season):
    r = hs.team_season(key, season)
    if not r:
        return None
    return {"key": key, "season": int(season), "label": r["label"], "name": r["name"], "w": r["w"], "l": r["l"],
            "elo": r["ep"], "pf": r["pf"] or 100, "pa": r["pa"] or 100, "finish": r["finish"], "logo": r["logo"]}


FAMOUS = [("bulls", 1996, "warriors", 2017), ("celtics", 1986, "lakers", 1987), ("lakers", 2001, "bulls", 1992),
          ("warriors", 2016, "76ers", 1967), ("bucks", 1971, "spurs", 2014), ("celtics", 2008, "heat", 2013),
          ("pistons", 1989, "thunder", 2025), ("celtics", 1965, "lakers", 1972), ("rockets", 1995, "spurs", 1999)]


# ==================== GOAT QUIZ ====================

@lru_cache(maxsize=1)
def _grid():
    with open(os.path.join(HERE, "grid.json"), encoding="utf-8") as f:
        return json.load(f)


def _opts(rng, answer, pool, n=4):
    pool = [p for p in dict.fromkeys(pool) if p != answer]
    if len(pool) < n - 1:
        return None
    opts = rng.sample(pool, n - 1) + [answer]
    rng.shuffle(opts)
    return opts


def _q_champion(rng, era):
    d = hs.data()
    seasons = [int(s) for s in d["champions"] if era[0] <= int(s) <= era[1]]
    s = rng.choice(seasons)
    champ = d["champions"][str(s)]
    teams = [hs.name_in(se["win"], s) for se in d["series"][str(s)]] + [hs.name_in(se["lose"], s) for se in d["series"][str(s)]]
    opts = _opts(rng, hs.name_in(champ, s), teams)
    return opts and {"q": f"Who won the {hs.label(s)} NBA title?", "o": opts, "a": hs.name_in(champ, s)}


def _q_finals_loser(rng, era):
    d = hs.data()
    seasons = [int(s) for s in d["champions"] if era[0] <= int(s) <= era[1]]
    s = rng.choice(seasons)
    fin = next(se for se in d["series"][str(s)] if se["stage"] == 0)
    others = [hs.name_in(se["lose"], s) for se in d["series"][str(s)] if se["stage"] in (1, 2)]
    ans = hs.name_in(fin["lose"], s)
    opts = _opts(rng, ans, others)
    return opts and {"q": f"The {hs.name_in(fin['win'], s)} won the {hs.label(s)} title. Who did they beat in the Finals?",
                     "o": opts, "a": ans}


def _q_old_name(rng, era):
    fr = [f for f in hs.franchises() if any(nm != f["name"] for _, _, nm in f["names"])]
    f = rng.choice(fr)
    old = rng.choice([nm for _, _, nm in f["names"] if nm != f["name"] and nm.split()[-1] != f["name"].split()[-1]]
                     or [nm for _, _, nm in f["names"] if nm != f["name"]])
    ans = f["name"]
    opts = _opts(rng, ans, [x["name"] for x in hs.franchises()])
    return opts and {"q": f"Which franchise once played as the {old}?", "o": opts, "a": ans}


def _q_title_count(rng, era):
    f = rng.choice([f for f in hs.franchises() if hs.titles(f["key"])])
    n = len(hs.titles(f["key"]))
    pool = [str(x) for x in range(max(1, n - 4), n + 5) if x != n]
    opts = _opts(rng, str(n), pool)
    return opts and {"q": f"How many NBA titles have the {f['name']} won?", "o": opts, "a": str(n)}


def _q_best_record(rng, era):
    s = rng.randint(max(era[0], 1950), min(era[1], hs.last_season()))
    rows = [(k, f["seasons"][str(s)]) for k, f in hs.data()["franchises"].items() if str(s) in f["seasons"]]
    rows.sort(key=lambda kr: -(kr[1]["w"] / max(kr[1]["w"] + kr[1]["l"], 1)))
    if len(rows) < 6 or rows[0][1]["w"] == rows[1][1]["w"]:
        return None
    ans = hs.name_in(rows[0][0], s)
    picks = rng.sample(rows[2:10], 3)
    opts = [ans] + [hs.name_in(k, s) for k, _ in picks]
    rng.shuffle(opts)
    return {"q": f"Which of these teams had the best regular-season record in {hs.label(s)}?", "o": opts, "a": ans,
            "x": f"{rows[0][1]['w']}-{rows[0][1]['l']}"}


def _q_scorigami(rng, era):
    sg = hs.data()["scorigami"]
    common = [k for k, v in sg.items() if v[0] >= 5]
    for _ in range(50):
        w = rng.randint(95, 135)
        l = rng.randint(w - 25, w - 1)
        k = f"{w}-{l}"
        if k not in sg:
            opts = rng.sample(common, 3) + [k]
            rng.shuffle(opts)
            return {"q": "Three of these final scores have happened in the NBA. Which one never has?", "o": opts, "a": k}
    return None


def _q_ppg(rng, era):
    pl = [p for p in _grid()["players"].values() if p.get("c") and p["c"].get("gp", 0) >= 400 and p.get("as", 0) >= 1]
    picks = rng.sample(pl, 4)
    picks.sort(key=lambda p: -p["c"]["pts"])
    if picks[0]["c"]["pts"] - picks[1]["c"]["pts"] < 1.0:
        return None
    ans = picks[0]["n"]
    opts = [p["n"] for p in picks]
    rng.shuffle(opts)
    return {"q": "Who scored the most points per game over his career?", "o": opts, "a": ans,
            "x": f"{picks[0]['c']['pts']} per game"}


def _q_never_played(rng, era):
    g = _grid()
    teams = g["teams"]
    tid = rng.choice(list(teams))
    tname = teams[tid]["name"]
    # Kariyeri 1980 oncesi baslayanlarin takim listesi eksik olabilir: disarida
    modern = [p for p in g["players"].values() if p.get("y0", 0) >= 1980]
    on = [p for p in modern if tid in p["t"] and p.get("as", 0) >= 2]
    off = [p for p in modern if tid not in p["t"] and p.get("as", 0) >= 4]
    if len(on) < 3 or not off:
        return None
    ans = rng.choice(off)["n"]
    opts = [p["n"] for p in rng.sample(on, 3)] + [ans]
    rng.shuffle(opts)
    return {"q": f"Which of these All-Stars never played for the {tname}?", "o": opts, "a": ans}


def _q_rings(rng, era):
    # Yuzukler 1980'den beri sayiliyor: yalnizca kariyeri sonra baslayanlar
    pl = [p for p in _grid()["players"].values() if p.get("as", 0) >= 3 and p.get("y0", 0) >= 1980]
    p = rng.choice([x for x in pl if x.get("ring", 0) >= 1] or pl)
    n = p.get("ring", 0)
    pool = [str(x) for x in range(0, n + 5) if x != n]
    opts = _opts(rng, str(n), pool)
    return opts and {"q": f"How many championship rings did {p['n']} win?", "o": opts, "a": str(n)}


def _q_greatest(rng, era):
    best = hs.greatest(40)
    pick = rng.sample(best, 4)
    pick.sort(key=lambda r: -r["ep"])
    ans = f"{pick[0]['label']} {pick[0]['name']}"
    opts = [f"{r['label']} {r['name']}" for r in pick]
    rng.shuffle(opts)
    return {"q": "Which of these teams reached the highest Elo rating?", "o": opts, "a": ans, "x": f"Peak Elo {pick[0]['ep']}"}


# (soru ureticisi, donem) - kolaydan zora
LEVELS = [
    [(_q_champion, (2005, 2026)), (_q_title_count, None), (_q_old_name, None), (_q_never_played, None)],
    [(_q_champion, (1985, 2026)), (_q_finals_loser, (2000, 2026)), (_q_best_record, (2000, 2026)), (_q_ppg, None),
     (_q_rings, None), (_q_never_played, None)],
    [(_q_champion, (1947, 1984)), (_q_finals_loser, (1960, 1999)), (_q_best_record, (1960, 1999)), (_q_scorigami, None),
     (_q_greatest, None), (_q_old_name, None), (_q_rings, None)],
]


def quiz(seed=None, n=15):
    """15 soru: 5 kolay, 5 orta, 5 zor. Ayni seed ayni soruyu verir (paylasilan oyunlar)."""
    rng = random.Random(seed)
    out, seen = [], set()
    per = [5, 5, n - 10]
    for level, count in zip(LEVELS, per):
        tries = 0
        got = 0
        used = {}
        while got < count and tries < 200:
            tries += 1
            fn, era = rng.choice(level)
            if used.get(fn, 0) >= 2:
                continue
            try:
                q = fn(rng, era or (1947, hs.last_season()))
            except (ValueError, IndexError, StopIteration, KeyError):
                q = None
            if not q or q["q"] in seen or len(set(q["o"])) != 4:
                continue
            seen.add(q["q"])
            out.append(q)
            used[fn] = used.get(fn, 0) + 1
            got += 1
    # Yedek sorular (Pas jokeri icin)
    spare = []
    tries = 0
    while len(spare) < 3 and tries < 100:
        tries += 1
        fn, era = rng.choice(LEVELS[1])
        try:
            q = fn(rng, era or (1947, hs.last_season()))
        except (ValueError, IndexError, StopIteration, KeyError):
            q = None
        if q and q["q"] not in seen and len(set(q["o"])) == 4:
            seen.add(q["q"])
            spare.append(q)
    return {"questions": out, "spare": spare}
