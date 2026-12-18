"""NBA tarihi sayfalari: /nba/history, hanedanlar, Elo, franchise'lar, playofflar, Scorigami."""
from fastapi import APIRouter, Request
from fastapi.exceptions import HTTPException
from fastapi.responses import RedirectResponse

from services import history as hs
from web.core import render

router = APIRouter()


def elo_points(series, w=760, h=220, lo=1250, hi=1850, key="e"):
    """SVG cizgisi icin noktalar (sunucuda; sayfa JS'siz de grafik gosterir)."""
    if not series:
        return {"path": "", "dots": [], "w": w, "h": h, "ticks": []}
    s0, s1 = series[0]["s"], series[-1]["s"]
    span = max(s1 - s0, 1)
    pad = 34

    def x(s):
        return pad + (s - s0) / span * (w - pad - 8)

    def y(e):
        e = min(max(e, lo), hi)
        return 8 + (hi - e) / (hi - lo) * (h - 30)
    pts = [(x(p["s"]), y(p[key])) for p in series]
    path = "M" + " L".join(f"{a:.1f},{b:.1f}" for a, b in pts)
    dots = [{"x": round(x(p["s"]), 1), "y": round(y(p[key]), 1), "s": p["s"], "e": p[key]} for p in series if p.get("ch")]
    years = [yr for yr in range((s0 // 10 + 1) * 10, s1 + 1, 10)] if span > 12 else list(range(s0, s1 + 1, 2))
    ticks = [{"x": round(x(yr), 1), "label": str(yr)} for yr in years]
    levels = [{"y": round(y(v), 1), "label": str(v)} for v in (1300, 1500, 1700) if lo <= v <= hi]
    return {"path": path, "dots": dots, "w": w, "h": h, "ticks": ticks, "levels": levels, "base": h - 22}


@router.get("/nba/history")
def history_home(request: Request):
    champs = hs.data()["champions"]
    recent = [{"season": int(s), "label": hs.label(s), "key": k, "name": hs.name_in(k, s)} for s, k in list(champs.items())[-8:]][::-1]
    return render(request, "history_home.html", active="history", recent=recent, n_games=hs.data()["games"],
                  last=hs.last_season(), label=hs.label)


@router.get("/nba/history/dynasties")
def dynasties(request: Request):
    dyn = hs.dynasties()
    for d in dyn:
        d["chart"] = elo_points(d["curve"], w=300, h=90, lo=1350, hi=1850)
    dr = hs.droughts()
    title_dr = sorted(dr, key=lambda r: -r["title_wait"])
    po_dr = sorted([r for r in dr if r["po_wait"] > 0], key=lambda r: -r["po_wait"])
    return render(request, "history_dynasties.html", active="dynasties", dyn=dyn, title_dr=title_dr, po_dr=po_dr,
                  waits=hs.longest_waits(), last=hs.last_season(), label=hs.label)


@router.get("/nba/history/elo")
def elo(request: Request):
    return render(request, "history_elo.html", active="elo", best=hs.greatest(25), worst=hs.worst(12),
                  upsets=hs.upsets(False, 15), po_upsets=hs.upsets(True, 15), teams=hs.franchises(), label=hs.label)


@router.get("/nba/history/franchises")
def franchises(request: Request):
    teams = hs.franchises()
    for t in teams:
        t["titles"] = len(hs.titles(t["key"]))
        t["since"] = min(int(s) for s in t["seasons"])
    defunct = [f for f in hs.franchises(active_only=False) if not f["active"]]
    for t in defunct:
        t["titles"] = len(hs.titles(t["key"]))
    return render(request, "history_franchises.html", active="franchises", teams=teams, defunct=defunct, label=hs.label)


@router.get("/nba/history/franchises/{key}")
def franchise(request: Request, key: str):
    f = hs.franchise(key)
    if not f:
        raise HTTPException(404)
    series = hs.elo_series(key)
    rows = []
    for p in reversed(series):
        r = f["seasons"][str(p["s"])]
        rows.append({"season": p["s"], "label": hs.label(p["s"]), "name": hs.name_in(key, p["s"]), "w": r["w"], "l": r["l"],
                     "e": r["e"], "ep": r["ep"], "mov": r.get("mov"), "finish": hs.finish(r), "ch": r.get("ch", 0),
                     "po": r.get("st", -1) >= 0, "pw": r.get("pw", 0), "pl": r.get("pl", 0)})
    best = sorted(rows, key=lambda r: -r["ep"])[:5]
    w = sum(r["w"] for r in rows)
    l = sum(r["l"] for r in rows)
    pw = sum(r["pw"] for r in rows)
    pl = sum(r["pl"] for r in rows)
    titles = sorted(hs.titles(key))
    return render(request, "history_franchise.html", active="franchises", f=f, rows=rows, best=best, titles=titles,
                  chart=elo_points(series), w=w, l=l, pw=pw, pl=pl, po=sum(1 for r in rows if r["po"]),
                  finals=sum(1 for r in rows if r["finish"] in ("Won the title", "Lost in the Finals")), label=hs.label,
                  teams=hs.franchises())


@router.get("/nba/history/playoffs")
def playoffs(request: Request, season: int = 0):
    seasons = hs.seasons_with_playoffs()
    if not season:
        season = seasons[0]
    rounds = hs.playoff_rounds(season)
    if rounds is None:
        return RedirectResponse("/nba/history/playoffs", status_code=302)
    champ = hs.data()["champions"].get(str(season))
    return render(request, "history_playoffs.html", active="playoffs", season=season, rounds=rounds, seasons=seasons,
                  champ=hs.name_in(champ, season) if champ else None, label=hs.label,
                  canonical="/nba/history/playoffs" if season == seasons[0] else f"/nba/history/playoffs?season={season}")


@router.get("/nba/history/scorigami")
def scorigami(request: Request):
    cur = []
    try:
        from services import forecast
        cur = forecast.season_games()
    except Exception as exc:
        print(f"scorigami current season failed: {exc}")
    counts, base, new = hs.scorigami(cur)
    total = sum(counts.values())
    # Izgara: kazanan sayi (satir) x kaybeden sayi (sutun); sinirlar veriden
    ws = [int(k.split("-")[0]) for k in counts]
    ls = [int(k.split("-")[1]) for k in counts]
    common = sorted(counts.items(), key=lambda kv: -kv[1])[:10]
    once = [(k, base[k]) for k, c in counts.items() if c == 1 and k in base]
    once.sort(key=lambda kv: kv[1][1][0], reverse=True)
    return render(request, "history_scorigami.html", active="scorigami", counts=counts, base=base, new=new, total=total,
                  wmin=min(ws), wmax=max(ws), lmin=min(ls), lmax=max(ls), common=common, recent_once=once[:12],
                  n_scores=len(counts))
