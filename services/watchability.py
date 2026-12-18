"""
Izlemeye deger mi? Biten maca skoru soylemeden 1-10 puan.

ESPN mac ozetindeki kazanma olasiligi akisindan:
  - heyecan: olasiligin mac boyunca toplam salinimi
  - son dakikalar: son 5 dakikada (ve uzatmada) mac ne kadar belirsizdi
  - geri donus: kazananin dustugu en dusuk kazanma olasiligi
  - uzatma ve buyuk bireysel gece (40+ sayi, triple-double) artisi
Tek mac icin tek ozet sorgusu; biten maclar bir hafta saklanir.
"""
from concurrent.futures import ThreadPoolExecutor, wait

from services.cache import cache_data
from services.espn_api import SUMMARY_URL
from services.nba_season import espn_get


def _clock_secs(txt):
    try:
        if ":" in txt:
            m, s = txt.split(":")
            return int(m) * 60 + float(s)
        return float(txt)
    except (TypeError, ValueError):
        return None


def _late_play_ids(plays):
    """Son 5 dakika (4. ceyrek) ve butun uzatmalarin oyun kimlikleri."""
    late = set()
    for p in plays:
        per = (p.get("period") or {}).get("number") or 0
        secs = _clock_secs((p.get("clock") or {}).get("displayValue"))
        if per > 4 or (per == 4 and secs is not None and secs <= 300):
            late.add(p.get("id"))
    return late


def _star_bonus(box):
    """40+ sayi ya da triple-double: (puan artisi, aciklama)."""
    best = 0.0
    for team in (box or {}).get("players") or []:
        for st in team.get("statistics") or []:
            keys = st.get("keys") or []
            for a in st.get("athletes") or []:
                s = dict(zip(keys, a.get("stats") or []))
                try:
                    pts = int(s.get("points") or 0)
                    doubles = sum(1 for k in ("points", "rebounds", "assists", "steals", "blocks") if int(s.get(k) or 0) >= 10)
                except ValueError:
                    continue
                if pts >= 50:
                    best = max(best, 1.5)
                elif pts >= 40:
                    best = max(best, 0.8)
                if doubles >= 3:
                    best = max(best, 0.8)
    return best


def rate_summary(d):
    """Ozet sozlugunden puan (1.0-10.0) ve gerekce etiketleri. Mac bitmediyse None
    (saklanmaz, sonra tekrar denenir); olasilik verisi yoksa score None."""
    comp = ((d.get("header") or {}).get("competitions") or [{}])[0]
    if ((comp.get("status") or {}).get("type") or {}).get("state") != "post":
        return None
    wp = [w.get("homeWinPercentage") for w in d.get("winprobability") or [] if w.get("homeWinPercentage") is not None]
    if len(wp) < 50:
        return {"score": None, "tags": []}        # olasilik verisi yok: puansiz (bu da saklanir)
    side = {c.get("homeAway"): c for c in comp.get("competitors") or []}
    home_won = bool((side.get("home") or {}).get("winner"))
    swing = sum(abs(b - a) for a, b in zip(wp, wp[1:]))
    late_ids = _late_play_ids(d.get("plays") or [])
    late = [w.get("homeWinPercentage") for w in d.get("winprobability") or []
            if w.get("playId") in late_ids and w.get("homeWinPercentage") is not None]
    # Son dakikalardaki belirsizlik: 0 (cok once bitti) .. 1 (yazi-tura)
    tension = (sum(2 * min(p, 1 - p) for p in late) / len(late)) if late else 0.0
    winner_low = min(wp) if home_won else min(1 - p for p in wp)
    periods = max(len((comp.get("competitors") or [{}])[0].get("linescores") or []), 4)
    ot = periods - 4

    # Katsayilar 160 macta ayarlandi: medyan ~5, maclarin ucte biri 7+
    swing_n = min(max((swing - 1.5) / 12.0, 0.0), 1.0)
    score = 1.8 + 4.2 * swing_n ** 0.8 + 3.5 * min(tension / 0.6, 1.0) ** 0.7
    tags = []
    if winner_low < 0.05:
        score += 1.0
        tags.append("comeback")
    elif winner_low < 0.12:
        score += 0.5
        tags.append("comeback")
    if ot:
        score += 1.0 + 0.5 * (ot - 1)
        tags.append("overtime")
    star = _star_bonus(d.get("boxscore"))
    if star:
        score += 0.6 * star
        tags.append("big night")
    if tension >= 0.4:
        tags.append("tight finish")
    score = max(1.0, min(10.0, score))
    return {"score": round(score, 1), "tags": tags}


@cache_data(ttl=7 * 24 * 3600, show_spinner=False, skip_empty=True, max_entries=2000)
def _final_rating(game_id):
    d = espn_get(f"{SUMMARY_URL}?event={game_id}", timeout=10).json()
    return rate_summary(d)


def rating(game_id):
    """Biten mac icin {"score", "tags", "label"}; alinamazsa None (sayfa onsuz da calisir)."""
    try:
        r = _final_rating(str(game_id))
        if r and r.get("score") is not None:
            return dict(r, label=label(r["score"]))
        return None
    except Exception:
        return None


def label(score):
    if score >= 9:
        return "Must watch"
    if score >= 7:
        return "Worth it"
    if score >= 5:
        return "Decent"
    if score >= 3.5:
        return "Skippable"
    return "Skip it"


_POOL = ThreadPoolExecutor(max_workers=6, thread_name_prefix="watch")


def ratings(game_ids, timeout=2.5):
    """Birden cok mac: en fazla `timeout` saniye beklenir. Yetismeyenler arka planda
    hesaplanmaya devam eder (onbellege girer), bu istekte None doner."""
    futs = {gid: _POOL.submit(rating, gid) for gid in game_ids}
    wait(list(futs.values()), timeout=timeout)
    return {gid: (f.result() if f.done() else None) for gid, f in futs.items()}


def warm(days):
    """Arka plan: verilen gunlerin biten maclarini puanla."""
    from services.nba_pages import games_on
    for day in days:
        for g in games_on(day):
            if g.get("final"):
                rating(g["game_id"])
