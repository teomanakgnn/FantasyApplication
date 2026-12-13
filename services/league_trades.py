"""
My League 'Trades' (ESPN): ligde yapilan takaslar, takastan bu yana kim kazandi.

Takaslar:
  1. Lig etkinlik akisi (kona_league_communication, mesaj turu 244 = takas): tek istekte
     sezonun butun takaslari; her oyuncu icin from (veren) ve to (alan) takim.
  2. Akis bos donerse gun gun islem kaydi (mTransactions2, TRADE_ACCEPT / TRADE_UPHOLD).

Deger: takas gununden SONRAKI maclarin kutu skorlari (oyuncu ESPN kimligiyle eslesir).
  - Kategori ligi: ligin oynadigi kategorilerde, bu sezonun draft edilebilir havuzuna
    (12 x 13) gore mac basi z-skoru toplami; havuzun son oyuncusu (replacement) 0 kabul
    edilir. Deger = mac basi deger x oynanan mac: sakat oturan oyuncu deger uretmez.
  - Puan ligi: ligin kendi puan ayarlariyla fantasy puani toplami.
  Takim icin: aldigi oyuncularin urettigi - verdigi oyuncularin (yeni takimlarinda) urettigi.
  Takasin kazanani en yuksek nete sahip takim; liste en tek tarafli takastan basliyor.
"""
import concurrent.futures as cf
import json
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from services.cache import cache_data
from services.espn_league import BASE, _team_name
from services.league_insights import _get, league_data

ET = ZoneInfo("America/New_York")
MSG_TRADE = 244
TX_TYPES = ["TRADE_ACCEPT", "TRADE_UPHOLD"]
POOL = 12 * 13
# ESPN kategori etiketi -> bizim kategori
CAT_MAP = {"FG%": "FG%", "FT%": "FT%", "3PTM": "3PM", "PTS": "PTS", "REB": "REB", "AST": "AST", "ST": "STL",
           "BLK": "BLK", "TO": "TO"}
COUNTING = {"3PM": "tpm", "PTS": "pts", "REB": "reb", "AST": "ast", "STL": "stl", "BLK": "blk"}
# ESPN puan ayari statId -> kutu skoru alani
POINT_STATS = {0: "pts", 1: "blk", 2: "stl", 3: "ast", 6: "reb", 11: "to", 13: "fgm", 14: "fga", 15: "ftm",
               16: "fta", 17: "tpm"}
BOX = {"pts": "PTS", "reb": "REB", "ast": "AST", "stl": "STL", "blk": "BLK", "to": "TO", "fgm": "FGM",
       "fga": "FGA", "ftm": "FTM", "fta": "FTA", "tpm": "3Pts"}


# ==================== TAKASLAR ====================

def _day(ms):
    """ESPN zaman damgasi (ms, UTC) -> ABD Dogu tarihi (mac gunleri bu tarihle)."""
    return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc).astimezone(ET).date()


def _from_feed(league_id, season):
    url = BASE.format(season=int(season), league_id=int(league_id)) + "/communication/"
    out, offset = [], 0
    while offset < 1000:
        filt = {"topics": {"filterType": {"value": ["ACTIVITY_TRANSACTIONS"]}, "limit": 200,
                           "limitPerMessageSet": {"value": 50}, "offset": offset,
                           "sortMessageDate": {"sortPriority": 1, "sortAsc": False},
                           "sortFor": {"sortPriority": 2, "sortAsc": False},
                           "filterIncludeMessageTypeIds": {"value": [MSG_TRADE]}}}
        import requests
        from services.espn_league import _cookies
        r = requests.get(url, params={"view": "kona_league_communication"}, cookies=_cookies(),
                         headers={"x-fantasy-filter": json.dumps(filt)}, timeout=20)
        if r.status_code != 200:
            break
        topics = r.json().get("topics") or []
        for t in topics:
            moves = []
            for m in t.get("messages") or []:
                if m.get("messageTypeId") != MSG_TRADE or m.get("targetId") is None:
                    continue
                moves.append({"pid": str(m["targetId"]), "from": m.get("from"), "to": m.get("to")})
            if moves and t.get("date"):
                out.append({"ms": int(t["date"]), "moves": moves})
        if len(topics) < 200:
            break
        offset += 200
    return out


def _from_transactions(league_id, season, last_period):
    def one(period):
        filt = {"transactions": {"filterType": {"value": TX_TYPES}}}
        url_views = ("mTransactions2",)
        try:
            import requests
            from services.espn_league import _cookies
            url = BASE.format(season=int(season), league_id=int(league_id))
            r = requests.get(url, params=[("view", v) for v in url_views] + [("scoringPeriodId", period)],
                             cookies=_cookies(), headers={"x-fantasy-filter": json.dumps(filt)}, timeout=20)
            return (r.json().get("transactions") or []) if r.status_code == 200 else []
        except Exception:
            return []

    out = []
    with cf.ThreadPoolExecutor(8) as ex:
        for txs in ex.map(one, range(1, int(last_period) + 1)):
            for tx in txs:
                if tx.get("status") != "EXECUTED" or tx.get("type") not in TX_TYPES:
                    continue
                moves = [{"pid": str(i["playerId"]), "from": i.get("fromTeamId"), "to": i.get("toTeamId")}
                         for i in tx.get("items") or [] if i.get("type") == "TRADE" and i.get("playerId") is not None]
                ms = tx.get("processDate") or tx.get("proposedDate")
                if moves and ms:
                    out.append({"ms": int(ms), "moves": moves})
    return out


def _period_txs(league_id, season, period, types):
    import requests
    from services.espn_league import _cookies
    url = BASE.format(season=int(season), league_id=int(league_id))
    try:
        r = requests.get(url, params=[("view", "mTransactions2"), ("scoringPeriodId", period)], cookies=_cookies(),
                         headers={"x-fantasy-filter": json.dumps({"transactions": {"filterType": {"value": types}}})},
                         timeout=20)
        return (r.json().get("transactions") or []) if r.status_code == 200 else []
    except Exception:
        return []


@cache_data(ttl=6 * 3600, show_spinner=False, copy_result=False)
def _past_period_txs(league_id, season, period):
    """Biten gunlerin islemleri degismez: uzun on bellek."""
    return _period_txs(league_id, season, period, HISTORY_TYPES)


HISTORY_TYPES = ["FREEAGENT", "WAIVER", "ROSTER", "TRADE_ACCEPT", "TRADE_UPHOLD", "TRADE_VETO"]
SLACK = 5_000        # ms: takas kaydi ile kadrodaki gelis zamani arasindaki fark (onaydan ~40 ms sonra)
REVIEW = 7 * 86_400_000   # ms: kabul edilen takasin en gec gerceklesmesi (inceleme / oylama suresi)


def _from_history(league_id, season, data):
    """
    ESPN gerceklesen takaslarin oyuncu listesini vermiyor (kabul / onay kayitlarinda 'items' bos, bagli
    teklif kaydi API'de yok). Bu yuzden oyuncularin sezon boyu sahiplik gecmisi kurulur: draft, tarihli
    alim / birakmalar, gunluk kadro dizilisleri ve bugunku kadro (takasla gelenlerde gelis zamani).
    Bir oyuncu alim ya da birakma olmadan X takimindan Y takimina gecmisse, o aralikta gerceklesen X-Y
    takasiyla gitmistir.

    Aday takaslar kabul edilen tekliflerdir (TRADE_ACCEPT: kabul eden takim ve zaman). Lig yoneticisi
    onayli liglerde onay kaydi gerceklesme anidir; uye oylamali liglerde onay / veto kayitlari tek tek
    oylardir, gerceklesme kabulden birkac gun sonradir. Kesin anlar kadrodaki gelis zamanlarindan gelir.
    Veto edilen takasta oyuncu el degistirmez, liste disi kalir.
    """
    import requests
    from services.espn_league import _cookies
    last = int((data.get("status") or {}).get("latestScoringPeriod") or data.get("scoringPeriodId") or 0)
    if not last:
        return []
    url = BASE.format(season=int(season), league_id=int(league_id))
    r = requests.get(url, params=[("view", "mDraftDetail")], cookies=_cookies(), timeout=20)
    picks = ((r.json().get("draftDetail") or {}).get("picks") or []) if r.status_code == 200 else []

    def fetch(p):
        return _past_period_txs(league_id, season, p) if p < last - 1 else _period_txs(league_id, season, p, HISTORY_TYPES)
    with cf.ThreadPoolExecutor(8) as ex:
        txs = [t for chunk in ex.map(fetch, range(1, last + 1)) for t in chunk]

    def when(x):
        return int(x.get("processDate") or x.get("proposedDate") or 0)

    # ---- aday takaslar
    groups = {}
    for t in txs:
        if t.get("type", "").startswith("TRADE") and (t.get("relatedTransactionId") or t.get("id")):
            groups.setdefault(t.get("relatedTransactionId") or t["id"], []).append(t)
    trades = []
    for rel, recs in groups.items():
        acc = [x for x in recs if x["type"] == "TRADE_ACCEPT" and x.get("status") != "CANCELED"]
        given = [{"pid": str(i["playerId"]), "from": i.get("fromTeamId"), "to": i.get("toTeamId")}
                 for x in recs if x.get("status") == "EXECUTED"
                 for i in x.get("items") or [] if i.get("type") == "TRADE" and i.get("playerId") is not None]
        if not acc and not given:
            continue
        vetoes = [x for x in recs if x["type"] == "TRADE_VETO" and x.get("status") == "EXECUTED"]
        upholds = [x for x in recs if x["type"] == "TRADE_UPHOLD" and x.get("status") == "EXECUTED"]
        if any(x.get("isLeagueManager") for x in vetoes) and not given:
            continue                         # lig yoneticisi veto etti
        ta = min(when(x) for x in (acc or recs))
        teams = {x.get("teamId") for x in acc if x.get("teamId")}
        if len(upholds) == 1 and not vetoes and upholds[0].get("teamId"):
            # Tek onay, oy yok: yonetici onayi; kayit teklifi yapan takimla duser (takasin oteki tarafi)
            teams.add(upholds[0]["teamId"])
        teams |= {m[k] for m in given for k in ("from", "to") if m.get(k)}
        exact = None
        if given:
            exact = max(when(x) for x in recs if x.get("status") == "EXECUTED")
        else:
            # Lig yoneticisinin onayi takasi aninda gerceklestirir
            lm = [x for x in recs if x["type"] == "TRADE_UPHOLD" and x.get("status") == "EXECUTED" and x.get("isLeagueManager")]
            if lm and not any(x["type"] == "TRADE_VETO" and x.get("isLeagueManager") for x in recs):
                exact = max(when(x) for x in lm)
        trades.append({"id": rel, "ta": ta, "ms": exact, "teams": teams, "moves": given, "given": bool(given), "seen": []})

    # ---- sahiplik dayanaklari: (zaman, takim ya da None, tur)
    anchors = {}

    def add(pid, ms, team, kind):
        anchors.setdefault(str(pid), []).append((int(ms), team, kind))
    for p in picks:
        if p.get("playerId") and p.get("teamId"):
            add(p["playerId"], 0, p["teamId"], "draft")
    for t in txs:
        if t.get("status") != "EXECUTED" or t.get("type") not in ("FREEAGENT", "WAIVER", "ROSTER"):
            continue
        ms = when(t)
        for it in t.get("items") or []:
            if it.get("type") == "LINEUP" and t.get("teamId") and it.get("playerId") is not None:
                # Kadro dizilisi: oyuncu o an bu takimda (ara duraklari ve geri donusleri gosterir)
                add(it["playerId"], ms, t["teamId"], "lineup")
            elif it.get("type") == "ADD" and it.get("toTeamId"):
                add(it["playerId"], ms, it["toTeamId"], "add")
            elif it.get("type") == "DROP" and it.get("fromTeamId"):
                add(it["playerId"], ms - 1, it["fromTeamId"], "held")
                add(it["playerId"], ms, None, "drop")

    # ---- kesin gerceklesme anlari: kadroda takasla gelenlerin gelis zamani
    clusters = []
    now = max([t["ta"] for t in trades] + [0]) + 10 ** 10
    for team in data.get("teams") or []:
        for e in (team.get("roster") or {}).get("entries") or []:
            pid = e.get("playerId") or ((e.get("playerPoolEntry") or {}).get("player") or {}).get("id")
            if not pid:
                continue
            if e.get("acquisitionType") == "TRADE" and e.get("acquisitionDate"):
                ms = int(e["acquisitionDate"])
                add(pid, ms, team["id"], "traded_in")
                c = next((c for c in clusters if abs(c["ms"] - ms) <= SLACK), None)
                if c is None:
                    clusters.append({"ms": ms, "recv": {team["id"]}})
                else:
                    c["recv"].add(team["id"])
            add(pid, now, team["id"], "now")
    for c in sorted(clusters, key=lambda c: c["ms"]):
        t = next((t for t in trades if t["ms"] is not None and abs(t["ms"] - c["ms"]) <= SLACK), None)
        if t is None:
            cand = [t for t in trades if t["ms"] is None and t["ta"] - SLACK <= c["ms"] <= t["ta"] + REVIEW]
            near = [t for t in cand if t["teams"] & c["recv"]]
            pool = near or (cand if len(cand) == 1 else [])
            t = max(pool, key=lambda t: t["ta"]) if pool else None
        if t is None:
            t = {"id": f"c{c['ms']}", "ta": c["ms"], "ms": None, "teams": set(), "moves": [], "given": False, "seen": []}
            trades.append(t)
        t["ms"] = c["ms"]
        t["teams"] |= c["recv"]

    def window(t):
        return (t["ms"] - SLACK, t["ms"] + SLACK) if t["ms"] is not None else (t["ta"] - SLACK, t["ta"] + REVIEW)

    def key(t):
        return t["ms"] if t["ms"] is not None else t["ta"]
    by_time = sorted(trades, key=key)

    def at(ms):
        near = [t for t in by_time if t["ms"] is not None and abs(t["ms"] - ms) <= SLACK]
        return min(near, key=lambda t: abs(t["ms"] - ms)) if near else None

    def route(a, b, lo, hi, max_hops=3):
        """lo-hi arasinda a'dan b'ye takas zinciri. En kisa yol tek ise o; degilse None (belirsiz)."""
        span = [t for t in by_time if window(t)[1] > lo and window(t)[0] <= hi]

        def walk(cur, i, hops):
            for j in range(i, len(span)):
                t = span[j]
                if cur not in t["teams"]:
                    continue
                for nxt in t["teams"] - {cur}:
                    if nxt == b:
                        yield [(t, cur, nxt)]
                    elif hops > 1:
                        for rest in walk(nxt, j + 1, hops - 1):
                            yield [(t, cur, nxt)] + rest
        for hops in range(1, max_hops + 1):
            found = {tuple((id(t), f, to) for t, f, to in p): p for p in walk(a, 0, hops) if len(p) == hops}
            if len(found) == 1:
                return next(iter(found.values()))
            if found:
                return None
        # Takasin bir tarafi bilinmiyorsa: tek aday varsa eksik takimi tamamla
        part = [t for t in span if len(t["teams"]) < 2 and t["teams"] & {a, b}]
        if len(part) == 1:
            part[0]["teams"] |= {a, b}
            return [(part[0], a, b)]
        return None

    def record(path, pid, t1, t2):
        for t, f, to in path or []:
            if not t.get("given") and not any(m["pid"] == pid for m in t["moves"]):
                t["moves"].append({"pid": pid, "from": f, "to": to})
                t["seen"].append((t1, t2))

    for pid, an in anchors.items():
        an.sort(key=lambda a: a[0])
        for (t1, x, _), (t2, y, kind) in zip(an, an[1:]):
            if x is None or y is None or x == y:
                continue
            if kind == "traded_in":
                # Son gecis kesin: kadrodaki gelis zamanindaki takas
                t = at(t2)
                if not t:
                    continue
                m = next((m for m in t["moves"] if m["pid"] == pid), None) if t.get("given") else None
                if m:
                    frm = m["from"]
                else:
                    others = t["teams"] - {y}
                    # Oteki taraf bilinmiyorsa oyuncunun bir onceki takimi
                    frm = x if (x in t["teams"] or not others) else (next(iter(others)) if len(others) == 1 else None)
                    if frm is None:
                        continue
                    t["teams"].add(frm)
                    record([(t, frm, y)], pid, t1, t2)
                if frm != x:
                    record(route(x, frm, t1, t["ms"] - 1), pid, t1, t["ms"])
            else:
                record(route(x, y, t1, t2), pid, t1, t2)

    out = []
    for t in by_time:
        if not t["moves"]:
            continue                 # veto edilen ya da hic oyuncu el degistirmeyen teklif
        ms = t["ms"]
        if ms is None:
            # Kesin an bilinmiyor: oyuncularin eski takimda son gorulmesinden sonra, kabulden once degil
            ms = max([t["ta"]] + [s for s, _ in t["seen"]])
        out.append({"ms": ms, "moves": t["moves"], "confirmed": True})
    return out


def _normalize(raw, team_ids):
    """Eksik 'to' / 'from' alanlarini tamamla, ayni takasi bir kez say, eskiden yeniye sirala."""
    seen, out = {}, []
    for t in raw:
        moves = [dict(m) for m in t["moves"]]
        teams = {m[k] for m in moves for k in ("from", "to") if m.get(k) in team_ids}
        for m in moves:
            if m.get("to") not in team_ids and m.get("from") in team_ids and len(teams) == 2:
                m["to"] = next(x for x in teams if x != m["from"])
            if m.get("from") not in team_ids and m.get("to") in team_ids and len(teams) == 2:
                m["from"] = next(x for x in teams if x != m["to"])
        moves = [m for m in moves if m.get("from") in team_ids and m.get("to") in team_ids and m["from"] != m["to"]]
        if not moves or (len({m["to"] for m in moves}) < 2 and not t.get("confirmed")):
            continue                       # tek yonlu: takas degil (ya da veri eksik)
        key = frozenset((m["pid"], m["from"], m["to"]) for m in moves)
        if key in seen and seen[key]["ms"] >= t["ms"]:
            continue
        seen[key] = {"ms": t["ms"], "moves": moves}
    out = sorted(seen.values(), key=lambda t: t["ms"])
    return out


@cache_data(ttl=900, show_spinner=False, copy_result=False)
def league_trades(league_id, season):
    data, season, _ = league_data(int(league_id), season)
    team_ids = {t.get("id") for t in data.get("teams") or []}
    raw = []
    try:
        raw = _from_history(league_id, season, data)
    except Exception as exc:
        print(f"trade history failed: {exc}")
    if not raw:
        try:
            raw = _from_feed(league_id, season)
        except Exception as exc:
            print(f"trade feed failed: {exc}")
    if not raw:
        last = (data.get("status") or {}).get("latestScoringPeriod") or data.get("scoringPeriodId") or 0
        if last:
            raw = _from_transactions(league_id, season, last)
    return _normalize(raw, team_ids)


# ==================== DEGER ====================

def _box_since(start):
    """start gununden bugune (ABD) kutu skorlari: ESPN kimligi -> mac satirlari."""
    from services.nba_pages import today_et
    from web import stats
    end = today_et()
    if start > end:
        return {}
    rows = stats._period_games(start, end)
    out = {}
    for r in rows or []:
        pid = r.get("ID")
        if not pid:
            continue
        mins = stats.parse_minutes(r.get("MIN")) if r.get("MIN") is not None else 0
        if not mins:
            continue
        g = {"date": r["DATE"], "name": r.get("PLAYER") or ""}
        for k, c in BOX.items():
            try:
                g[k] = float(r.get(c) or 0)
            except (TypeError, ValueError):
                g[k] = 0.0
        out.setdefault(str(pid), []).append(g)
    return out


def _pool_params(cats):
    """Bu sezonun draft edilebilir havuzu: kategori basi ortalama / sapma ve replacement degeri."""
    from services import trade_values as tv
    df = tv._raw("season")
    if df is None or df.empty:
        return None
    df = df[df["gp"] >= 3] if (df["gp"] >= 3).sum() > POOL else df
    rough = df["pts"] + 1.2 * df["reb"] + 1.5 * df["ast"] + 3 * df["stl"] + 3 * df["blk"] - df["to"]
    pool = df.loc[rough.sort_values(ascending=False).index[:POOL]]
    p = {}
    for cat, k in COUNTING.items():
        p[cat] = (pool[k].mean(), pool[k].std(ddof=0) or 1.0)
    p["TO"] = (pool["to"].mean(), pool["to"].std(ddof=0) or 1.0)
    for cat, m, a in (("FG%", "fgm", "fga"), ("FT%", "ftm", "fta")):
        rate = pool[m].sum() / pool[a].sum() if pool[a].sum() else 0.0
        imp = (np.where(pool[a] > 0, pool[m] / pool[a].replace(0, np.nan), rate) - rate) * pool[a]
        imp = pd.Series(imp).fillna(0.0)
        p[cat] = (rate, imp.mean(), imp.std(ddof=0) or 1.0)
    # Replacement: havuzun biraz altindaki oyuncu (rotasyonda oynayan yedek de deger uretsin)
    totals = sorted((_z_total(r, cats, p) for _, r in df.iterrows()), reverse=True)
    p["repl"] = totals[min(len(totals) - 1, int(POOL * 1.5))] if totals else 0.0
    return p


def _z_total(avg, cats, p):
    z = 0.0
    for cat in cats:
        if cat in COUNTING:
            mu, sd = p[cat]
            z += (avg[COUNTING[cat]] - mu) / sd
        elif cat == "TO":
            mu, sd = p["TO"]
            z -= (avg["to"] - mu) / sd
        elif cat in ("FG%", "FT%"):
            m, a = ("fgm", "fga") if cat == "FG%" else ("ftm", "fta")
            rate, mu, sd = p[cat]
            imp = ((avg[m] / avg[a]) - rate) * avg[a] if avg[a] else 0.0
            z += (imp - mu) / sd
    return z


def _league_scoring(data):
    """('points', {kutu alani: puan}) ya da ('cats', [kategoriler])."""
    sc = (data.get("settings") or {}).get("scoringSettings") or {}
    items = sc.get("scoringItems") or []
    if "POINTS" in str(sc.get("scoringType") or "").upper():
        pts = {}
        for it in items:
            k = POINT_STATS.get(it.get("statId"))
            if k:
                pts[k] = float(it.get("points") or 0)
        return "points", pts or {"pts": 1, "reb": 1.2, "ast": 1.5, "stl": 3, "blk": 3, "to": -1}
    from services.espn_league import STAT_IDS
    cats = [CAT_MAP[STAT_IDS[it.get("statId")]] for it in items if STAT_IDS.get(it.get("statId")) in CAT_MAP]
    return "cats", cats or list(CAT_MAP.values())


def _player_line(games, mode, rule, params):
    """Takastan sonraki maclar -> mac sayisi, mac basi deger, toplam, kisa istatistik satiri."""
    n = len(games)
    if not n:
        return {"games": 0, "per_game": 0.0, "total": 0.0, "line": ""}
    avg = {k: sum(g[k] for g in games) / n for k in BOX}
    if mode == "points":
        per = sum(avg[k] * w for k, w in rule.items())
    else:
        per = max(0.0, _z_total(avg, rule, params) - params["repl"])
    line = f"{avg['pts']:.1f} pts, {avg['reb']:.1f} reb, {avg['ast']:.1f} ast"
    return {"games": n, "per_game": round(float(per), 2), "total": round(float(per) * n, 1), "line": line}


def evaluate(league_id, season=None):
    data, season, _ = league_data(int(league_id), season)
    teams = {t.get("id"): _team_name(t) for t in data.get("teams") or []}
    trades = league_trades(int(league_id), season)
    mode, rule = _league_scoring(data)
    base = {"mode": mode, "season": season, "trades": [], "teams": []}
    if not trades:
        return base
    names = {}
    for t in data.get("teams") or []:
        for e in (t.get("roster") or {}).get("entries") or []:
            pl = (e.get("playerPoolEntry") or {}).get("player") or {}
            if pl.get("id") is not None:
                names[str(pl["id"])] = pl.get("fullName") or ""
    first = min(_day(t["ms"]) for t in trades) + timedelta(days=1)
    box = _box_since(first)
    for pid, gs in box.items():
        names.setdefault(pid, gs[0]["name"])
    if any(m["pid"] not in names for t in trades for m in t["moves"]):
        try:
            from services import trade_values as tv
            board, _ = tv._board_info()
            for _, r in board.iterrows():
                pid = r.get("ESPN_ID")
                if pid == pid and pid:
                    names.setdefault(str(int(pid)), r["PLAYER"])
        except Exception as exc:
            print(f"trade names fallback failed: {exc}")
    params = _pool_params(rule) if mode == "cats" else None
    if mode == "cats" and params is None:
        return base
    today = date.today()
    record = {tid: {"id": tid, "name": teams[tid], "net": 0.0, "won": 0, "lost": 0, "trades": 0} for tid in teams}
    out = []
    for t in trades:
        day = _day(t["ms"])
        sides = {}
        for m in t["moves"]:
            # Takas gununden bugune oyuncunun oynadigi tum maclar (sonra baska takima gitse de)
            games = [g for g in box.get(m["pid"], []) if g["date"] > day]
            line = _player_line(games, mode, rule, params)
            p = {"id": m["pid"], "name": names.get(m["pid"]) or f"Player {m['pid']}", **line}
            sides.setdefault(m["to"], {"got": [], "gave": []})["got"].append(p)
            sides.setdefault(m["from"], {"got": [], "gave": []})["gave"].append(p)
        rows = []
        for tid, s in sides.items():
            got = round(sum(p["total"] for p in s["got"]), 1)
            gave = round(sum(p["total"] for p in s["gave"]), 1)
            rows.append({"id": tid, "name": teams.get(tid, f"Team {tid}"), "got": sorted(s["got"], key=lambda p: -p["total"]),
                         "gave": s["gave"], "got_total": got, "gave_total": gave, "net": round(got - gave, 1)})
        rows.sort(key=lambda r: -r["net"])
        played = sum(p["games"] for r in rows for p in r["got"])
        margin = rows[0]["net"] if rows else 0.0
        decided = played > 0 and margin > 0
        for r in rows:
            rec = record.get(r["id"])
            if rec is None:
                continue
            rec["trades"] += 1
            rec["net"] = round(rec["net"] + r["net"], 1)
            if decided and r is rows[0]:
                rec["won"] += 1
            elif decided and r["net"] < 0:
                rec["lost"] += 1
        out.append({"date": day, "days": (today - day).days, "teams": rows, "margin": margin, "games": played,
                    "decided": decided, "winner": rows[0]["id"] if decided else None})
    out.sort(key=lambda t: (-t["margin"], -t["games"]))
    base["trades"] = out
    base["teams"] = sorted((r for r in record.values() if r["trades"]), key=lambda r: (-r["net"], -r["won"], r["name"]))
    return base
