"""
Six Degrees veri seti (services/degrees.json): 1980-81'den bu sezona her
oyuncunun oynadigi takim-sezonlari. Ayni takimda ayni sezon oynayanlar
takim arkadasi sayilir.

Oyuncu havuzu: ESPN sezon istatistiklerinde 1985-86'dan bu yana gorunen
herkes + 3x3 Grid ve 82-0 havuzlari. Her oyuncunun ESPN kariyer sayfasindan
sezon sezon takimlari alinir: sezon icinde takas edilenlerin iki takimi da
dahil, kariyeri 1985-86'dan once baslayanlarin 1980'lerin basi da.

1980-2022 tum oyuncular ve takim-sezonlari ayrica FiveThirtyEight RAPTOR arsivinden (CC BY 4.0)
eklenir: ESPN'in hic listelemedigi efsaneler (Bird, Kareem, Dr. J) de boylece girer.
Unluluk (oyun eslesmeleri icin): All-Star sayisi (grid.json, auction.json) ve kariyer sayisi.
"""
import concurrent.futures as cf
import json
import os
import sys
import time

import requests

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
os.environ.setdefault("SKIP_WARMUP", "1")
from services.espn_api import get_nba_season_stats_official  # noqa: E402

OUT = os.path.join(ROOT, "services", "degrees.json")
FIRST = 1980
CAREER = "https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{pid}/stats"


def get(url, tries=4):
    for k in range(tries):
        try:
            r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=25)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return r.json()
        except Exception:
            time.sleep(1.5 * (k + 1))
    return None


def team_abbrs():
    """ESPN takim kimligi -> kisaltma (3x3 Grid veri setinden; relocate olan takimlar ayni kimlikte)."""
    grid = json.load(open(os.path.join(ROOT, "services", "grid.json"), encoding="utf-8"))
    return {tid: t["abbr"] for tid, t in grid["teams"].items()}


def season_rows(year):
    try:
        df = get_nba_season_stats_official(year)
    except Exception:
        return []
    return [(str(r["PLAYER_ID"]), r["PLAYER"]) for _, r in df.iterrows() if r.get("PLAYER_ID")]


def career(pid):
    d = get(CAREER.format(pid=pid))
    if not d:
        return pid, None
    cats = {c.get("name"): c for c in d.get("categories") or []}
    avg = cats.get("averages")
    if not avg:
        return pid, None
    labels = avg.get("labels") or []
    gi = labels.index("GP") if "GP" in labels else None
    pi = labels.index("PTS") if "PTS" in labels else None
    seasons, pts = [], 0.0
    for st in avg.get("statistics") or []:
        yr = (st.get("season") or {}).get("year")
        tid = str(st.get("teamId") or "")
        s = st.get("stats") or []
        if not yr or not tid:
            continue
        try:
            gp = float(s[gi]) if gi is not None else 0
            pts += gp * (float(s[pi]) if pi is not None else 0)
        except (ValueError, IndexError):
            gp = 0
        seasons.append((int(yr), tid))
    return pid, {"seasons": seasons, "pts": pts}


# FiveThirtyEight RAPTOR (CC BY 4.0): 1977-2022 her oyuncunun her takim-sezonu (takas edilenler dahil)
RAPTOR_URL = "https://raw.githubusercontent.com/fivethirtyeight/data/master/nba-raptor/historical_RAPTOR_by_team.csv"
RAPTOR_TEAM = {"BRK": "BKN", "NJN": "BKN", "NYN": "BKN", "CHH": "CHA", "CHA": "CHA", "GSW": "GS", "KCK": "SAC",
               "BUF": "LAC", "SDC": "LAC", "NOJ": "UTAH", "UTA": "UTAH", "NOH": "NO", "NOK": "NO", "NOP": "NO", "NYK": "NY",
               "PHO": "PHX", "SAS": "SA", "SEA": "OKC", "VAN": "MEM", "WAS": "WSH", "WSB": "WSH"}


def _norm(name):
    import unicodedata
    import re
    t = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", t)


def add_raptor(out, path=None):
    """RAPTOR'daki takim-sezonlari ekler: ESPN oyuncusuyla ad + sezon ortusmesi eslesirse birlestirir,
    yoksa yeni oyuncu (kimlik "r:<bbref>")."""
    import csv
    import io
    text = open(path, encoding="utf-8").read() if path else requests.get(RAPTOR_URL, timeout=120).text
    grid = json.load(open(os.path.join(ROOT, "services", "grid.json"), encoding="utf-8"))
    auction = json.load(open(os.path.join(ROOT, "services", "auction.json"), encoding="utf-8"))
    fame = {_norm(p["n"]): p.get("as", 0) for p in grid["players"].values()}
    for p in auction["players"]:
        fame[_norm(p["name"])] = max(fame.get(_norm(p["name"]), 0), p.get("as", 0) or 0)
    rp = {}
    for r in csv.DictReader(io.StringIO(text)):
        if r["season_type"] != "RS" or int(r["season"]) < FIRST:
            continue
        team = RAPTOR_TEAM.get(r["team"], r["team"])
        x = rp.setdefault(r["player_id"], {"n": r["player_name"], "s": set(), "mp": 0.0})
        x["s"].add(f"{int(r['season'])}-{team}")
        x["mp"] += float(r["mp"] or 0)
    by_name = {}
    for pid, p in out["players"].items():
        by_name.setdefault(_norm(p["n"]), []).append(pid)
    roster_of = {}
    for pid, p in out["players"].items():
        for k in p["s"]:
            roster_of.setdefault(k, []).append(pid)
    merged = new = 0
    for bid, x in rp.items():
        cands = by_name.get(_norm(x["n"]), [])
        best, overlap = None, 0
        for c in cands:
            o = len(x["s"] & set(out["players"][c]["s"]))
            if o > overlap:
                best, overlap = c, o
        if best is None and len(cands) == 1 and not (x["s"] & set(out["players"][cands[0]]["s"])):
            # ESPN bu oyuncuyu yalnizca 1980'lerin sonrasi icin biliyor olabilir: yillar bitisikse ayni kisi
            ys = sorted(int(k.split("-")[0]) for k in out["players"][cands[0]]["s"])
            yr = sorted(int(k.split("-")[0]) for k in x["s"])
            if ys and yr and abs(ys[0] - yr[-1]) <= 1:
                best = cands[0]
        if best is None:
            # Ad farkli yazilmis olabilir (Jr., II): ayni takim-sezonlarini paylasan, adi ayni baslayan ESPN oyuncusu
            nx = _norm(x["n"])
            for k in x["s"]:
                for c in roster_of.get(k, []):
                    if not c.startswith("r:") and (_norm(out["players"][c]["n"]).startswith(nx) or nx.startswith(_norm(out["players"][c]["n"]))):
                        o = len(x["s"] & set(out["players"][c]["s"]))
                        if o > overlap:
                            best, overlap = c, o
        if best:
            p = out["players"][best]
            p["s"] = sorted(set(p["s"]) | x["s"])
            merged += 1
        else:
            out["players"]["r:" + bid] = {"n": x["n"], "s": sorted(x["s"]), "c": round(x["mp"] * 0.45),
                                          "as": fame.get(_norm(x["n"]), 0)}
            new += 1
    # Grid verisi adlari "Jr./II" eklerini atarak eslestirdigi icin ogullara babanin All-Star sayisi yazilmis: sifirla
    import re
    base = {_norm(p["n"]) for p in out["players"].values()}
    for p in out["players"].values():
        root = re.sub(r"\s+(jr\.?|sr\.?|ii|iii|iv)$", "", p["n"].strip(), flags=re.I)
        if root != p["n"].strip() and _norm(root) in base:
            p["as"] = 0
    rosters = {}
    for pid, p in out["players"].items():
        for k in p["s"]:
            rosters.setdefault(k, []).append(pid)
    out["rosters"] = rosters
    print("raptor players", len(rp), "merged", merged, "new", new)


def main(last):
    abbr = team_abbrs()
    assert abbr, "takim listesi alinamadi"
    names = {}
    with cf.ThreadPoolExecutor(6) as ex:
        for rows in ex.map(season_rows, range(1986, last + 1)):
            for pid, nm in rows:
                names[pid] = nm
    grid = json.load(open(os.path.join(ROOT, "services", "grid.json"), encoding="utf-8"))
    for pid, p in grid["players"].items():
        names.setdefault(pid, p["n"])
    e82 = json.load(open(os.path.join(ROOT, "services", "eighty_two.json"), encoding="utf-8"))
    for t in e82["teams"]:
        for p in t["players"]:
            names.setdefault(p["id"], p["name"])
    print("players to fetch", len(names), flush=True)
    players, rosters = {}, {}
    done = 0
    with cf.ThreadPoolExecutor(10) as ex:
        for pid, c in ex.map(career, list(names)):
            done += 1
            if done % 500 == 0:
                print(" ", done, flush=True)
            if not c:
                continue
            keys = sorted({f"{y}-{abbr[t]}" for y, t in c["seasons"] if y >= FIRST and t in abbr})
            if not keys:
                continue
            g = grid["players"].get(pid) or {}
            players[pid] = {"n": names[pid], "s": keys, "c": round(c["pts"]), "as": g.get("as", 0)}
            for k in keys:
                rosters.setdefault(k, []).append(pid)
    out = {"players": players, "rosters": rosters, "first": FIRST, "last": last}
    add_raptor(out)
    json.dump(out, open(OUT, "w", encoding="utf-8"), separators=(",", ":"))
    print("players", len(players), "team-seasons", len(rosters), "size", os.path.getsize(OUT))


if __name__ == "__main__":
    if "--raptor-only" in sys.argv:          # var olan dosyaya yalnizca RAPTOR takim-sezonlarini ekle
        data = json.load(open(OUT, encoding="utf-8"))
        arg = [a for a in sys.argv[1:] if a.endswith(".csv")]
        add_raptor(data, arg[0] if arg else None)
        json.dump(data, open(OUT, "w", encoding="utf-8"), separators=(",", ":"))
        print("players", len(data["players"]), "size", os.path.getsize(OUT))
    else:
        main(int(sys.argv[1]) if len(sys.argv) > 1 else 2027)
