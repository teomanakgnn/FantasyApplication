"""
Virtual GM: bir takimin basina gec, en fazla uc takas yap, sezonun kalanini
yeniden simule et.

Oyuncu degeri: bu sezonun mac basi Game Score'u (Hollinger; ribauntlar ESPN'de
ayrilmadigi icin toplam ribaunt 0.4 ile). Takim gucu: kadronun en iyi 10
oyuncusunun agirlikli toplami (yildizlar daha agir). Takim gucundeki degisim
Elo puanina cevrilir: 30 takimda Elo ile kadro gucu arasindaki egim (~10 Elo /
birim) biraz kisilarak kullanilir. Takaslar deger dengeli olmali: alinan toplam
deger verilenin %5 fazlasini gecemez; kazanc birlestirmeden (2'ye 1) ve
kadro uyumundan gelir.
"""
from services import forecast
from services import stats_tables as st
from services.cache import cache_data
from services.nba_pages import nick
from services.nba_season import get_current_season_year

WEIGHTS = [1.0, 0.95, 0.9, 0.8, 0.7, 0.55, 0.45, 0.35, 0.25, 0.15]
ELO_PER_POINT = 9.0
MAX_TRADES = 3
MAX_SIDE = 3
VALUE_SLACK = 1.05
MIN_ROSTER, ROSTER_GROWTH = 8, 2      # en az 8; en fazla baslangic kadrosunun 2 fazlasi
SIMS = 4000


def game_score(r):
    return (r["pts"] + 0.4 * r["fgm"] - 0.7 * r["fga"] - 0.4 * (r["fta"] - r["ftm"]) + 0.4 * r["reb"] + r["stl"]
            + 0.7 * r["ast"] + 0.7 * r["blk"] - 0.4 * r["pf"] - r["tov"])


@cache_data(ttl=3 * 3600, show_spinner=False, copy_result=False, skip_empty=True)
def rosters():
    """{takim: [oyuncu]} bu sezon en az 3 mac oynayanlar, degere gore."""
    data = st.player_table(get_current_season_year())
    if not data:
        return None
    out = {}
    for r in data["rows"]:
        if r["gp"] < 3:
            continue
        out.setdefault(r["team"], []).append({
            "id": r["id"], "name": r["name"], "pos": r["pos"], "gp": r["gp"], "min": round(r["min"], 1),
            "pts": round(r["pts"], 1), "reb": round(r["reb"], 1), "ast": round(r["ast"], 1),
            "v": round(max(game_score(r), 0.0), 1)})
    for lst in out.values():
        lst.sort(key=lambda p: -p["v"])
    return out


def strength(players):
    vals = sorted((p["v"] for p in players), reverse=True)
    return sum(w * v for w, v in zip(WEIGHTS, vals))


def evaluate(team, trades):
    """Takaslari dogrular ve sezonu yeniden oynatir. (hata, sonuc)"""
    try:
        base = rosters()
        fc = forecast.forecast()
    except Exception as exc:
        print(f"virtual gm data failed: {exc}")
        return "Rosters are unavailable right now. Try again shortly.", None
    if not base or not fc:
        return "unavailable", None
    if team not in base:
        return "Unknown team.", None
    if len(trades) > MAX_TRADES:
        return f"At most {MAX_TRADES} trades.", None
    cur = {t: list(ps) for t, ps in base.items()}
    for n, tr in enumerate(trades, 1):
        partner = str(tr.get("partner") or "")
        give = [str(x) for x in tr.get("give") or []]
        get = [str(x) for x in tr.get("get") or []]
        if partner == team or partner not in cur:
            return f"Trade {n}: pick another team.", None
        if not (1 <= len(give) <= MAX_SIDE and 1 <= len(get) <= MAX_SIDE):
            return f"Trade {n}: send and receive one to {MAX_SIDE} players.", None
        mine = {p["id"]: p for p in cur[team]}
        theirs = {p["id"]: p for p in cur[partner]}
        if any(i not in mine for i in give) or any(i not in theirs for i in get):
            return f"Trade {n}: a player is no longer on that roster.", None
        out_v = sum(mine[i]["v"] for i in give)
        in_v = sum(theirs[i]["v"] for i in get)
        if in_v > out_v * VALUE_SLACK + 0.5:
            return f"Trade {n}: the {nick(partner)} say no. You ask for {in_v:.1f} in value and offer {out_v:.1f}.", None
        new_mine = [p for p in cur[team] if p["id"] not in give] + [theirs[i] for i in get]
        new_theirs = [p for p in cur[partner] if p["id"] not in get] + [mine[i] for i in give]
        for t, ps in ((team, new_mine), (partner, new_theirs)):
            if len(ps) < MIN_ROSTER:
                return f"Trade {n}: the {nick(t)} would have fewer than {MIN_ROSTER} players.", None
            if len(ps) > len(base[t]) + ROSTER_GROWTH:
                return f"Trade {n}: the {nick(t)} have no room for that many players.", None
        cur[team], cur[partner] = new_mine, new_theirs
    adjust = {}
    for t in cur:
        d = strength(cur[t]) - strength(base[t])
        if abs(d) > 1e-6:
            adjust[t] = d * ELO_PER_POINT
    after = forecast.simulate(adjust=adjust, sims=SIMS, track=team)
    row = lambda res, t: next(x for x in res["teams"] if x["abbr"] == t)
    keys = ("elo", "proj_w", "playoffs", "finals", "title", "seed1")
    before = {k: row(fc, team)[k] for k in keys}
    now = {k: row(after, team)[k] for k in keys}
    partners = sorted({tr["partner"] for tr in trades})
    return None, {
        "team": team, "nick": nick(team), "before": before, "after": now, "sample": after["sample"],
        "roster": sorted(cur[team], key=lambda p: -p["v"]),
        "partners": [{"abbr": p, "nick": nick(p), "before": row(fc, p)["title"], "after": row(after, p)["title"],
                      "proj_before": row(fc, p)["proj_w"], "proj_after": row(after, p)["proj_w"]} for p in partners],
        "strength": {"before": round(strength(base[team]), 1), "after": round(strength(cur[team]), 1)},
        "record": {"w": row(fc, team)["w"], "l": row(fc, team)["l"]},
    }
