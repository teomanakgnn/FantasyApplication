"""
3x3 Grid oyununun veri seti (services/grid.json).

Oyuncu havuzu: 1985-86'dan bu yana en az bir sezon oynamis herkes (degrees.json). Ilk surumde yalnizca
82-0 veri setindeki ~1.900 oyuncu vardi: Larry Bird, Kareem gibi dogru cevaplar "boyle oyuncu yok" diyordu.
82-0 setinde olmayanlar "x": 1 ile isaretlenir: cevap olarak gecerli, ama grid kurulurken sayilmaz
(services/grid.py; kareler yalnizca az bilinen isimlerle dolmasin, eski tohumlar ayni grid'i versin).
Her oyuncu icin:
  - ESPN kariyer istatistikleri: sezon sezon takimlar (franchise kimligiyle: Sonics = Thunder),
    sezon ortalamalari, kariyer ortalamalari
  - ESPN sezonluk oduller: MVP, DPOY, ROY, 6MOY, MIP, Finals MVP, All-NBA, All-Defensive;
    sampiyon = o yilin Finals MVP'sinin takimi, o sezon o takimda oynayan herkes
  - All-Star secim sayisi: Wikipedia "List of NBA All-Stars" (MediaWiki API)
  - ESPN'in kariyer istatistigi vermedigi eskiler (Bird, Kareem, McHale...; degrees.json'da cogu "r:" kimlikli):
    Wikipedia oyuncu sayfasindaki kariyer tablosu. Sayfa, takim-sezonlari degrees.json ile tutarsa kabul edilir.

Calistirma: python scripts/build_grid.py  (birkac dakika; ESPN'e nazik, 6 paralel istek)
            python scripts/build_grid.py --merge  (dosyadaki oyunculara dokunmaz, yalnizca eksikleri ekler)
"""
import concurrent.futures as cf
import html as htmllib
import json
import os
import re
import sys
import time
import unicodedata

import requests

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
OUT = os.path.join(ROOT, "services", "grid.json")
UA = {"User-Agent": "HoopLifeNBA-grid-builder/1.0 (+https://app.hooplifenba.com)"}
CORE = "https://sports.core.api.espn.com/v2/sports/basketball/leagues/nba"
AWARDS = {33: "mvp", 39: "dpoy", 35: "roy", 40: "smoy", 36: "mip", 43: "fmvp",
          44: "allnba", 45: "allnba", 46: "allnba", 49: "alldef", 50: "alldef"}
FIRST_SEASON, LAST_SEASON = 1970, 2026      # 1970: Kareem, Erving gibi 1985-86'da hala oynayanlarin ilk odulleri
POOL_FROM = 1986


def norm(name):
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(jr|sr|ii|iii|iv)\b\.?", "", s)
    return re.sub(r"[^a-z]", "", s)


def get(url, params=None, tries=3):
    for k in range(tries):
        try:
            # Wikipedia tanitici bir User-Agent ister; ESPN'e projenin her yerindeki gibi varsayilan istek
            r = requests.get(url, params=params, headers=UA if "wikipedia.org" in url else None, timeout=25)
            if r.status_code == 404:
                return None
            if "wikipedia.org" in url:
                time.sleep(1.0)                       # Wikipedia hizli sorguya 429 veriyor: tek tek, araliksiz degil
                if r.status_code == 429:
                    time.sleep(min(120, int(num(r.headers.get("Retry-After")) or 30)))
            r.raise_for_status()
            return r.json()
        except Exception as exc:
            if k == tries - 1:
                print("  failed", url, exc)
                return None
            time.sleep(1.5 * (k + 1))


def num(v):
    try:
        f = float(str(v).replace(",", ""))
        return 0.0 if f != f else f
    except (TypeError, ValueError):
        return 0.0


# ---------------- oyuncu havuzu ----------------
def universe():
    data = json.load(open(os.path.join(ROOT, "services", "eighty_two.json"), encoding="utf-8"))
    out = {}
    for t in data["teams"]:
        for p in t["players"]:
            out.setdefault(p["id"], p["name"])
    known = set(out)
    deg = json.load(open(os.path.join(ROOT, "services", "degrees.json"), encoding="utf-8"))["players"]
    for pid, p in deg.items():
        if any(int(s[:4]) >= POOL_FROM for s in p["s"]):
            out.setdefault(pid, p["n"])
    return out, known


# ---------------- takimlar ----------------
def teams():
    d = get("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams")
    out = {}
    for x in d["sports"][0]["leagues"][0]["teams"]:
        t = x["team"]
        out[str(t["id"])] = {"abbr": t["abbreviation"], "name": t["displayName"], "short": t.get("shortDisplayName") or t["name"]}
    return out


# ---------------- oyuncu kariyeri ----------------
def career(pid):
    d = get(f"https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{pid}/stats")
    if not d:
        return pid, None
    cats = {c.get("name"): c for c in d.get("categories") or []}
    avg = cats.get("averages")
    if not avg:
        return pid, None
    labels = avg["labels"]
    ix = {k: labels.index(k) for k in ("GP", "MIN", "PTS", "REB", "AST", "STL", "BLK") if k in labels}
    seasons = []
    for st in avg.get("statistics") or []:
        yr = (st.get("season") or {}).get("year")
        tid = str(st.get("teamId") or "")
        s = st.get("stats") or []
        if not yr or not tid:
            continue
        seasons.append({"y": int(yr), "t": tid, **{k.lower(): num(s[i]) for k, i in ix.items() if i < len(s)}})
    tot = avg.get("totals") or []
    car = {k.lower(): num(tot[i]) for k, i in ix.items() if i < len(tot)}
    return pid, {"seasons": seasons, "career": car}


# ---------------- oduller ----------------
def season_awards(year):
    d = get(f"{CORE}/seasons/{year}/awards", {"limit": 100})
    out = []
    for it in (d or {}).get("items") or []:
        m = re.search(r"/awards/(\d+)", it["$ref"])
        aid = int(m.group(1)) if m else None
        if aid not in AWARDS:
            continue
        a = get(it["$ref"])
        for w in (a or {}).get("winners") or []:
            ath = re.search(r"/athletes/(\d+)", (w.get("athlete") or {}).get("$ref", ""))
            team = re.search(r"/teams/(\d+)", (w.get("team") or {}).get("$ref", ""))
            out.append({"award": AWARDS[aid], "pid": ath.group(1) if ath else None, "team": team.group(1) if team else None})
    return year, out


# ---------------- All-Star (Wikipedia) ----------------
def all_stars():
    j = get("https://en.wikipedia.org/w/api.php", {"action": "parse", "page": "List of NBA All-Stars", "prop": "text",
                                                    "format": "json", "formatversion": 2})
    html = j["parse"]["text"]
    out = {}
    clean = lambda c: htmllib.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c))).strip()
    for tb in re.findall(r'<table class="wikitable.*?</table>', html, re.S):
        rows = re.findall(r"<tr.*?</tr>", tb, re.S)
        head = [clean(c) for c in re.findall(r"<t[hd].*?</t[hd]>", rows[0], re.S)] if rows else []
        if "Player" not in head:
            continue
        pi, ni = head.index("Player"), head.index("#")
        yi = next(i for i, x in enumerate(head) if x.startswith("Selections"))
        for r in rows[1:]:
            cells = [clean(c) for c in re.findall(r"<t[hd].*?</t[hd]>", r, re.S)]
            if len(cells) <= max(pi, ni, yi):
                continue
            name = re.sub(r"\[.*?\]|[\^*†‡§]", "", cells[pi]).strip()
            n = int(num(cells[ni]))
            if name and n:
                out.setdefault(norm(name), []).append((n, [int(y) for y in re.findall(r"\b(?:19|20)\d\d\b", cells[yi])]))
    return out


# ---------------- ESPN'de istatistigi olmayanlar (Wikipedia) ----------------
WIKI = "https://en.wikipedia.org/w/api.php"
OLD_NAMES = {"seattle supersonics": "OKC", "new jersey nets": "BKN", "new york nets": "BKN", "kansas city kings": "SAC",
             "kansas city-omaha kings": "SAC", "kansas city–omaha kings": "SAC", "cincinnati royals": "SAC", "san diego clippers": "LAC",
             "los angeles clippers": "LAC", "buffalo braves": "LAC", "washington bullets": "WSH", "capital bullets": "WSH",
             "baltimore bullets": "WSH", "vancouver grizzlies": "MEM", "charlotte bobcats": "CHA", "new orleans hornets": "NO",
             "new orleans/oklahoma city hornets": "NO", "new orleans jazz": "UTAH", "san diego rockets": "HOU",
             "san francisco warriors": "GS"}


def wiki_seasons(text, tid):
    """Kariyer tablosu satirlari (normal sezon, NBA). Sutunlar: GP GS MIN FG% 3P% FT% (OFF DEF) REB AST STL BLK PPG."""
    at = re.search(r"NBA player statistics start|=+ *Regular season *=+", text, re.I)
    out, seen, aba = [], set(), {tid["san antonio spurs"], tid["denver nuggets"], tid["indiana pacers"], tid["brooklyn nets"]}
    for chunk in re.split(r"\n\|-", text[at.start():] if at else ""):
        if re.search(r"\{\{(abay|ABA Year)|\(ABA\)|ABA season", chunk, re.I):
            continue
        for t in re.finditer(r"\[\[(\d{4})[–-]\d{2,4} ([^\]|]+?) season[^\]]*\]\]", chunk):
            team, year = tid.get(t.group(2).strip().lower()), int(t.group(1)) + 1
            if team:
                break
        else:
            continue
        if year <= 1976 and team in aba:          # o yillarda bu takimlar ABA'daydi
            continue
        cells = re.split(r"\|\||\n\|", chunk[t.end():])[1:]
        vals = [re.sub(r"<ref.*?(/>|</ref>)|\{\{[^}]*\}\}|'{3}|(style|bgcolor|align)=[^|]*\||[^0-9.]", "", c) for c in cells]
        vals = [v for v, c in zip(vals, cells) if not c.lstrip().startswith("}")]
        if len(vals) == 13:                       # hucum ve savunma ribaundu ayri yazilmis
            vals = vals[:6] + vals[8:]
        if len(vals) != 11 or (year, team) in seen or not 0 < num(vals[0]) <= 85:
            continue
        seen.add((year, team))                    # playoff tablosu sonra gelir: ilk satir normal sezon
        g = dict(zip(("gp", "gs", "min", "fg", "3p", "ft", "reb", "ast", "stl", "blk", "pts"), map(num, vals)))
        out.append({"y": year, "t": team, **{k: g[k] for k in ("gp", "min", "pts", "reb", "ast", "stl", "blk")}})
    return out


def wiki_text(title):
    j = get(WIKI, {"action": "parse", "page": title, "prop": "wikitext", "format": "json", "formatversion": 2, "redirects": 1})
    return ((j or {}).get("parse") or {}).get("wikitext") or ""


def wiki_career(name, spells, tid, abbr):
    """spells: degrees.json takim-sezonlari ("1980-BOS"). Bulunamazsa istatistiksiz doner."""
    want = {(int(x[:4]), abbr[x[5:]]) for x in spells if x[5:] in abbr}
    best = []
    titles, tried = [name, f"{name} (basketball)"], set()
    for k in range(8):
        if k == 2:
            j = get(WIKI, {"action": "query", "list": "search", "srsearch": f'intitle:"{name}" NBA basketball', "srlimit": 6, "format": "json"})
            titles += [x["title"] for x in ((j or {}).get("query") or {}).get("search") or []]
        if k >= len(titles):
            break
        if titles[k] in tried:
            continue
        tried.add(titles[k])
        rows = wiki_seasons(wiki_text(titles[k]), tid)
        hit = len({(x["y"], x["t"]) for x in rows} & want)
        if hit * 2 >= len(want) and len(rows) > len(best):
            best = rows
            break
    have = {(x["y"], x["t"]) for x in best}
    seasons = best + [{"y": y, "t": t, "gp": 0} for y, t in sorted(want - have)]
    gp = sum(x["gp"] for x in best)
    car = {k: (sum(x[k] * x["gp"] for x in best) / gp if gp else 0.0) for k in ("min", "pts", "reb", "ast", "stl", "blk")}
    return {"seasons": seasons, "career": {"gp": float(gp), **car}, "wiki": bool(best)}


# ESPN'in odul listesindeki ad -> havuzdaki ad
AWARD_NAMES = {"dannyroundfield": "danroundfield", "michealrichardson": "michealrayrichardson",
               "williambuckner": "quinnbuckner", "williamhanzlik": "billhanzlik",
               "samuelfedor": "alexenglish"}          # 4918: 1982, 1983, 1986 All-NBA, Denver
# Aramada bulunsun diye ikinci ad (havuzdaki ad -> bilinen diger adi)
NICKNAMES = {"Anfernee Hardaway": "Penny Hardaway", "Metta World Peace": "Ron Artest", "Nene": "Nene Hilario",
             "Daniel Gibson": "Boobie Gibson", "Mahmoud Abdul-Rauf": "Chris Jackson", "Ronald Murray": "Flip Murray",
             "Moritz Wagner": "Moe Wagner"}


def drop_twins(players):
    """Ayni kisi iki kaynaktan iki adla gelmis olabilir (Nic / Nicolas Claxton): "r:" kimlikli kopya atilir.
    Eskilerde kopyanin adi gosterilir (ESPN "Tyrone Bogues", herkes "Muggsy Bogues" yaziyor); diger ad aramada kalir."""
    last = lambda n: norm(re.sub(r"\b(jr|sr|ii|iii|iv)\b\.?", "", n, flags=re.I).split()[-1])
    espn = {}
    for pid, p in players.items():
        if not pid.startswith("r:"):
            espn.setdefault(last(p["n"]), []).append(p)
    out = []
    for pid, p in list(players.items()):
        for q in espn.get(last(p["n"]), []) if pid.startswith("r:") else []:
            # RAPTOR arsivi 2022'de biter; ESPN eski Charlotte Hornets'i New Orleans (3) sayar
            near = abs(p["y0"] - q["y0"]) <= 1 and (abs(p["y1"] - q["y1"]) <= 1 or q["y1"] >= p["y1"] == 2022)
            a, b = ({"30" if t == "3" else t for t in x["t"]} for x in (p, q))
            same_teams = len(a ^ b) <= 1 and a & b
            same_gp = p["c"]["gp"] > 50 and abs(p["c"]["gp"] - q["c"].get("gp", 0)) <= 3
            if near and (same_teams or same_gp) and (p["n"][0] == q["n"][0] or same_gp):
                out.append((p["n"], q["n"]))
                if norm(p["n"]) != norm(q["n"]):
                    q["alt"] = p["n"]
                    if q["y1"] < 2015:
                        q["n"], q["alt"] = q["alt"], q["n"]
                del players[pid]
                break
    for p in players.values():
        if p["n"] in NICKNAMES:
            p["alt"] = NICKNAMES[p["n"]]
    return out


def old_charlotte(played, teams):
    """ESPN 1988-2002 Charlotte Hornets sezonlarini New Orleans'a yaziyor; NBA kayitlarinda (ve herkesin aklinda)
    Charlotte. Mourning, Rice, Curry "Charlotte Hornets" karesinde reddediliyordu: ek takim olarak eklenir."""
    return ["30"] if "30" not in teams and any(t == "3" and y <= 2002 for y, t in played) else []


def award_counts(wins, names, pid, name, played):
    """wins: {ESPN kimligi: [(odul, yil, takim)]}. ESPN odulu bazen adasin kimligine yaziyor (Bobby Jones) ya da
    oyuncunun kendi kimligi bizdekiyle ayni degil (Bird): ad ve o yilki takim tutmali."""
    got = {}
    for aid, rows in wins.items():
        if aid != pid and AWARD_NAMES.get(names.get(aid), names.get(aid)) != norm(name):
            continue
        for award, year, team in rows:
            if (year, team) in played or (aid == pid and year in {y for y, _ in played}):
                got.setdefault(award, set()).add(year)
    return {k: len(v) for k, v in got.items()}


def star_count(stars, name, y0, y1):
    """Ad ayni olan baba-ogul ya da adaslar karismasin: secim yillari oyuncunun sezonlarina denk gelmeli."""
    return max((n for n, years in stars.get(norm(name), []) if any(y0 <= y <= y1 for y in years)), default=0)


def main():
    t0 = time.time()
    uni, known = universe()
    old = {}
    if "--merge" in sys.argv:
        old = json.load(open(OUT, encoding="utf-8"))["players"]
        uni = {k: v for k, v in uni.items() if k not in old}
    print("players", len(uni))
    tm = teams()
    print("teams", len(tm))

    careers = {}
    with cf.ThreadPoolExecutor(6) as ex:
        for i, (pid, c) in enumerate(ex.map(career, [p for p in uni if not p.startswith("r:")])):
            if c:
                careers[pid] = c
            if i % 300 == 0:
                print(f"  careers {i}/{len(uni)}  {time.time() - t0:.0f}s")
    print("careers", len(careers))
    abbr = {t["abbr"]: i for i, t in tm.items()}
    tid = {t["name"].lower(): i for i, t in tm.items()} | {k: abbr[v] for k, v in OLD_NAMES.items()}
    deg = json.load(open(os.path.join(ROOT, "services", "degrees.json"), encoding="utf-8"))["players"]
    gone = [pid for pid in uni if pid in deg and not (careers.get(pid) or {}).get("seasons")]
    for pid in gone:
        careers[pid] = wiki_career(uni[pid], deg[pid]["s"], tid, abbr)
    bare = [uni[p] for p in gone if not careers[p]["wiki"]]
    print("wikipedia careers", len(gone) - len(bare), "without stats", len(bare), ascii(bare[:60]))

    awards, champs = {}, {}
    with cf.ThreadPoolExecutor(6) as ex:
        for year, rows in ex.map(season_awards, range(FIRST_SEASON, LAST_SEASON + 1)):
            for r in rows:
                if r["award"] == "fmvp" and r["team"]:
                    champs[year] = r["team"]
                if r["pid"]:
                    awards.setdefault(r["pid"], []).append((r["award"], year, r["team"]))
    print("champions", len(champs), sorted(champs.items())[-3:])

    names = {aid: norm((get(f"{CORE}/athletes/{aid}") or {}).get("displayName")) for aid in awards}
    stars = all_stars()
    print("all-star names", len(stars))

    players, unmatched = dict(old), 0
    for pid, name in uni.items():
        c = careers.get(pid)
        if not c or not c["seasons"]:
            continue
        seasons = c["seasons"]
        team_ids = sorted({s["t"] for s in seasons if s["t"] in tm})
        ring = sorted({s["y"] for s in seasons if champs.get(s["y"]) == s["t"]
                       and (s.get("gp", 0) >= 1 or pid in gone)})
        aw = award_counts(awards, names, pid, name, {(s["y"], s["t"]) for s in seasons})
        y0, y1 = min(s["y"] for s in seasons), max(s["y"] for s in seasons)
        n_as = star_count(stars, name, y0, y1)
        q = lambda k: max((s.get(k, 0) for s in seasons if s.get("gp", 0) >= 40), default=0.0)
        players[pid] = {
            "n": name, "t": team_ids, "y0": y0, "y1": y1,
            "yrs": len({s["y"] for s in seasons}), "ring": len(ring), "as": n_as, "aw": aw,
            "c": {k: round(v, 1) for k, v in c["career"].items()},
            "best": {k: round(q(k), 1) for k in ("pts", "reb", "ast", "stl", "blk")},
        }
        extra = old_charlotte({(s["y"], s["t"]) for s in seasons}, team_ids)
        if extra:
            players[pid]["t2"] = extra
        if pid not in known:
            players[pid]["x"] = 1
    print("twins dropped", ascii(drop_twins(players)))
    # Wikipedia'daki All-Star adlarindan havuzda eslesmeyen (cogu 1986 oncesi emekliler)
    names = {norm(p["n"]) for p in players.values()}
    unmatched = [k for k in stars if k not in names]
    print("players out", len(players), "all-star names not in pool:", len(unmatched))
    json.dump({"built": time.strftime("%Y-%m-%d"), "teams": tm, "champions": {str(k): v for k, v in champs.items()},
               "players": players}, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"wrote {OUT} in {time.time() - t0:.0f}s, {os.path.getsize(OUT) // 1024} KB")


if __name__ == "__main__":
    main()
