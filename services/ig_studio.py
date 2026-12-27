"""
HoopLife Studio: Instagram gonderileri ve reel'ler HTML/CSS ile tasarlanir, gercek tarayicida
(Playwright, Chromium) cizilir. Eski Pillow cizimleri (ig_posts/ig_formats/ig_reels) amator
duruyordu: krem kagit, parke dokusu, kolej yazisi, konfeti, damga. Burada tek bir tasarim
sistemi var (assets/ig/studio.css): koyu zemin, takim renginde isik, gercek takim logolari,
dekupe oyuncu fotografi, dar buyuk basliklar.

Veri ayni yerden gelir (ig_posts.recap_data, ig_formats.slate_data ...). Cizim sitenin
sunucusunda yapilmaz: GitHub Actions her sabah scripts/make_studio.py ile gunun iki gonderisini
ve reel'ini cizer, siteye yukler (/api/ig/post, /api/ig/reel). Site once yuklenen tasarimi
kullanir; yoksa eski cizime duser (services/instagram.py).

Reel'ler: sahneler CSS animasyonu; render(t) tum animasyonlari t anina sarar, kare kare
ekran goruntusu alinip ffmpeg ile videoya cevrilir (deterministik, takilma yok).
"""
import os
import random
from datetime import timedelta

from jinja2 import Environment, FileSystemLoader

from services import ig_formats as F
from services import ig_posts as P

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "ig")
_ENV = Environment(loader=FileSystemLoader(ROOT), autoescape=True, trim_blocks=True, lstrip_blocks=True)

# Koyu zeminde tutarli gorunum icin elle secilmis takim renkleri (birincil, ikincil)
TEAM_HEX = {
    "ATL": ("#E03A3E", "#C1D32F"), "BOS": ("#007A33", "#BA9653"), "BKN": ("#5F6368", "#FFFFFF"), "CHA": ("#1D1160", "#00788C"),
    "CHI": ("#CE1141", "#000000"), "CLE": ("#860038", "#FDBB30"), "DAL": ("#00538C", "#B8C4CA"), "DEN": ("#0E2240", "#FEC524"),
    "DET": ("#C8102E", "#1D42BA"), "GS": ("#1D428A", "#FFC72C"), "HOU": ("#CE1141", "#C4CED4"), "IND": ("#002D62", "#FDBB30"),
    "LAC": ("#C8102E", "#1D428A"), "LAL": ("#552583", "#FDB927"), "MEM": ("#5D76A9", "#12173F"), "MIA": ("#98002E", "#F9A01B"),
    "MIL": ("#00471B", "#EEE1C6"), "MIN": ("#0C2340", "#78BE20"), "NO": ("#0C2340", "#C8102E"), "NY": ("#006BB6", "#F58426"),
    "OKC": ("#007AC1", "#EF3B24"), "ORL": ("#0077C0", "#C4CED4"), "PHI": ("#006BB6", "#ED174C"), "PHX": ("#1D1160", "#E56020"),
    "POR": ("#E03A3E", "#000000"), "SAC": ("#5A2D81", "#63727A"), "SA": ("#8A8D8F", "#000000"), "TOR": ("#CE1141", "#000000"),
    "UTAH": ("#4B2683", "#F9A01B"), "WSH": ("#002B5C", "#E31837"),
}
LOGO = "https://a.espncdn.com/i/teamlogos/nba/500-dark/{}.png"
PHOTO = "https://a.espncdn.com/i/headshots/nba/players/full/{}.png"
STAT_LABEL = {"PTS": "Points", "REB": "Rebounds", "AST": "Assists", "STL": "Steals", "BLK": "Blocks", "3PM": "Threes"}


# ==================== YARDIMCILAR ====================

def _rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _lum(h):
    def ch(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = _rgb(h)
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def _lift(h, k):
    """Rengi beyaza dogru k kadar acar (koyu lacivertler koyu zeminde kaybolmasin)."""
    r, g, b = _rgb(h)
    return "#{:02x}{:02x}{:02x}".format(*(round(c + (255 - c) * k) for c in (r, g, b)))


def team(abbr):
    abbr = (abbr or "").upper()
    c1, c2 = TEAM_HEX.get(abbr, ("#3A4A63", "#8A97AB"))
    lum = _lum(c1)
    glow = _lift(c1, 0.28) if lum < 0.03 else _lift(c1, 0.12) if lum < 0.07 else c1
    return {"abbr": abbr, "nick": P.nick(abbr) or abbr, "color": c1, "color2": c2, "glow": glow,
            "logo": LOGO.format(abbr.lower()), "ink": "#07090e" if lum > 0.45 else "#ffffff"}


def photo(pid):
    return PHOTO.format(pid) if pid else ""


def first_last(name):
    parts = [p for p in (name or "").split()]
    last = P.surname(name)
    first = " ".join(p for p in parts if p != last and p not in P.SUFFIX)
    return first, last


def date_label(d):
    return f"{d.strftime('%a')} · {d.strftime('%b')} {d.day}".upper()


def _rng(day, key):
    return random.Random(f"studio-{key}-{day.isoformat()}")


def _hashtags(*abbrs):
    tags = ["#NBA"] + [f"#{team(a)['nick'].replace(' ', '')}" for a in abbrs if a]
    return " ".join(dict.fromkeys(tags))


SITE_LINE = "Box scores, player stats and playoff odds at hooplifenba.com (link in bio)."


def render_html(template, **ctx):
    base = "file:///" + ROOT.replace("\\", "/").lstrip("/") + "/"
    return _ENV.get_template(template).render(base=base, team=team, photo=photo, first_last=first_last, **ctx)


# ==================== GONDERILER ====================

def _recap(day):
    data = P.recap_data(day - timedelta(days=1))
    if data.get("pending"):
        return "pending"
    if not data["games"] or not data["top"]:
        return None
    p = data["top"][0]
    m = data["model"]
    total = 3 if m else 2
    ctx = {"day": data["day"], "date": date_label(data["day"]), "pages": total}
    blocks = [{"v": v, "k": STAT_LABEL[k]} for k, v in P.stat_blocks(p)]
    line = [("MIN", p.get("MIN") or "-"), ("FG", f"{p['FGM']}-{p['FGA']}"), ("3PT", f"{p['3Pts']}-{p.get('3PTA', 0)}"),
            ("FT", f"{p['FTM']}-{p['FTA']}"), ("REB", p["REB"]), ("AST", p["AST"]), ("STL", p["STL"]), ("BLK", p["BLK"]),
            ("+/-", f"{p['PM']:+d}" if p.get("PM") else "0")]
    pages = [render_html("post_player.html", p=p, t1=team(p["team"]), t2=team(p["opp"]), blocks=blocks, line=line, page=0, **ctx)]
    if m:
        sure = max(m["rows"], key=lambda x: x["fav_p"])
        ra, cl, bg = m["rarest"], m["closest"], m["biggest"]
        r, n = m["record"]
        ledger = [
            {"label": "Model's record", "value": f"{r}-{n - r}", "sub": f"Pre-game favorites won {r} of {n}"},
            {"label": "Scorigami" if ra["seen"] == 0 else "Rarest final", "value": ra["key"],
             "sub": f"{P._team_line(ra)}, " + ("never seen before" if ra["seen"] == 0 else f"{P._ordinal(ra['seen'] + 1)} time ever")},
            {"label": "Closest game", "value": f"{cl['margin']} pts", "sub": P._team_line(cl)},
            {"label": "Biggest win", "value": f"{bg['margin']} pts", "sub": P._team_line(bg)},
            {"label": "Safest pick", "value": f"{round(sure['fav_p'] * 100)}%", "sub": f"{team(sure['fav'])['nick']}, " + ("held" if sure["right"] else "missed")},
        ]
        u = m["upset"]
        t1 = team(u["winner"]) if u else team(sure["fav"])
        pages.append(render_html("post_model.html", m=m, u=u, ledger=ledger, t1=t1, t2=team(u["loser"]) if u else t1, page=1, **ctx))
    rows = m["rows"] if m else [{"home": g["home_team"], "away": g["away_team"], "hs": int(g["home_score"] or 0),
                                 "as": int(g["away_score"] or 0), "game": g} for g in data["games"]]
    for r_ in rows:
        st = str(r_["game"].get("status", ""))
        r_["ot"] = st.split("/", 1)[1] if "/" in st else ""
    pages.append(render_html("post_scores.html", rows=rows, m=m, t1=team(p["team"]), t2=team(p["opp"]), page=total - 1, **ctx))
    return {"kind": "recap", "title": "Last night in the NBA", "pages": pages, "caption": recap_caption(data, day)}


def recap_caption(data, day):
    p = data["top"][0]
    verb = "win over" if p["won"] else "loss to"
    lines = [f"{p['name']}: {P.stat_words(p)} in the {P.poss(p['team'])} {p['own']}-{p['oppsc']} {verb} the {P.nick(p['opp'])}.", ""]
    rest = data["top"][1:3]
    if rest:
        lines.append("Also on the night:")
        lines += [f"{q['name']}, " + ", ".join(f"{v} {k}" for k, v in P.stat_blocks(q)) for q in rest]
        lines.append("")
    m = data["model"]
    if m:
        u = m["upset"]
        if u:
            where = "at" if not u["winner_home"] else "at home against"
            lines.append(f"Upset of the night: the {P.nick(u['winner'])} won {max(u['hs'], u['as'])}-{min(u['hs'], u['as'])} {where} "
                         f"the {P.nick(u['loser'])} with a {round(u['win_p'] * 100)}% pre-game chance.")
        r, n = m["record"]
        lines.append(f"HoopLife model: {r}-{n - r} on the night.")
        ra = m["rarest"]
        if ra["seen"] == 0:
            lines.append(f"Scorigami: {P._team_line(ra)} had never happened in NBA history.")
        lines.append("")
    lines += [SITE_LINE, "", _hashtags(p["team"], m["upset"]["winner"] if m and m["upset"] else None)]
    return "\n".join(lines)


def _slate(day):
    s = F.slate_data(day)
    if not s:
        return None
    html = render_html("post_slate.html", s=s, date=date_label(day), t1=team(s["lock"]["fav"]), t2=team(s["flip"]["home"]))
    f, lk = s["flip"], s["lock"]
    lines = [f"{len(s['games'])} games tonight and the HoopLife model's win chances.", ""]
    lines += [f"{r['away']} at {r['home']}, {r['tip']} ET: {P.nick(r['fav'])} {round(r['fav_p'] * 100)}%" for r in s["games"]]
    lines += ["", f"Closest call: {P.nick(f['away'])} at {P.nick(f['home'])}, "
                  f"{round(max(f['p_home'], 1 - f['p_home']) * 100)}-{round(min(f['p_home'], 1 - f['p_home']) * 100)}.",
              f"Safest pick: {P.nick(lk['fav'])}, {round(lk['fav_p'] * 100)}%.", "",
              "Win chances come from HoopLife Elo ratings, updated after every game.", SITE_LINE, "", _hashtags(f["home"], f["away"])]
    return {"kind": "slate", "title": "Tonight's games", "pages": [html], "caption": "\n".join(lines)}


def _night(day):
    n = F.night_data(day - timedelta(days=1))
    if not n:
        return None
    html = render_html("post_night.html", n=n, date=date_label(n["day"]), t1=team(n["items"][0]["p"]["team"]), t2=team(n["items"][1]["p"]["team"]))
    lines = [f"The night in numbers: five box score lines from {n['games']} games.", ""]
    lines += [f"{it['num']}: {it['title']}. {it['line']}." for it in n["items"]]
    lines += ["", SITE_LINE, "", _hashtags(*[it["p"]["team"] for it in n["items"][:3]])]
    return {"kind": "night", "title": "The night in numbers", "pages": [html], "caption": "\n".join(lines)}


def _duel(day, shift=0):
    d = F.duel_data(day, shift=shift)
    if not d:
        return None
    a, b = d["a"], d["b"]
    html = render_html("post_duel.html", d=d, a=a, b=b, date=date_label(day), t1=team(a["team"]), t2=team(b["team"]))
    sa, sb = d["score"]
    lead = a if sa > sb else b if sb > sa else None
    lines = [f"{a['name']} vs {b['name']}, the top two in {d['cat']['title'].lower()}. Season averages.", ""]
    lines += [f"{r['k']}: {r['a']} / {r['b']}" for r in d["rows"]]
    lines += ["", (f"{lead['name']} takes {max(sa, sb)} of {len(d['rows'])} categories." if lead else f"Split {sa}-{sb}."),
              "Who are you taking?", "", SITE_LINE, "", _hashtags(a["team"], b["team"])]
    return {"kind": "duel", "title": "Player duel", "pages": [html], "caption": "\n".join(lines)}


def _hotcold(day):
    h = F.hotcold_data()
    if not h:
        return None
    html = render_html("post_hotcold.html", h=h, date=date_label(day), t1=team(h["hot"][0]["team"]), t2=team(h["cold"][0]["team"]))
    lines = ["Form guide: the hottest and coldest teams over their last ten games.", "", "Hot"]
    lines += [f"{P.nick(r['team'])}: {r['w']}-{r['l']}, {r['streak']}, {r['diff']:+.1f} per game" for r in h["hot"]]
    lines += ["", "Cold"] + [f"{P.nick(r['team'])}: {r['w']}-{r['l']}, {r['streak']}, {r['diff']:+.1f} per game" for r in h["cold"]]
    lines += ["", SITE_LINE, "", _hashtags(h["hot"][0]["team"], h["cold"][0]["team"])]
    return {"kind": "hotcold", "title": "Hot & cold", "pages": [html], "caption": "\n".join(lines)}


def _odds(day):
    o = F.odds_data()
    if not o:
        return None
    html = render_html("post_odds.html", o=o, date=date_label(day), t1=team(o["teams"][0]["abbr"]), t2=team(o["teams"][1]["abbr"]))
    t = o["teams"]
    lines = [f"Title odds from {o['sims']:,} simulated seasons, {o['left']} games still to play.", ""]
    lines += [f"{i}. {x['nick']} ({x['w']}-{x['l']}): {x['title'] * 100:.1f}% title, {x['playoffs'] * 100:.0f}% playoffs"
              for i, x in enumerate(t, 1)]
    lines += ["", "Playoff odds for all 30 teams at hooplifenba.com (link in bio).", "", _hashtags(t[0]["abbr"], t[1]["abbr"])]
    return {"kind": "odds", "title": "Title odds", "pages": [html], "caption": "\n".join(lines)}


def _stat(day, shift=0):
    s = P.stat_data(day, shift)
    if not s:
        return None
    hero = s["top"][0]
    html = render_html("post_stat.html", s=s, hero=hero, date=date_label(day), t1=team(hero["team"]), t2=team(s["top"][1]["team"]))
    lines = [f"Stat of the day: {s['title'].lower()}. {s['sub']}.", ""]
    lines += [f"{i}. {r['name']} ({r['team']}) {r['shown']}" for i, r in enumerate(s["top"], 1)]
    lines += ["", f"Minimum {s['min_gp']} games. {s['pool']} players qualify." + (" Lower is better." if s["asc"] else ""),
              "", SITE_LINE, "", _hashtags(hero["team"])]
    return {"kind": "stat", "title": f"Stat of the day: {s['title']}", "pages": [html], "caption": "\n".join(lines)}


def make(kind, day, shift=0):
    """Bir formatin tasarimi: {kind, title, pages [HTML], caption}, None ya da "pending"."""
    if kind == "recap":
        return _recap(day)
    if kind == "stat":
        return _stat(day, shift)
    if kind == "duel":
        return _duel(day, shift)
    return {"slate": _slate, "night": _night, "hotcold": _hotcold, "odds": _odds}[kind](day)


def choose(day, slot):
    """Gunun slot'u icin format (services/instagram.py ile ayni sira ve yedekler)."""
    from services import instagram as I
    kind = I.kind_for(day, slot)
    try:
        post = make(kind, day)
    except Exception as exc:
        print(f"studio {kind} failed: {exc}")
        post = None
    if post == "pending":
        return None
    if post:
        return post
    other = I.kind_for(day, "late" if slot == "early" else "early")
    for k in I.FALLBACK:
        if k in (kind, other):
            continue
        try:
            post = make(k, day, shift=1)
        except Exception as exc:
            print(f"studio fallback {k} failed: {exc}")
            post = None
        if post and post != "pending":
            return post
    return None


# ==================== REEL'LER ====================

REEL_HOOKS = {
    "ts": "Who is the most efficient scorer in the NBA?", "stocks": "Who leads the NBA in steals plus blocks?",
    "astto": "Who is the safest passer in the NBA?", "pps": "Who scores the most points per shot?",
    "ftr": "Who lives at the free throw line?", "tp": "Who is the deadliest shooter in the NBA?",
    "greb": "Which guard rebounds like a big man?", "bigast": "Who is the best passing big in the NBA?",
    "p36": "Who is the best bench scorer in the NBA?", "gblk": "Which guard blocks shots like a center?",
    "dd": "Who has the most double-doubles this season?", "lowto": "Who takes care of the ball best?",
}
REEL_TAGS = "#NBA #NBAStats #Basketball"


def _reel_recap(day):
    data = P.recap_data(day - timedelta(days=1))
    if data.get("pending") or not data["games"] or not data["top"]:
        return None
    p = data["top"][0]
    m = data["model"]
    blocks = [{"v": v, "k": STAT_LABEL[k]} for k, v in P.stat_blocks(p)]
    html = render_html("reel_recap.html", p=p, m=m, u=m and m["upset"], blocks=blocks, n_games=len(data["games"]), date=date_label(data["day"]),
                       t1=team(p["team"]), t2=team(p["opp"]))
    cap = [f"Last night's best line: {p['name']}, {P.stat_words(p)}.", ""]
    if m and m["upset"]:
        u = m["upset"]
        cap.append(f"Upset of the night: {P.nick(u['winner'])}, {round(u['win_p'] * 100)}% before tip-off.")
    cap += ["", SITE_LINE, "", REEL_TAGS]
    return {"kind": "recap", "html": html, "caption": "\n".join(cap)}


def _reel_countdown(day):
    s = P.stat_data(day)
    if not s:
        return None
    html = render_html("reel_countdown.html", s=s, hook=REEL_HOOKS.get(s["key"], f"Who leads the NBA in {s['title'].lower()}?"),
                       date=date_label(day), t1=team(s["top"][0]["team"]), t2=team(s["top"][1]["team"]))
    cap = [f"{s['title']}: {s['sub'].lower()}.", ""] + [f"{i}. {r['name']} {r['shown']}" for i, r in enumerate(s["top"], 1)]
    cap += ["", SITE_LINE, "", REEL_TAGS]
    return {"kind": "countdown", "html": html, "caption": "\n".join(cap)}


def _reel_duel(day):
    d = F.duel_data(day)
    if not d:
        return None
    a, b = d["a"], d["b"]
    html = render_html("reel_duel.html", d=d, a=a, b=b, date=date_label(day), t1=team(a["team"]), t2=team(b["team"]))
    sa, sb = d["score"]
    cap = [f"{a['name']} vs {b['name']}: seven categories, season averages.", "",
           " / ".join(f"{r['k']} {r['a']}-{r['b']}" for r in d["rows"]), "", f"Final: {sa}-{sb}. Who are you taking?",
           "", SITE_LINE, "", REEL_TAGS]
    return {"kind": "duel", "html": html, "caption": "\n".join(cap)}


def _reel_slate(day):
    s = F.slate_data(day)
    if not s:
        return None
    html = render_html("reel_slate.html", s=s, date=date_label(day), t1=team(s["flip"]["away"]), t2=team(s["flip"]["home"]))
    f = s["flip"]
    cap = [f"{len(s['games'])} games tonight. Closest call: {P.nick(f['away'])} at {P.nick(f['home'])}.", "",
           SITE_LINE, "", REEL_TAGS]
    return {"kind": "slate", "html": html, "caption": "\n".join(cap)}


REELS = {"recap": _reel_recap, "countdown": _reel_countdown, "duel": _reel_duel, "slate": _reel_slate}


def reel(day):
    """Gunun reel tasarimi: {kind, html, caption} (siradaki formatlar yedek)."""
    from services import ig_reels
    kind = ig_reels.kind_for(day)
    for k in [kind] + [k for k in ("countdown", "duel", "slate", "recap") if k != kind]:
        try:
            r = REELS[k](day)
        except Exception as exc:
            print(f"studio reel {k} failed: {exc}")
            r = None
        if r:
            return r
    return None


# ==================== CIZIM (yalnizca Actions / yerel) ====================

class Renderer:
    """Playwright ile HTML -> JPEG ve HTML -> MP4. Sitenin sunucusunda kullanilmaz."""

    def __init__(self):
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(args=["--allow-file-access-from-files", "--font-render-hinting=none"])

    def close(self):
        self._browser.close()
        self._pw.stop()

    def _page(self, html, w, h):
        import tempfile
        fd, path = tempfile.mkstemp(suffix=".html", dir=ROOT)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(html)
        page = self._browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=1)
        try:
            page.goto("file:///" + path.replace("\\", "/").lstrip("/"), wait_until="networkidle", timeout=60000)
            page.evaluate("document.fonts.ready")
            page.evaluate("""() => Promise.all([...document.images].map(i => i.complete ? 0 :
                new Promise(r => { i.onload = i.onerror = r; setTimeout(r, 8000); })))""")
            page.evaluate("() => window.studioReady && window.studioReady()")
        finally:
            os.unlink(path)
        return page

    def image(self, html, w=1080, h=1350):
        page = self._page(html, w, h)
        try:
            return page.screenshot(type="jpeg", quality=93, clip={"x": 0, "y": 0, "width": w, "height": h})
        finally:
            page.close()

    def video(self, html, fps=30, w=1080, h=1920):
        import subprocess
        import tempfile
        import imageio_ffmpeg
        page = self._page(html, w, h)
        fd, out = tempfile.mkstemp(suffix=".mp4")
        os.close(fd)
        try:
            dur = float(page.evaluate("window.DURATION"))
            cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "image2pipe", "-c:v", "mjpeg",
                   "-framerate", str(fps), "-i", "-", "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
                   "-shortest", "-c:v", "libx264", "-preset", "slow", "-crf", "18", "-pix_fmt", "yuv420p",
                   "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", out]
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
            for i in range(int(dur * fps)):
                page.evaluate("t => window.render(t)", i / fps)
                proc.stdin.write(page.screenshot(type="jpeg", quality=92, clip={"x": 0, "y": 0, "width": w, "height": h}))
            proc.stdin.close()
            proc.wait(timeout=600)
            with open(out, "rb") as f:
                return f.read()
        finally:
            page.close()
            try:
                os.unlink(out)
            except OSError:
                pass
