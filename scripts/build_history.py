"""
NBA tarih veri seti (services/history.json): 1946-47'den gecen sezona her
franchise'in her sezonu, playoff serileri, sampiyonlar, Elo gecmisi, en
buyuk surprizler ve skor kombinasyonlari (Scorigami).

Kaynaklar:
  - 1946-47 .. 2014-15: FiveThirtyEight "nbaallelo.csv" (CC BY 4.0),
    https://github.com/fivethirtyeight/data/tree/master/nba-elo
  - 2015-16 .. gecen sezon: ESPN takim fikstrleri (normal sezon + playoff)
Calistirma: python scripts/build_history.py path/to/nbaallelo.csv
"""
import collections
import concurrent.futures as cf
import csv
import json
import os
import sys
import time
from datetime import datetime

import requests

OUT = os.path.join(os.path.dirname(__file__), "..", "services", "history.json")
UA = {"User-Agent": "Mozilla/5.0"}
SCHED = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams/{abbr}/schedule?season={season}&seasontype={st}"
FIRST_ESPN = 2016

# Bugunku 30 franchise: anahtar -> (ESPN kisaltmasi, guncel ad)
FRANCHISES = {
    "hawks": ("ATL", "Atlanta Hawks"), "celtics": ("BOS", "Boston Celtics"), "nets": ("BKN", "Brooklyn Nets"),
    "hornets": ("CHA", "Charlotte Hornets"), "bulls": ("CHI", "Chicago Bulls"), "cavaliers": ("CLE", "Cleveland Cavaliers"),
    "mavericks": ("DAL", "Dallas Mavericks"), "nuggets": ("DEN", "Denver Nuggets"), "pistons": ("DET", "Detroit Pistons"),
    "warriors": ("GS", "Golden State Warriors"), "rockets": ("HOU", "Houston Rockets"), "pacers": ("IND", "Indiana Pacers"),
    "clippers": ("LAC", "LA Clippers"), "lakers": ("LAL", "Los Angeles Lakers"), "grizzlies": ("MEM", "Memphis Grizzlies"),
    "heat": ("MIA", "Miami Heat"), "bucks": ("MIL", "Milwaukee Bucks"), "timberwolves": ("MIN", "Minnesota Timberwolves"),
    "pelicans": ("NO", "New Orleans Pelicans"), "knicks": ("NY", "New York Knicks"), "thunder": ("OKC", "Oklahoma City Thunder"),
    "magic": ("ORL", "Orlando Magic"), "76ers": ("PHI", "Philadelphia 76ers"), "suns": ("PHX", "Phoenix Suns"),
    "blazers": ("POR", "Portland Trail Blazers"), "kings": ("SAC", "Sacramento Kings"), "spurs": ("SA", "San Antonio Spurs"),
    "raptors": ("TOR", "Toronto Raptors"), "jazz": ("UTAH", "Utah Jazz"), "wizards": ("WSH", "Washington Wizards"),
}
# 538 franchise kimligi -> bizim anahtar (yoksa kapanmis takim)
FRAN538 = {
    "Hawks": "hawks", "Celtics": "celtics", "Nets": "nets", "Hornets": "hornets", "Bulls": "bulls", "Cavaliers": "cavaliers",
    "Mavericks": "mavericks", "Nuggets": "nuggets", "Pistons": "pistons", "Warriors": "warriors", "Rockets": "rockets",
    "Pacers": "pacers", "Clippers": "clippers", "Lakers": "lakers", "Grizzlies": "grizzlies", "Heat": "heat", "Bucks": "bucks",
    "Timberwolves": "timberwolves", "Pelicans": "pelicans", "Knicks": "knicks", "Thunder": "thunder", "Magic": "magic",
    "Sixers": "76ers", "Suns": "suns", "Trailblazers": "blazers", "Kings": "kings", "Spurs": "spurs", "Raptors": "raptors",
    "Jazz": "jazz", "Wizards": "wizards",
}
# 1988-2002 Charlotte Hornets resmi olarak bugunku Charlotte'un gecmisi (538'de Pelicans altinda)
CODE_FRAN = {"CHH": "hornets"}
# Takim kodu -> o donemki ad
CODE_NAME = {
    "TRH": "Toronto Huskies", "NYK": "New York Knicks", "BOS": "Boston Celtics", "PHW": "Philadelphia Warriors",
    "CHS": "Chicago Stags", "STB": "St. Louis Bombers", "CLR": "Cleveland Rebels", "DTF": "Detroit Falcons",
    "PIT": "Pittsburgh Ironmen", "PRO": "Providence Steamrollers", "WSC": "Washington Capitols", "BLB": "Baltimore Bullets",
    "INJ": "Indianapolis Jets", "MNL": "Minneapolis Lakers", "ROC": "Rochester Royals", "FTW": "Fort Wayne Pistons",
    "AND": "Anderson Packers", "DNN": "Denver Nuggets", "INO": "Indianapolis Olympians", "SHE": "Sheboygan Red Skins",
    "SYR": "Syracuse Nationals", "TRI": "Tri-Cities Blackhawks", "WAT": "Waterloo Hawks", "MLH": "Milwaukee Hawks",
    "STL": "St. Louis Hawks", "CIN": "Cincinnati Royals", "DET": "Detroit Pistons", "LAL": "Los Angeles Lakers",
    "SFW": "San Francisco Warriors", "CHP": "Chicago Packers", "CHZ": "Chicago Zephyrs", "BAL": "Baltimore Bullets",
    "PHI": "Philadelphia 76ers", "CHI": "Chicago Bulls", "SDR": "San Diego Rockets", "SEA": "Seattle SuperSonics",
    "MIL": "Milwaukee Bucks", "PHO": "Phoenix Suns", "ATL": "Atlanta Hawks", "BUF": "Buffalo Braves",
    "CLE": "Cleveland Cavaliers", "POR": "Portland Trail Blazers", "GSW": "Golden State Warriors", "HOU": "Houston Rockets",
    "KCO": "Kansas City-Omaha Kings", "CAP": "Capital Bullets", "WSB": "Washington Bullets", "NOJ": "New Orleans Jazz",
    "KCK": "Kansas City Kings", "NYN": "New York Nets", "NJN": "New Jersey Nets", "DEN": "Denver Nuggets",
    "IND": "Indiana Pacers", "SAS": "San Antonio Spurs", "SDC": "San Diego Clippers", "UTA": "Utah Jazz",
    "DAL": "Dallas Mavericks", "LAC": "Los Angeles Clippers", "SAC": "Sacramento Kings", "CHH": "Charlotte Hornets",
    "MIA": "Miami Heat", "MIN": "Minnesota Timberwolves", "ORL": "Orlando Magic", "TOR": "Toronto Raptors",
    "VAN": "Vancouver Grizzlies", "WAS": "Washington Wizards", "MEM": "Memphis Grizzlies", "NOH": "New Orleans Hornets",
    "NOK": "New Orleans/Oklahoma City Hornets", "CHA": "Charlotte Bobcats", "OKC": "Oklahoma City Thunder",
    "BRK": "Brooklyn Nets", "NOP": "New Orleans Pelicans", "CHO": "Charlotte Hornets",
}
DEFUNCT = {"Baltimore": "baltimore-bullets", "Bombers": "bombers", "Capitols": "capitols", "Denver": "denver-nuggets-1950",
           "Falcons": "falcons", "Huskies": "huskies", "Ironmen": "ironmen", "Jets": "jets", "Olympians": "olympians",
           "Packers": "packers", "Rebels": "rebels", "Redskins": "redskins", "Stags": "stags", "Steamrollers": "steamrollers",
           "Waterloo": "waterloo"}
ESPN_FRAN = {v[0]: k for k, v in FRANCHISES.items()}
ESPN_FRAN.update({"GSW": "warriors", "NOP": "pelicans", "NYK": "knicks", "SAS": "spurs", "UTA": "jazz", "WAS": "wizards"})

# ESPN kisaltmasi -> 538 takim kodu (adlar CODE_NAME'den)
ESPN_CODE = {"GS": "GSW", "NY": "NYK", "SA": "SAS", "NO": "NOP", "UTAH": "UTA", "WSH": "WAS", "PHX": "PHO", "BKN": "BRK",
             "CHA": "CHO"}

HOME = 100
K = 20


def elo_shift(elo_h, elo_a, hs, as_, neutral=False):
    adv = 0 if neutral else HOME
    p = 1 / (1 + 10 ** (-(elo_h + adv - elo_a) / 400))
    home_won = hs > as_
    diff = (elo_h + adv - elo_a) * (1 if home_won else -1)
    mult = ((abs(hs - as_) + 3) ** 0.8) / (7.5 + 0.006 * diff)
    return K * mult * ((1 if home_won else 0) - p), p


def load_538(path):
    games = []
    for r in csv.DictReader(open(path, encoding="utf-8")):
        if r["lg_id"] != "NBA" or r["_iscopy"] != "0":
            continue
        loc = r["game_location"]
        team = {"fran": CODE_FRAN.get(r["team_id"]) or FRAN538.get(r["fran_id"]) or DEFUNCT[r["fran_id"]], "code": r["team_id"],
                "pts": int(r["pts"]), "elo_i": float(r["elo_i"]), "elo_n": float(r["elo_n"])}
        opp = {"fran": CODE_FRAN.get(r["opp_id"]) or FRAN538.get(r["opp_fran"]) or DEFUNCT[r["opp_fran"]], "code": r["opp_id"],
               "pts": int(r["opp_pts"]), "elo_i": float(r["opp_elo_i"]), "elo_n": float(r["opp_elo_n"])}
        home, away = (opp, team) if loc == "A" else (team, opp)
        p_team = float(r["forecast"])
        p_home = 1 - p_team if loc == "A" else p_team
        d = datetime.strptime(r["date_game"], "%m/%d/%Y")
        games.append({"date": d.strftime("%Y-%m-%d"), "season": int(r["year_id"]), "po": r["is_playoffs"] == "1",
                      "neutral": loc == "N", "home": home, "away": away, "p_home": p_home})
    games.sort(key=lambda g: g["date"])
    return games


def _get(url):
    for i in range(4):
        try:
            r = requests.get(url, headers=UA, timeout=20)
            if r.status_code == 200:
                return r.json()
        except requests.RequestException:
            pass
        time.sleep(1.5 * (i + 1))
    raise RuntimeError(url)


def espn_season(season):
    """Bir sezonun normal sezon ve playoff maclari (Kupa finali ve play-in haric)."""
    out = {}
    jobs = [(v[0], st) for v in FRANCHISES.values() for st in (2, 3)]
    with cf.ThreadPoolExecutor(8) as ex:
        for (abbr, st), d in zip(jobs, ex.map(lambda j: _get(SCHED.format(abbr=j[0].lower(), season=season, st=j[1])), jobs)):
            for e in d.get("events") or []:
                c = (e.get("competitions") or [{}])[0]
                stype = (e.get("seasonType") or {}).get("type")
                if stype not in (2, 3) or (c.get("type") or {}).get("abbreviation") == "CC":
                    continue
                if ((c.get("status") or {}).get("type") or {}).get("state") != "post":
                    continue
                side = {x.get("homeAway"): x for x in c.get("competitors") or []}
                h, a = side.get("home"), side.get("away")
                try:
                    hs, as_ = int(float(h["score"]["value"])), int(float(a["score"]["value"]))
                except (KeyError, TypeError, ValueError):
                    continue
                fh, fa = ESPN_FRAN.get(h["team"]["abbreviation"]), ESPN_FRAN.get(a["team"]["abbreviation"])
                if not fh or not fa or hs == as_:
                    continue
                out[e["id"]] = {"date": e["date"][:10], "season": season, "po": stype == 3, "neutral": bool(c.get("neutralSite")),
                                "home": {"fran": fh, "code": ESPN_CODE.get(h["team"]["abbreviation"], h["team"]["abbreviation"]), "pts": hs},
                                "away": {"fran": fa, "code": ESPN_CODE.get(a["team"]["abbreviation"], a["team"]["abbreviation"]), "pts": as_}}
    print(season, len(out), flush=True)
    return sorted(out.values(), key=lambda g: g["date"])


def run_elo(games, start):
    """538 sonrasi maclara ayni yontemle Elo: sezon arasi 1505'e dogru %25 cekilme."""
    elo = dict(start)
    season = None
    for g in games:
        if g["season"] != season:
            season = g["season"]
            elo = {k: 0.75 * v + 0.25 * 1505 for k, v in elo.items()}
        h, a = g["home"], g["away"]
        eh, ea = elo.get(h["fran"], 1300), elo.get(a["fran"], 1300)
        shift, p = elo_shift(eh, ea, h["pts"], a["pts"], g["neutral"])
        h["elo_i"], a["elo_i"] = eh, ea
        elo[h["fran"]], elo[a["fran"]] = eh + shift, ea - shift
        h["elo_n"], a["elo_n"] = eh + shift, ea - shift
        g["p_home"] = p
    return elo


def series_of(games):
    """Playoff maclarindan seriler: (sezon, iki takim) -> galibiyetler. Tur, kazananin sonra oynadigi seri sayisindan."""
    by = collections.OrderedDict()
    for g in games:
        if not g["po"]:
            continue
        key = (g["season"], tuple(sorted((g["home"]["fran"], g["away"]["fran"]))))
        s = by.setdefault(key, {"season": g["season"], "start": g["date"], "end": g["date"], "w": collections.Counter(), "code": {}})
        s["end"] = g["date"]
        win = g["home"] if g["home"]["pts"] > g["away"]["pts"] else g["away"]
        s["w"][win["fran"]] += 1
        for side in (g["home"], g["away"]):
            s["code"][side["fran"]] = side["code"]
    out = collections.defaultdict(list)
    for (season, pair), s in by.items():
        a, b = pair
        win, lose = (a, b) if s["w"][a] > s["w"][b] else (b, a)
        out[season].append({"win": win, "lose": lose, "ww": s["w"][win], "lw": s["w"][lose], "start": s["start"], "end": s["end"],
                            "wc": s["code"][win], "lc": s["code"][lose]})
    for season, lst in out.items():
        lst.sort(key=lambda s: s["start"])

        def stage(s):
            """Final 0; kazananin bir sonraki serisinin turu + 1 (kazanan hep bir sonraki turu oynar)."""
            nxt = [t for t in lst if t["start"] > s["start"] and s["win"] in (t["win"], t["lose"])]
            return 0 if not nxt else stage(min(nxt, key=lambda t: t["start"])) + 1
        for s in lst:
            s["stage"] = stage(s)
    return out


def main(path):
    games = load_538(path)
    end = {}
    for g in games:
        for side in ("home", "away"):
            end[g[side]["fran"]] = g[side]["elo_n"]
    last_season = int(sys.argv[2]) if len(sys.argv) > 2 else 2026
    for season in range(FIRST_ESPN, last_season + 1):
        new = espn_season(season)
        run_end = run_elo(new, end)
        end = run_end
        games.extend(new)
    games.sort(key=lambda g: g["date"])
    series = series_of(games)

    # Sezon ozetleri
    seasons = collections.defaultdict(dict)        # fran -> season -> ozet
    for g in games:
        for me, opp in (("home", "away"), ("away", "home")):
            t = g[me]
            s = seasons[t["fran"]].setdefault(g["season"], {"w": 0, "l": 0, "pw": 0, "pl": 0, "code": t["code"],
                                                            "elo_peak": 0, "elo_low": 9999, "pf": 0, "pa": 0, "n": 0})
            won = t["pts"] > g[opp]["pts"]
            if g["po"]:
                s["pw" if won else "pl"] += 1
            else:
                s["w" if won else "l"] += 1
                s["pf"] += t["pts"]
                s["pa"] += g[opp]["pts"]
                s["n"] += 1
                s["code"] = t["code"]
            s["elo_peak"] = max(s["elo_peak"], t["elo_n"])
            s["elo_low"] = min(s["elo_low"], t["elo_n"])
            s["elo_end"] = t["elo_n"]
    champions = {}
    for season, lst in series.items():
        for s in lst:
            r = seasons[s["win"]][season]
            r["stage"] = min(r.get("stage", 99), s["stage"])
            r2 = seasons[s["lose"]][season]
            r2["stage"] = min(r2.get("stage", 99), s["stage"])
            if s["stage"] == 0:
                champions[season] = s["win"]
                r["champ"] = 1
    # 1950 sezonunda bazi seriler ayni anda: kontrol icin tek sampiyon/sezon
    fr_out = {}
    for fran, by in seasons.items():
        rows = {}
        for season, s in sorted(by.items()):
            rows[str(season)] = {"c": s["code"], "w": s["w"], "l": s["l"], "pw": s["pw"], "pl": s["pl"],
                                 "st": s.get("stage", -1), "ch": s.get("champ", 0),
                                 "e": round(s["elo_end"]), "ep": round(s["elo_peak"]), "el": round(s["elo_low"]),
                                 "mov": round((s["pf"] - s["pa"]) / s["n"], 1) if s["n"] else 0,
                                 "pf": round(s["pf"] / s["n"], 1) if s["n"] else 0, "pa": round(s["pa"] / s["n"], 1) if s["n"] else 0}
        cur = FRANCHISES.get(fran)
        names = []
        for season in sorted(by):
            nm = CODE_NAME.get(by[season]["code"], by[season]["code"])
            if names and names[-1][2] == nm:
                names[-1][1] = season
            else:
                names.append([season, season, nm])
        fr_out[fran] = {"abbr": cur[0] if cur else None, "name": cur[1] if cur else names[-1][2], "active": bool(cur),
                        "names": names, "seasons": rows}

    # Surprizler ve en iyi takimlar
    upsets = []
    for g in games:
        hw = g["home"]["pts"] > g["away"]["pts"]
        p_win = g["p_home"] if hw else 1 - g["p_home"]
        win, lose = (g["home"], g["away"]) if hw else (g["away"], g["home"])
        upsets.append((p_win, g["date"], g["season"], g["po"], win["fran"], win["code"], win["pts"], lose["fran"], lose["code"], lose["pts"]))
    upsets.sort()
    top_upsets = [{"p": round(u[0], 3), "date": u[1], "season": u[2], "po": u[3], "win": u[4], "wc": u[5], "wp": u[6],
                   "lose": u[7], "lc": u[8], "lp": u[9]} for u in upsets[:60]]
    po_upsets = [u for u in upsets if u[3]][:30]

    # Scorigami: (kazanan, kaybeden) -> sayi, ilk ve son mac
    sg = {}
    for g in games:
        h, a = g["home"], g["away"]
        win, lose = (h, a) if h["pts"] > a["pts"] else (a, h)
        key = f"{win['pts']}-{lose['pts']}"
        e = sg.get(key)
        rec = [g["date"], win["code"], lose["code"]]
        if e:
            e[0] += 1
            e[2] = rec
        else:
            sg[key] = [1, rec, rec]

    data = {
        "built": datetime.now().strftime("%Y-%m-%d"), "last_season": last_season,
        "source": "FiveThirtyEight nbaallelo (CC BY 4.0) through 2014-15; ESPN results since",
        "franchises": fr_out,
        "series": {str(k): v for k, v in sorted(series.items())},
        "champions": {str(k): v for k, v in sorted(champions.items())},
        "upsets": top_upsets,
        "po_upsets": [{"p": round(u[0], 3), "date": u[1], "season": u[2], "win": u[4], "wc": u[5], "wp": u[6],
                       "lose": u[7], "lc": u[8], "lp": u[9]} for u in po_upsets],
        "scorigami": sg,
        "end_elo": {k: round(v, 1) for k, v in end.items() if k in FRANCHISES},
        "games": len(games),
    }
    json.dump(data, open(OUT, "w", encoding="utf-8"), separators=(",", ":"))
    print("games", len(games), "champions", len(champions), "size", os.path.getsize(OUT))


if __name__ == "__main__":
    main(sys.argv[1])
