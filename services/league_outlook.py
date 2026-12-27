"""
Lig sonu simulasyonu: playoff ihtimalleri, playoff yoksa tahmini final siralamasi.

Ayarlar ESPN'den okunur (scheduleSettings): playoff takim sayisi (0 = playoff yok),
normal sezon hafta sayisi, playoff turlarinin uzunlugu, yeniden eslestirme (reseed) ve
siralama kurali. Takim sayisi 2'nin kuvveti degilse ust siradakiler ilk turu bay gecer.

Model: her takimin her kalan haftasi icin beklenen kategori toplamlari ve varyanslari
(league_week ile ayni: oyuncu mac basi ESPN projeksiyonu + son 15 gun, NBA takvimi, her
gun en iyi N oyuncu oynar). Kalan her eslesme SIMS kez kategori kategori oynanir. Devam eden
hafta: o ana kadarki gercek kategori degerleri + kalan gunlerin projeksiyonu.

Belirsizlik ufukla buyur (27.12.2026): fantezi kadrolari sezon icinde cok degisir (waiver, takas,
sakatlik), bu yuzden takim gucu her simulasyonda haftadan haftaya rastgele yuruyus yapar: bu haftanin
eslesmesi neredeyse bugunku kadroyla, 10 hafta sonrakiler cok daha belirsiz oynanir. Playoff haftalari
da ayni kuralla. Oyuncu projeksiyonu uzun vadeli: ESPN projeksiyonu, sezon ortalamasi ve son 15 gun
(son 15 gunun agirligi dusuk: tek iyi hafta sezon tahminini oynatmasin).

Sakatlik secenegi: "dahil" modunda sakat oyuncu ESPN'in tahmini donus tarihine kadar
(sakatlik raporundaki returnDate) oynamaz; tarih yoksa duruma gore varsayilan sure.
"Herkes saglikli" modunda butun kadro bugunden itibaren oynar.
"""
import math
import re
from datetime import date, datetime, timedelta, timezone

import numpy as np

from services import league_week as lw
from services.cache import cache_data
from services.espn_league import _team_name, fetch_league

SIMS = 4000
FORM_SD = 0.04             # bugunku takim gucu tahmininin hatasi (projeksiyon carpani)
DRIFT_SD = 0.022           # her gelecek hafta takim gucu bu kadar daha oynar (waiver, takas, sakatlik)
PROJ_WEIGHTS = (("proj", 0.55), ("season", 0.30), ("l15", 0.15))
WEEK_SD = 0.09             # haftalik takim oynakligi (dinlenme, dakika, form): kategori basina
DEFAULT_OUT_DAYS = {"OUT": 14, "INJURY_RESERVE": 30, "SUSPENSION": 7, "DAY_TO_DAY": 1}
STAT_KEY = {int(v): k for k, v in lw.STAT.items()}       # ESPN stat id -> PTS/REB/...
PCT_PARTS = {"FG%": ("FGM", "FGA"), "FT%": ("FTM", "FTA")}
POINTS_CV = 0.35


def horizon_sd(weeks_ahead):
    """Takim gucunun 'weeks_ahead' hafta sonraki belirsizligi (carpan olarak)."""
    return math.sqrt(FORM_SD ** 2 + DRIFT_SD ** 2 * max(weeks_ahead, 0))


def proj_long(pl, season):
    """Sezonun kalani icin mac basi beklenti: ESPN projeksiyonu, sezon ortalamasi (5+ mac) ve son 15 gun
    (3+ mac) agirlikli ortalamasi; olmayan kaynak atlanir."""
    src = {}
    for s in pl.get("stats") or []:
        sid = str(s.get("id") or "")
        if not sid.endswith(str(season)):
            continue
        avg = s.get("averageStats") or {}
        gp = int(float(avg.get("42") or 0))
        if s.get("statSourceId") == 1 and s.get("statSplitTypeId") == 0:
            src["proj"] = avg
        elif s.get("statSourceId") == 0 and s.get("statSplitTypeId") == 0 and gp >= 5:
            src["season"] = avg
        elif s.get("statSourceId") == 0 and s.get("statSplitTypeId") == 2 and gp >= 3:
            src["l15"] = avg
    parts = [(src[k], w) for k, w in PROJ_WEIGHTS if k in src]
    if not parts:
        return lw._proj(pl, season)
    tw = sum(w for _, w in parts)
    return {k: sum(float(a.get(code) or 0) * w for a, w in parts) / tw for k, code in lw.STAT.items()}


class OutlookError(Exception):
    """Kullaniciya gosterilebilecek aciklama."""


@cache_data(ttl=3600, show_spinner=False, copy_result=False, skip_empty=True)
def injury_returns():
    """{ESPN oyuncu kimligi: tahmini donus tarihi} ESPN NBA sakatlik raporundan."""
    from services.espn_api import INJURIES_URL
    from services.nba_season import espn_get
    try:
        data = espn_get(INJURIES_URL, timeout=10).json()
    except Exception as exc:
        print(f"injury returns failed: {exc}")
        return {}
    out = {}
    for team in data.get("injuries") or []:
        for item in team.get("injuries") or []:
            links = " ".join(l.get("href") or "" for l in (item.get("athlete") or {}).get("links") or [])
            m = re.search(r"/id/(\d+)", links)
            back = (item.get("details") or {}).get("returnDate")
            if m and back:
                try:
                    out[int(m.group(1))] = date.fromisoformat(back[:10])
                except ValueError:
                    pass
    return out


def _bracket(size):
    """Standart tablo sirasi: 8 icin [1, 8, 4, 5, 2, 7, 3, 6]."""
    order = [1, 2]
    while len(order) < size:
        n = len(order) * 2 + 1
        order = [x for s in order for x in (s, n - s)]
    return order


def _phi(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _round_groups(keys, rounds, lengths):
    """Playoff hafta kimliklerini turlara boler."""
    if not rounds:
        return []
    if len(keys) == sum(lengths):
        out, i = [], 0
        for n in lengths:
            out.append(keys[i:i + n])
            i += n
        return out
    if len(keys) >= rounds:
        per = len(keys) // rounds
        return [keys[r * per:(r + 1) * per] for r in range(rounds)]
    return [[k] for k in keys] + [[] for _ in range(rounds - len(keys))]


def _settings(data):
    settings = data.get("settings") or {}
    ss = settings.get("scheduleSettings") or {}
    scoring = (settings.get("scoringSettings") or {})
    stype = scoring.get("scoringType") or "H2H_CATEGORY"
    mp = {}
    for k, v in (ss.get("matchupPeriods") or {}).items():
        try:
            mp[int(k)] = [int(w) for w in v]
        except (TypeError, ValueError):
            continue
    reg = int(ss.get("matchupPeriodCount") or (max(mp) if mp else 0))
    n_teams = len(data.get("teams") or [])
    n_po = int(ss.get("playoffTeamCount") or 0)
    if n_po < 2 or n_po > n_teams:
        n_po = 0
    rounds = math.ceil(math.log2(n_po)) if n_po else 0
    by_round = ss.get("playoffMatchupPeriodLengthByRound") or {}
    default_len = int(ss.get("playoffMatchupPeriodLength") or 1) or 1
    lengths = [int(by_round.get(str(r + 1)) or default_len) for r in range(rounds)]
    po_keys = sorted(k for k in mp if k > reg) or list(range(reg + 1, reg + 1 + sum(lengths)))
    return {
        "scoring": stype, "reg": reg, "mp": mp, "n_po": n_po, "rounds": rounds,
        "byes": (2 ** rounds - n_po) if n_po else 0,
        "round_periods": _round_groups(po_keys, rounds, lengths),
        "reseed": bool(ss.get("playoffReseed")),
        "seed_rule": ss.get("playoffSeedingRule") or "H2H_RECORD",
        "divisions": len(ss.get("divisions") or []),
        "items": scoring.get("scoringItems") or [],
    }


def _players(team, season, mode, returns, today, start_day, latest_sp, points_of):
    """Kadro: mac basi projeksiyon, deger ve ilk oynayabilecegi ESPN gunu."""
    out, missing = [], []
    for e in (team.get("roster") or {}).get("entries") or []:
        pl = (e.get("playerPoolEntry") or {}).get("player") or {}
        st = proj_long(pl, season)
        value = points_of(st) if points_of else lw._value(st)
        first = 0
        status = pl.get("injuryStatus") or "ACTIVE"
        if mode == "injuries" and status != "ACTIVE" and status in DEFAULT_OUT_DAYS:
            back = returns.get(pl.get("id"))
            if not back:
                back = today + timedelta(days=DEFAULT_OUT_DAYS[status])
            back = max(back, today + timedelta(days=1))
            first = max((back - start_day).days + 1, latest_sp + 1)
            missing.append({"name": pl.get("fullName") or "", "status": status.replace("_", " ").lower(),
                            "back": back, "value": round(value, 1), "id": pl.get("id")})
        out.append({"pro": pl.get("proTeamId"), "s": st, "v": value, "first": first})
    missing.sort(key=lambda m: -m["value"])
    return out, missing


def _period(players, sps, games, starters, points_of):
    """Bir haftanin beklenen toplamlari, varyanslari ve oynanan mac sayisi."""
    tot = {k: 0.0 for k in lw.STAT}
    var = {k: 0.0 for k in lw.CV}
    pts = pts_var = 0.0
    gp = 0
    for sp in sps:
        today = sorted((p for p in players if sp >= p["first"] and sp in games.get(p["pro"], ())),
                       key=lambda p: -p["v"])[:starters]
        gp += len(today)
        for p in today:
            for k in lw.STAT:
                tot[k] += p["s"][k]
            for k, cv in lw.CV.items():
                var[k] += (cv * p["s"][k]) ** 2
            if points_of:
                pts += p["v"]
                pts_var += (POINTS_CV * p["v"]) ** 2
    for k in var:
        var[k] += (WEEK_SD * tot[k]) ** 2
    pts_var += (WEEK_SD * pts) ** 2
    return {"tot": tot, "var": var, "pts": pts, "pts_var": pts_var, "gp": gp}


def _add(a, b):
    return {"tot": {k: a["tot"][k] + b["tot"][k] for k in a["tot"]},
            "var": {k: a["var"][k] + b["var"][k] for k in a["var"]},
            "pts": a["pts"] + b["pts"], "pts_var": a["pts_var"] + b["pts_var"], "gp": a["gp"] + b["gp"]}


def _partial(entry, points):
    """Devam eden haftanin o ana kadarki degerleri (ESPN scoreByStat / toplam puan)."""
    if points:
        v = entry.get("totalPointsLive", entry.get("totalPoints"))
        return {"pts": float(v or 0)} if v is not None else None
    sbs = (entry.get("cumulativeScore") or {}).get("scoreByStat")
    if not sbs:
        return None
    out = {}
    for sid, key in STAT_KEY.items():
        v = (sbs.get(str(sid)) or {}).get("score")
        out[key] = float(v or 0)
    return out


def _cat_dist(cats, a, b):
    """Analitik: (a kategori kazanir, berabere) olasiliklari listesi."""
    out = []
    for c in cats:
        if c in PCT_PARTS:
            m, at = PCT_PARTS[c]
            pa = a["tot"][m] / a["tot"][at] if a["tot"][at] else 0.0
            pb = b["tot"][m] / b["tot"][at] if b["tot"][at] else 0.0
            sd = math.sqrt(1.6 * (pa * (1 - pa) / max(a["tot"][at], 1) + pb * (1 - pb) / max(b["tot"][at], 1))) or 0.01
            out.append((_phi((pa - pb) / sd), 0.0))
        else:
            sd = math.sqrt(a["var"][c] + b["var"][c]) or 1.0
            d = a["tot"][c] - b["tot"][c]
            if c == "TO":
                d = -d
            win = 1 - _phi((0.5 - d) / sd)
            tie = _phi((0.5 - d) / sd) - _phi((-0.5 - d) / sd)
            out.append((win, tie))
    return out


def _h2h_prob(cats, a, b, points):
    """Tek eslesmede a'nin kazanma ve beraberlik olasiligi (playoff turlari icin)."""
    if points:
        sd = math.sqrt(a["pts_var"] + b["pts_var"]) or 1.0
        return _phi((a["pts"] - b["pts"]) / sd), 0.0
    dist = {0: 1.0}                                   # (a kazanilan - b kazanilan) dagilimi
    for win, tie in _cat_dist(cats, a, b):
        loss = max(0.0, 1 - win - tie)
        nxt = {}
        for k, p in dist.items():
            nxt[k + 1] = nxt.get(k + 1, 0) + p * win
            nxt[k] = nxt.get(k, 0) + p * tie
            nxt[k - 1] = nxt.get(k - 1, 0) + p * loss
        dist = nxt
    return sum(p for k, p in dist.items() if k > 0), dist.get(0, 0.0)


def _simulate(league_id, season, mode):
    data = lw.league_raw(int(league_id), int(season))
    cfg = _settings(data)
    stype = cfg["scoring"]
    if stype not in ("H2H_CATEGORY", "H2H_MOST_CATEGORIES", "H2H_POINTS"):
        raise OutlookError("Season simulations work for head-to-head leagues. This league is scored "
                           "as rotisserie, so there are no matchups to play out.")
    points = stype == "H2H_POINTS"
    settings = data.get("settings") or {}
    cats = [lw.CAT_BY_ID[i["statId"]] for i in cfg["items"] if i.get("statId") in lw.CAT_BY_ID]
    cats = [c for c in lw.ORDER if c in cats] or lw.ORDER
    weights = {}
    if points:
        for i in cfg["items"]:
            key = STAT_KEY.get(i.get("statId"))
            if key:
                weights[key] = float(i.get("points") or 0)
    points_of = (lambda st: sum(st[k] * w for k, w in weights.items())) if points else None

    slots = (settings.get("rosterSettings") or {}).get("lineupSlotCounts") or {}
    starters = sum(int(n) for k, n in slots.items() if int(k) not in (lw.SLOT_BENCH, lw.SLOT_IR)) or 10
    games, first = lw.pro_schedule(int(season))
    wk, start_day = lw.weeks(int(season), first)
    status = data.get("status") or {}
    current = int(status.get("currentMatchupPeriod") or 1)
    latest_sp = int(status.get("latestScoringPeriod") or 1)
    now = datetime.now(timezone.utc)
    today = (now - timedelta(hours=10)).date()       # ABD gunu

    def sps_of(period):
        out = set()
        for w in cfg["mp"].get(period, [period]):
            if w in wk:
                s, e = wk[w]
                out.update(range((s - start_day).days + 1, (e - start_day).days + 2))
        return sorted(out)

    # Bugunun ilk maci basladiysa bugun de "oynanmis" sayilir
    started_today = first.get(latest_sp, 0) <= now.timestamp()
    left_from = latest_sp + 1 if started_today else latest_sp

    teams = data.get("teams") or []
    ids = [t["id"] for t in teams]
    idx = {tid: i for i, tid in enumerate(ids)}
    n = len(ids)
    returns = injury_returns() if mode == "injuries" else {}
    rosters, missing = {}, {}
    for t in teams:
        rosters[t["id"]], missing[t["id"]] = _players(t, season, mode, returns, today, start_day,
                                                     left_from - 1, points_of)

    periods = [p for p in range(current, cfg["reg"] + 1)]
    po_periods = [p for grp in cfg["round_periods"] for p in grp]
    proj = {}
    for p in periods + [p for p in po_periods if p not in periods]:
        sps = sps_of(p)
        if p == current:
            sps = [sp for sp in sps if sp >= left_from]
        elif p < current:
            continue
        for tid in ids:
            proj[(tid, p)] = _period(rosters[tid], sps, games, starters, points_of)

    # Devam eden haftanin gercek degerleri (mMatchup gorunumu, sayfa da ayni istegi kullaniyor)
    live = {}
    try:
        full = fetch_league(int(league_id), int(season), views=("mTeam", "mSettings", "mMatchupScore", "mMatchup"))
        for m in full.get("schedule") or []:
            if m.get("matchupPeriodId") == current:
                for side in ("home", "away"):
                    e = m.get(side) or {}
                    if "teamId" in e:
                        live[e["teamId"]] = _partial(e, points)
    except Exception as exc:
        print(f"outlook live scores failed: {exc}")

    # Su anki rekor
    rec = np.zeros((3, n))
    pf = np.zeros(n)
    for t in teams:
        o = (t.get("record") or {}).get("overall") or {}
        i = idx[t["id"]]
        rec[:, i] = [o.get("wins") or 0, o.get("losses") or 0, o.get("ties") or 0]
        pf[i] = float(o.get("pointsFor") or 0)

    seed = (int(league_id) * 7919 + today.toordinal()) % (2 ** 32)   # iki mod ayni sayilarla
    rng = np.random.default_rng(seed)
    S = SIMS
    z = rng.standard_normal((S, n))
    # Takim gucu rastgele yuruyusu: drift[k] = k hafta sonraki sapma (bu hafta 0)
    steps = rng.standard_normal((max(len(periods), 1), S, n)) * DRIFT_SD
    drift = np.concatenate([np.zeros((1, S, n)), np.cumsum(steps, axis=0)[:-1]], axis=0)
    p_ix = {p: k for k, p in enumerate(periods)}
    W, L, T = (np.repeat(rec[k][None, :], S, axis=0) for k in range(3))
    PF = np.repeat(pf[None, :], S, axis=0)
    matchups = []

    for m in data.get("schedule") or []:
        p = m.get("matchupPeriodId")
        h, a = m.get("home") or {}, m.get("away") or {}
        if p not in periods or "teamId" not in a or m.get("winner") not in (None, "UNDECIDED"):
            continue
        th, ta = h["teamId"], a["teamId"]
        hi, ai = idx[th], idx[ta]
        ph, pa = proj[(th, p)], proj[(ta, p)]
        act_h = live.get(th) if p == current else None
        act_a = live.get(ta) if p == current else None
        if p == current and (act_h is None or act_a is None):
            # Canli deger yok: haftanin tamamini projeksiyondan oyna
            ph, pa = _period(rosters[th], sps_of(p), games, starters, points_of), \
                _period(rosters[ta], sps_of(p), games, starters, points_of)
            act_h = act_a = None
        dk = drift[p_ix.get(p, 0)]
        fh = np.maximum(1 + FORM_SD * z[:, hi] + dk[:, hi], 0.3)
        fa = np.maximum(1 + FORM_SD * z[:, ai] + dk[:, ai], 0.3)

        if points:
            base_h = (act_h or {}).get("pts", 0.0)
            base_a = (act_a or {}).get("pts", 0.0)
            sh = base_h + ph["pts"] * fh + rng.normal(0, math.sqrt(ph["pts_var"]) or 0.01, S)
            sa = base_a + pa["pts"] * fa + rng.normal(0, math.sqrt(pa["pts_var"]) or 0.01, S)
            hw, aw = sh > sa, sa > sh
            W[:, hi] += hw; L[:, hi] += aw; W[:, ai] += aw; L[:, ai] += hw
            PF[:, hi] += sh; PF[:, ai] += sa
            exp_h, exp_a = float(sh.mean()), float(sa.mean())
        else:
            cw_h = np.zeros(S); cw_a = np.zeros(S)
            for c in cats:
                if c in PCT_PARTS:
                    mk, at = PCT_PARTS[c]
                    vals = []
                    for act, pr, f in ((act_h, ph, fh), (act_a, pa, fa)):
                        am, aa = (act or {}).get(mk, 0.0), (act or {}).get(at, 0.0)
                        tm, ta_ = am + pr["tot"][mk], aa + pr["tot"][at]
                        pct = tm / ta_ if ta_ else 0.0
                        sd = math.sqrt(1.6 * pct * (1 - pct) * pr["tot"][at]) / ta_ if ta_ else 0.0
                        vals.append(pct + rng.normal(0, sd or 1e-6, S))
                    d = vals[0] - vals[1]
                    cw_h += d > 0
                    cw_a += d < 0
                else:
                    mh = (act_h or {}).get(c, 0.0) + ph["tot"][c] * fh
                    ma = (act_a or {}).get(c, 0.0) + pa["tot"][c] * fa
                    sd = math.sqrt(ph["var"][c] + pa["var"][c])
                    d = mh - ma + (rng.normal(0, sd, S) if sd else 0)
                    if c == "TO":
                        d = -d
                    cw_h += d >= 0.5
                    cw_a += d <= -0.5
            ties = len(cats) - cw_h - cw_a
            if stype == "H2H_CATEGORY":
                W[:, hi] += cw_h; L[:, hi] += cw_a; T[:, hi] += ties
                W[:, ai] += cw_a; L[:, ai] += cw_h; T[:, ai] += ties
            else:
                hw, aw = cw_h > cw_a, cw_a > cw_h
                tie = ~(hw | aw)
                W[:, hi] += hw; L[:, hi] += aw; T[:, hi] += tie
                W[:, ai] += aw; L[:, ai] += hw; T[:, ai] += tie
            hw = cw_h > cw_a
            aw = cw_a > cw_h
            exp_h, exp_a = float(cw_h.mean()), float(cw_a.mean())
        matchups.append({"period": p, "home": th, "away": ta, "p_home": float(hw.mean()),
                         "p_away": float(aw.mean()), "exp_home": exp_h, "exp_away": exp_a,
                         "live": p == current and act_h is not None})

    games_played = W + L + T
    pct = np.where(games_played > 0, (W + 0.5 * T) / np.maximum(games_played, 1), 0.5)
    key = pct + rng.uniform(0, 1e-7, (S, n))
    if points:
        key = key + 1e-9 * PF
        if "POINTS" in cfg["seed_rule"]:
            key = PF + rng.uniform(0, 1e-3, (S, n))
    order = np.argsort(-key, axis=1)                # order[s, k] = k. siradaki takim
    rank = np.empty_like(order)
    rank[np.arange(S)[:, None], order] = np.arange(n)[None, :]
    dist = np.stack([(rank == r).mean(axis=0) for r in range(n)], axis=1)   # (n takim, n sira)

    # Playoff tablosu
    po = {"playoffs": np.zeros(n), "bye": np.zeros(n), "final": np.zeros(n), "title": np.zeros(n)}
    if cfg["n_po"]:
        rounds = cfg["rounds"]
        strength = []
        for grp in cfg["round_periods"]:
            psd = horizon_sd((min(grp) if grp else cfg["reg"] + 1) - current)
            agg = {}
            for tid in ids:
                parts = [proj[(tid, p)] for p in grp if (tid, p) in proj]
                if not parts:
                    parts = [_period(rosters[tid], sps_of(p), games, starters, points_of) for p in grp] or \
                        [_period(rosters[tid], [], games, starters, points_of)]
                tot = parts[0]
                for x in parts[1:]:
                    tot = _add(tot, x)
                tot = {**tot, "var": {k: v + (psd * tot["tot"][k]) ** 2 for k, v in tot["var"].items()},
                       "pts_var": tot["pts_var"] + (psd * tot["pts"]) ** 2}
                agg[tid] = tot
            strength.append(agg)
        while len(strength) < rounds:
            strength.append(strength[-1] if strength else {tid: _period(rosters[tid], [], games, starters, points_of) for tid in ids})
        win = np.zeros((rounds, n, n))
        tie = np.zeros((rounds, n, n))
        for r in range(rounds):
            for i, ti in enumerate(ids):
                for j, tj in enumerate(ids):
                    if i < j:
                        pw, pt = _h2h_prob(cats, strength[r][ti], strength[r][tj], points)
                        win[r, i, j], tie[r, i, j] = pw, pt
                        win[r, j, i], tie[r, j, i] = max(0.0, 1 - pw - pt), pt
        size = 2 ** rounds
        slots_order = _bracket(size)
        u = rng.random((S, rounds, size))
        n_po = cfg["n_po"]
        for s in range(S):
            seeds = order[s, :n_po]                  # seeds[k] = (k+1). seed takim indeksi
            po["playoffs"][seeds] += 1
            alive = [(sd, seeds[sd - 1]) if sd <= n_po else None for sd in slots_order]
            for r in range(rounds):
                if r == 0:
                    for x in alive:
                        if x is not None and x[0] <= cfg["byes"]:
                            po["bye"][x[1]] += 1
                elif cfg["reseed"]:
                    alive = sorted((x for x in alive if x), key=lambda x: x[0])
                    alive = [y for k in range(len(alive) // 2) for y in (alive[k], alive[-1 - k])]
                nxt = []
                for g in range(0, len(alive), 2):
                    x, y = alive[g], alive[g + 1] if g + 1 < len(alive) else None
                    if x is None or y is None:
                        nxt.append(x or y)
                        continue
                    hi_, lo_ = (x, y) if x[0] < y[0] else (y, x)      # ust seed beraberlikte gecer
                    p_hi = win[r, hi_[1], lo_[1]] + tie[r, hi_[1], lo_[1]]
                    nxt.append(hi_ if u[s, r, g // 2] < p_hi else lo_)
                if r == rounds - 1:
                    for x in alive:
                        if x is not None:
                            po["final"][x[1]] += 1
                alive = nxt
            if alive and alive[0] is not None:
                po["title"][alive[0][1]] += 1
        for k in po:
            po[k] = po[k] / S

    by_id = {t["id"]: t for t in teams}
    rows = []
    for tid in ids:
        i = idx[tid]
        t = by_id[tid]
        rows.append({
            "id": tid, "name": _team_name(t), "abbrev": t.get("abbrev"), "logo": t.get("logo"),
            "now": [int(x) for x in rec[:, i]],
            "proj": [round(float(W[:, i].mean()), 1), round(float(L[:, i].mean()), 1), round(float(T[:, i].mean()), 1)],
            "pct": round(float(pct[:, i].mean()), 3), "avg_rank": round(float(rank[:, i].mean()) + 1, 1),
            "dist": [round(float(x), 4) for x in dist[i]],
            "first": float(dist[i][0]), "top3": float(dist[i][:3].sum()), "last": float(dist[i][-1]),
            "playoffs": float(po["playoffs"][i]), "bye": float(po["bye"][i]),
            "final": float(po["final"][i]), "title": float(po["title"][i]),
            "pf": round(float(PF[:, i].mean()), 1) if points else None,
            "missing": missing[tid],
        })
    if cfg["n_po"]:
        rows.sort(key=lambda r: (-r["playoffs"], -r["title"], r["avg_rank"]))
    else:
        rows.sort(key=lambda r: r["avg_rank"])
    return {
        "mode": mode, "scoring": stype, "points": points, "cats": cats, "n_cats": len(cats),
        "teams": rows, "matchups": matchups, "n": n, "n_po": cfg["n_po"], "rounds": cfg["rounds"],
        "byes": cfg["byes"], "reseed": cfg["reseed"], "seed_rule": cfg["seed_rule"],
        "divisions": cfg["divisions"], "reg": cfg["reg"], "current": current,
        "left": max(0, cfg["reg"] - current + 1), "sims": S, "done": not matchups,
        "season": int(season), "at": now,
    }


@cache_data(ttl=900, show_spinner=False, copy_result=False)
def outlook(league_id, season, mode="injuries"):
    """Simulasyon sonucu, 15 dakika on bellekte (iki mod ayri)."""
    mode = "injuries" if mode == "injuries" else "healthy"
    return _simulate(int(league_id), int(season), mode)


def view(league_id, season, team=None, mode="injuries"):
    """Sablona giden paket: secili mod + diger modla fark + benim takimimin yolu."""
    res = outlook(int(league_id), int(season), mode)
    other = None
    try:
        other = outlook(int(league_id), int(season), "healthy" if mode == "injuries" else "injuries")
    except Exception as exc:
        print(f"outlook other mode failed: {exc}")
    other_by = {r["id"]: r for r in (other or {}).get("teams") or []}
    metric = "playoffs" if res["n_po"] else "avg_rank"
    names = {r["id"]: r["name"] for r in res["teams"]}
    rows = []
    for r in res["teams"]:
        o = other_by.get(r["id"])
        # alt: ayni deger diger modda ("dahil" modunda: herkes saglikli olsaydi)
        rows.append({**r, "alt": o[metric] if o is not None else None,
                     "mine": team is not None and str(r["id"]) == str(team)})
    me = next((r for r in rows if r["mine"]), None)
    path = []
    if me:
        for m in res["matchups"]:
            if me["id"] not in (m["home"], m["away"]):
                continue
            home = m["home"] == me["id"]
            path.append({"period": m["period"], "opp": names.get(m["away"] if home else m["home"]),
                         "win": m["p_home"] if home else m["p_away"], "lose": m["p_away"] if home else m["p_home"],
                         "exp": m["exp_home"] if home else m["exp_away"],
                         "exp_opp": m["exp_away"] if home else m["exp_home"], "live": m["live"]})
        path.sort(key=lambda x: x["period"])
    return {**res, "teams": rows, "me": me, "path": path[:6], "metric": metric}


def summary(league_id, season, team):
    """Pano karti icin kisa ozet (ESPN, takim secili)."""
    res = outlook(int(league_id), int(season), "injuries")
    me = next((r for r in res["teams"] if str(r["id"]) == str(team)), None)
    if not me:
        return None
    if res["n_po"]:
        return {"kind": "playoffs", "value": me["playoffs"], "title": me["title"], "n_po": res["n_po"], "done": res["done"]}
    return {"kind": "finish", "value": me["avg_rank"], "first": me["first"], "n": res["n"], "done": res["done"]}
