"""
Six Degrees veri seti (services/degrees.json): 1985-86'dan bu sezona her
oyuncunun oynadigi takim-sezonlari. Ayni takimda ayni sezon oynayanlar
takim arkadasi sayilir.

Kaynak ESPN sezon istatistikleri. ESPN bir oyuncuyu sezonda tek takimla
(son takimi) verir; sezon icinde takas edilenlerin onceki takimi eksik
kalir. 1994-95 oncesinde ESPN yalnizca one cikan oyunculari listeler.
"""
import concurrent.futures as cf
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("SKIP_WARMUP", "1")
from services.espn_api import get_nba_season_stats_official  # noqa: E402

OUT = os.path.join(os.path.dirname(__file__), "..", "services", "degrees.json")


def season(year):
    try:
        df = get_nba_season_stats_official(year)
    except Exception as exc:
        print(year, "failed", exc)
        return year, []
    rows = []
    for _, r in df.iterrows():
        if not r.get("PLAYER_ID") or not r.get("TEAM"):
            continue
        rows.append((str(r["PLAYER_ID"]), r["PLAYER"], r["TEAM"], float(r.get("GP") or 0), float(r.get("PTS") or 0)))
    return year, rows


def main(last):
    players = {}
    rosters = {}
    with cf.ThreadPoolExecutor(6) as ex:
        for year, rows in ex.map(season, range(1986, last + 1)):
            print(year, len(rows), flush=True)
            for pid, name, team, gp, pts in rows:
                p = players.setdefault(pid, {"n": name, "s": [], "pts": 0.0, "gp": 0.0})
                p["n"] = name
                key = f"{year}-{team}"
                p["s"].append(key)
                p["pts"] += pts * gp
                p["gp"] += gp
                rosters.setdefault(key, []).append(pid)
    out = {"players": {pid: {"n": p["n"], "s": sorted(set(p["s"])), "c": round(p["pts"])} for pid, p in players.items()},
           "rosters": rosters, "first": 1986, "last": last}
    json.dump(out, open(OUT, "w", encoding="utf-8"), separators=(",", ":"))
    print("players", len(players), "team-seasons", len(rosters), "size", os.path.getsize(OUT))


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 2027)
