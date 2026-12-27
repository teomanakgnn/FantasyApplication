"""
Sezon tahmini (/nba/forecast) ve 65 mac takibi (/nba/65-game-watch).

Tahmin: sezonun butun maclari 30 takimin ESPN fikstrunden toplanir. Takim gucu, biten maclarin
skor farklarindan rakibe gore duzeltilmis bir regresyonla (ridge) cikar: tek bir farkli sonuc puani
sert oynatmaz, sezon basinda gecen sezonun skor farki (ortalamaya %25 cekilmis) on bilgi olarak
agir basar, maclar biriktikce yerini bu sezona birakir. Kalan maclar 10.000 kez oynanir: sira,
play-in ve playoff agaci dahil. Her simule sezonda takim gucune sapma eklenir; sezonun ne kadari
kaldiysa sapma o kadar buyuk (gelecekte takimlar degisir: sakatlik, takas).

Neden Elo degil (27.12.2026): 538'in 1990-2015 maclariyla yapilan geri testte (her hafta tahmin,
sezon sonuyla karsilastirma) bu model playoff vekili Brier'i 0,0779 -> 0,0768, galibiyet hatasini
5,03 -> 4,93'e indirdi; haftadan haftaya oynama %23 azaldi (0,048 -> 0,037). Eski Elo (K=20,
skor farki carpani) tek bir farkli galibiyetle takimi 25+ puan oynatiyordu.

NBA Kupasi finali normal sezona sayilmaz (ESPN tipi "CC"), disarida kalir.
"""
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import numpy as np

from services.cache import cache_data
from services.nba_pages import EASTERN, nick, player_log
from services.nba_season import espn_get, get_current_season_year

SCHEDULE_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams/{abbr}/schedule?season={season}"
SIMS = 10000
PTS2ELO = 28.0          # 1 sayi fark = 28 Elo (10 sayilik favori ~%83)
HOME_PTS = 2.5          # gunumuz NBA'inde ev sahibi avantaji (sayi)
HOME_ELO = HOME_PTS * PTS2ELO
LAMBDA = 20.0           # on bilginin agirligi (mac cinsinden): 20 mactan sonra bu sezon agir basar
PRIOR_KEEP = 0.75       # gecen sezonun gucunun tasinan kismi
MOV_CAP = 25            # cop zamani: 25'ten buyuk farklar 25 sayilir
SEASON_GAMES = 82


def rating_sd(frac_left):
    """Simule sezonda takim gucu belirsizligi (Elo): bugunku tahminin hatasi + kalan sezondaki degisim."""
    return math.sqrt(30.0 ** 2 + (90.0 * frac_left) ** 2)


def _score(x):
    s = x.get("score")
    v = s.get("value") if isinstance(s, dict) else s
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _team_games(abbr, season):
    d = espn_get(SCHEDULE_URL.format(abbr=abbr.lower(), season=season), timeout=15).json()
    out = []
    for e in d.get("events") or []:
        c = (e.get("competitions") or [{}])[0]
        if (e.get("seasonType") or {}).get("type") not in (2, "2"):
            continue
        if (c.get("type") or {}).get("abbreviation") == "CC":       # Kupa finali: siralamaya sayilmaz
            continue
        side = {x.get("homeAway"): x for x in c.get("competitors") or []}
        h, a = side.get("home"), side.get("away")
        if not h or not a:
            continue
        st = ((c.get("status") or {}).get("type") or {}).get("state")
        out.append({"id": e.get("id"), "date": e.get("date") or "", "state": st,
                    "home": (h.get("team") or {}).get("abbreviation"), "away": (a.get("team") or {}).get("abbreviation"),
                    "hs": _score(h), "as": _score(a)})
    return out


@cache_data(ttl=3 * 3600, show_spinner=False, copy_result=False, skip_empty=True)
def season_games(season=None):
    """Sezonun butun normal sezon maclari (tekil), tarihe gore."""
    from services import team_pages
    season = season or get_current_season_year()
    abbrs = [t["abbr"] for t in team_pages.teams() if t.get("abbr")]
    with ThreadPoolExecutor(max_workers=8) as ex:
        parts = list(ex.map(lambda a: _team_games(a, season), abbrs))
    known = set(abbrs)
    games = {}
    for part in parts:
        for g in part:
            if g["home"] in known and g["away"] in known:
                games[g["id"]] = g
    return sorted(games.values(), key=lambda g: g["date"])


def _conferences():
    from services.nba_pages import standings
    conf = {}
    for c in standings():
        key = "East" if "east" in (c.get("name") or "").lower() else "West"
        for r in c["rows"]:
            conf[r["abbr"]] = key
    return conf


def _prior_pts(season):
    """Sezon basi guc (sayi): gecen sezonun skor farki (history.json), ortalamaya %25 cekilmis.
    Yoksa gecen sezonun galibiyet oranindan."""
    out = {}
    try:
        from services import history
        h = history.data()
        for f in h["franchises"].values():
            s = f.get("seasons", {}).get(str(season - 1))
            if f.get("active") and f.get("abbr") and s and s.get("mov") is not None:
                out[f["abbr"]] = PRIOR_KEEP * float(s["mov"])
    except Exception:
        out = {}
    if len(out) >= 25:
        return out
    from services.win_totals import get_last_season_records
    try:
        df = get_last_season_records(season)
        for _, r in df.iterrows():
            n = r["WINS"] + r["LOSSES"]
            if n:
                w = min(max(r["WINS"] / n, 0.05), 0.95)
                out[r["TEAM"]] = PRIOR_KEEP * 0.5 * 400 * math.log10(w / (1 - w)) / PTS2ELO
    except Exception:
        pass
    return out


def p_home(elo_home, elo_away):
    return 1.0 / (1.0 + 10 ** (-(elo_home + HOME_ELO - elo_away) / 400.0))


def _ratings(games, season):
    """Takim gucu (Elo olceginde, 1500 ortalama): skor farklarinin rakibe ve sahaya gore duzeltilmis
    ridge regresyonu, gecen sezona dogru cekilmis. Donus {takim: puan}."""
    prior = _prior_pts(season)
    teams = sorted({g["home"] for g in games} | {g["away"] for g in games})
    if not teams:
        return {}
    ix = {t: i for i, t in enumerate(teams)}
    T = len(teams)
    done = [g for g in games if g["state"] == "post" and g["hs"] is not None and g["as"] is not None and g["hs"] != g["as"]]
    A = np.diag(np.full(T, LAMBDA))
    b = np.array([LAMBDA * prior.get(t, 0.0) for t in teams])
    for g in done:
        h, a = ix[g["home"]], ix[g["away"]]
        y = max(-MOV_CAP, min(MOV_CAP, g["hs"] - g["as"])) - HOME_PTS
        A[h, h] += 1
        A[a, a] += 1
        A[h, a] -= 1
        A[a, h] -= 1
        b[h] += y
        b[a] -= y
    r = np.linalg.solve(A, b)
    return {t: 1500.0 + PTS2ELO * float(r[ix[t]]) for t in teams}


def _series(p):
    """Tek mac kazanma olasiligindan 7 macta 4 alma olasiligi."""
    q = 1 - p
    return p ** 4 * (1 + 4 * q + 10 * q ** 2 + 20 * q ** 3)


@cache_data(ttl=3 * 3600, show_spinner=False, copy_result=False)
def forecast():
    return simulate()


def simulate(adjust=None, sims=SIMS, track=None):
    """Sezonun kalani + playoff. adjust: {takim: Elo farki} (Virtual GM takaslari);
    track: bir takimin rastgele bir simule sezonu da donsun (galibiyet ve nereye kadar gitti)."""
    season = get_current_season_year()
    games = season_games(season)
    if not games:
        return None
    conf = _conferences()
    teams = sorted({g["home"] for g in games} | {g["away"] for g in games})
    if len(teams) != 30 or any(t not in conf for t in teams):
        return None
    idx = {t: i for i, t in enumerate(teams)}
    T = len(teams)
    elo = _ratings(games, season)
    E = np.array([elo[t] for t in teams])
    for t, d in (adjust or {}).items():
        if t in idx:
            E[idx[t]] += d

    wins = np.zeros(T)
    losses = np.zeros(T)
    rest = []
    for g in games:
        if g["state"] == "post" and g["hs"] is not None and g["as"] is not None and g["hs"] != g["as"]:
            w, l = (g["home"], g["away"]) if g["hs"] > g["as"] else (g["away"], g["home"])
            wins[idx[w]] += 1
            losses[idx[l]] += 1
        elif g["state"] != "post":
            rest.append(g)

    rng = np.random.default_rng()
    N = sims
    ti = idx.get(track) if track else None
    tr = {k: np.zeros(N, dtype=bool) for k in ("po", "r1", "r2", "conf", "title")}
    # Her simule sezonda takim gucu biraz farkli: puanlarin kendisi de kesin degil
    frac_left = len(rest) / max(len(games), 1)
    ES = (E[None, :] + rng.normal(0, rating_sd(frac_left), (N, T))).astype(np.float32)
    final = np.tile(wins, (N, 1)).astype(np.float32)
    if rest:
        H = np.array([idx[g["home"]] for g in rest])
        A = np.array([idx[g["away"]] for g in rest])
        G = len(rest)
        onehot_h = np.zeros((G, T), dtype=np.float32)
        onehot_h[np.arange(G), H] = 1
        onehot_a = np.zeros((G, T), dtype=np.float32)
        onehot_a[np.arange(G), A] = 1
        for s in range(0, N, 1000):          # bellek: 1000 sezonluk parcalar
            es = ES[s:s + 1000]
            P = 1.0 / (1.0 + 10 ** (-(es[:, H] + HOME_ELO - es[:, A]) / 400.0))
            hw = (rng.random(P.shape, dtype=np.float32) < P).astype(np.float32)
            final[s:s + len(hw)] += hw @ onehot_h + (1 - hw) @ onehot_a
    # Esitlikte kura (gercek esitlik kurallari yerine)
    order_key = final + rng.random((N, T)) * 0.5

    def game(a, b, a_home=True):
        """a ve b dizileri (N): a'nin kazandigi maska."""
        ea, eb = ES[rows, a], ES[rows, b]
        p = 1.0 / (1.0 + 10 ** (-(ea + (HOME_ELO if a_home else -HOME_ELO) - eb) / 400.0))
        return rng.random(len(a)) < p

    def series(a, b):
        """a: ev sahibi avantajli taraf (iyi seri). 4 ev / 3 deplasman ortalamasi."""
        pa = 1.0 / (1.0 + 10 ** (-(ES[rows, a] + HOME_ELO / 7.0 - ES[rows, b]) / 400.0))
        return rng.random(len(a)) < _series(pa)

    rows = np.arange(N)
    seed1 = np.zeros(T)
    top6 = np.zeros(T)
    playin = np.zeros(T)
    playoffs = np.zeros(T)
    conf_win = np.zeros(T)
    title = np.zeros(T)
    champs = {}
    for cname in ("East", "West"):
        members = np.array([idx[t] for t in teams if conf[t] == cname])
        ranks = members[np.argsort(-order_key[:, members], axis=1)]       # N x 15, 1. sira solda
        np.add.at(seed1, ranks[:, 0], 1)
        for s in range(6):
            np.add.at(top6, ranks[:, s], 1)
        for s in range(6, 10):
            np.add.at(playin, ranks[:, s], 1)
        s7, s8, s9, s10 = ranks[:, 6], ranks[:, 7], ranks[:, 8], ranks[:, 9]
        w78 = game(s7, s8)
        seven = np.where(w78, s7, s8)
        loser78 = np.where(w78, s8, s7)
        w910 = game(s9, s10)
        win910 = np.where(w910, s9, s10)
        wlast = game(loser78, win910)
        eight = np.where(wlast, loser78, win910)
        seeds = [ranks[:, 0], ranks[:, 1], ranks[:, 2], ranks[:, 3], ranks[:, 4], ranks[:, 5], seven, eight]
        for s in seeds:
            np.add.at(playoffs, s, 1)
            if ti is not None:
                tr["po"] |= s == ti
        # Ilk tur: 1-8, 4-5, 3-6, 2-7 ; agacta 1/8 ile 4/5, 2/7 ile 3/6 karsilasir
        def adv(a, b):
            return np.where(series(a, b), a, b)
        r1 = [adv(seeds[0], seeds[7]), adv(seeds[3], seeds[4]), adv(seeds[2], seeds[5]), adv(seeds[1], seeds[6])]
        if ti is not None:
            for r in r1:
                tr["r1"] |= r == ti
        seed_no = np.empty((N, T), dtype=np.int16)
        for k, s in enumerate(seeds):
            seed_no[rows, s] = k

        def better(a, b):
            """Seride iyi sira (ev sahibi avantaji) a olsun."""
            a_first = seed_no[rows, a] <= seed_no[rows, b]
            return np.where(a_first, a, b), np.where(a_first, b, a)
        x, y = better(r1[0], r1[1])
        top = adv(x, y)
        x, y = better(r1[2], r1[3])
        bottom = adv(x, y)
        x, y = better(top, bottom)
        champ = adv(x, y)
        if ti is not None:
            tr["r2"] |= (top == ti) | (bottom == ti)
            tr["conf"] |= champ == ti
        np.add.at(conf_win, champ, 1)
        champs[cname] = champ
    e, w = champs["East"], champs["West"]
    e_first = final[rows, e] >= final[rows, w]
    x, y = np.where(e_first, e, w), np.where(e_first, w, e)
    winner = np.where(series(x, y), x, y)
    np.add.at(title, winner, 1)
    sample = None
    if ti is not None:
        tr["title"] = winner == ti
        k = int(rng.integers(N))
        w_ = int(final[k, ti])
        finish = ("Won the title" if tr["title"][k] else "Lost in the Finals" if tr["conf"][k] else
                  "Lost in the conference finals" if tr["r2"][k] else "Lost in the second round" if tr["r1"][k] else
                  "Lost in the first round" if tr["po"][k] else "Missed the playoffs")
        sample = {"w": w_, "l": SEASON_GAMES - w_, "finish": finish}

    out = []
    for t in teams:
        i = idx[t]
        proj = final[:, i]
        out.append({
            "abbr": t, "nick": nick(t), "conf": conf[t], "elo": round(float(E[i])),
            "w": int(wins[i]), "l": int(losses[i]),
            "proj_w": round(float(proj.mean()), 1), "proj_l": round(SEASON_GAMES - float(proj.mean()), 1),
            "lo": int(np.percentile(proj, 10)), "hi": int(np.percentile(proj, 90)),
            "seed1": seed1[i] / N, "top6": top6[i] / N, "playin": playin[i] / N, "playoffs": playoffs[i] / N,
            "finals": conf_win[i] / N, "title": title[i] / N,
            "logo": f"https://a.espncdn.com/i/teamlogos/nba/500/{t}.png",
        })
    out.sort(key=lambda r: (-r["proj_w"], -r["title"]))
    remaining = {t: 0 for t in teams}
    for g in rest:
        remaining[g["home"]] += 1
        remaining[g["away"]] += 1
    return {"teams": out, "played": len(games) - len(rest), "left": len(rest), "sims": N, "sample": sample,
            "remaining": remaining, "season": season, "built": datetime.now(EASTERN)}


# ==================== 65 MAC TAKIBI ====================
# Odul (MVP, All-NBA, Yilin Savunmacisi...) icin 65 mac kurali: en az 20
# dakika oynanan maclar sayilir; 15-20 dakikalik en fazla iki mac da sayilir.

AWARD_GAMES = 65
CANDIDATES = 90
CANDIDATES_HURT = 40


def _qualifying(espn_id, season):
    try:
        log = player_log(str(espn_id), season)
    except Exception:
        return None
    full = short = 0
    for g in log.get("games") or []:
        try:
            m = float(g["s"].get("MIN") or 0)
        except (TypeError, ValueError):
            m = 0
        if m >= 20:
            full += 1
        elif m >= 15:
            short += 1
    return {"full": full, "short": short, "counted": full + min(short, 2), "played": len(log.get("games") or [])}


@cache_data(ttl=3 * 3600, show_spinner=False, copy_result=False)
def games_watch():
    from services import player_pages
    fc = forecast()
    if not fc:
        return None
    season = fc["season"]
    team_played = {}
    for g in season_games(season):
        if g["state"] == "post":
            for t in (g["home"], g["away"]):
                team_played[t] = team_played.get(t, 0) + 1
    allp, _ = player_pages.table()
    n_ranked = player_pages.ranked_count()
    # Yeterli maci olan en iyi oyuncular + az oynamis (cogu sakat) projeksiyonu yuksek olanlar
    pool = allp[:min(n_ranked, CANDIDATES)] + allp[n_ranked:n_ranked + CANDIDATES_HURT]
    pool = [p for p in pool if p.get("id") and p.get("team")]
    with ThreadPoolExecutor(max_workers=8) as ex:
        counts = list(ex.map(lambda p: _qualifying(p["id"], season), pool))
    rows = []
    for p, c in zip(pool, counts):
        if not c:
            continue
        team = _team_key(p["team"], fc["remaining"])
        if team is None:
            continue
        left = fc["remaining"][team]
        spare = c["counted"] + left - AWARD_GAMES      # kalan maclardan kac tane daha kacirabilir
        if c["counted"] >= AWARD_GAMES:
            status = "safe"
        elif spare < 0:
            status = "out"
        elif spare <= 4:
            status = "danger"
        else:
            status = "alive"
        rows.append({"name": p["name"], "slug": p.get("slug"), "team": team, "rank": p.get("rank"),
                     "counted": c["counted"], "short": c["short"], "played": c["played"],
                     "left": left, "spare": spare, "status": status,
                     "need": max(AWARD_GAMES - c["counted"], 0)})
    order = {"danger": 0, "alive": 1, "safe": 2, "out": 3}
    rows.sort(key=lambda r: (order[r["status"]], r["spare"], r["rank"] or 999))
    return {"rows": rows, "built": fc["built"], "team_played": team_played}


ALIASES = {"GSW": "GS", "NOP": "NO", "NYK": "NY", "SAS": "SA", "UTAH": "UTA", "WAS": "WSH", "PHO": "PHX", "BRK": "BKN"}


def _team_key(abbr, known):
    a = (abbr or "").upper()
    if a in known:
        return a
    a = ALIASES.get(a, a)
    if a in known:
        return a
    back = {v: k for k, v in ALIASES.items()}.get(a)
    return back if back in known else None
