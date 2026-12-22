"""
Instagram Reels: gunde bir dikey video (1080x1920, 30 kare/sn, ~15 sn, sessiz ses izi; muzik Instagram'da eklenir).

Format haftanin gunune gore doner (her biri haftada iki kez, pazar bir kez slate):
  recap      Dun gece 15 saniyede: gecenin oyuncusu (fotograf, sayilar sayarak artar), gecenin surprizi, skorlar
  countdown  Gunun istatistigi geri sayim: 5'ten 1'e, her oyuncu fotografiyla
  duel       Iki oyuncu: bolunmus ekran, istatistik cubuklari tek tek dolar, kazanan
  slate      Bu gecenin maclari ve model sanslari, gecenin yazi-turasi

Kareler Pillow ile cizilip ffmpeg'e (imageio-ffmpeg paketindeki ikili) boru ile verilir. Hazir video bellekte
ve diskte (/tmp) tutulur; ilk istekte arka planda uretilir (paylun cpu'da ~1 dk).
"""
import math
import os
import subprocess
import tempfile
import threading
import time
from datetime import timedelta

from PIL import Image

from services import ig_art as A
from services import ig_formats as F
from services import ig_posts as P

RW, RH, FPS = 1080, 1920, 30
WEEK = {0: "recap", 1: "countdown", 2: "duel", 3: "recap", 4: "countdown", 5: "duel", 6: "slate"}
WIPE = 0.22


def ease(t):
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def back(t):
    """Hafif tasarak oturan hareket."""
    t = max(0.0, min(1.0, t))
    c = 1.7
    return 1 + (c + 1) * (t - 1) ** 3 + c * (t - 1) ** 2


def photo(pid, height):
    img = P.headshot(pid)
    if not img:
        return None
    return img.resize((max(1, int(img.width * height / img.height)), int(height)), Image.LANCZOS)


def disc(pid, d):
    img = P.headshot(pid)
    return P.face_disc(img, d / A.S) if img else None


class Reel:
    def __init__(self, seed):
        self.scenes = []
        self.t = 0.0
        self.floor = A.floor(seed, RW, RH)
        self.paper = A.paper(seed, RW, RH)

    def add(self, dur, fn):
        self.scenes.append((self.t, dur, fn))
        self.t += dur

    def frame(self, t):
        for i, (start, dur, fn) in enumerate(self.scenes):
            if t < start + dur or i == len(self.scenes) - 1:
                local = min(t - start, dur)
                art = fn(local, dur)
                img = art.img if isinstance(art, A.Art) else art
                # sahne gecisi: lacivert perde soldan girer, sagdan cikar
                if i < len(self.scenes) - 1 and local > dur - WIPE:
                    p = ease((local - (dur - WIPE)) / WIPE)
                    img.paste(A.PAINT, (0, 0, int(RW * p), RH))
                    img.paste(A.BALL, (max(0, int(RW * p) - 10), 0, int(RW * p), RH))
                elif i > 0 and local < WIPE:
                    p = ease(local / WIPE)
                    img.paste(A.PAINT, (int(RW * p), 0, RW, RH))
                    img.paste(A.BALL, (int(RW * p), 0, min(RW, int(RW * p) + 10), RH))
                return img
        return Image.new("RGB", (RW, RH), A.PAINT)

    def render(self):
        import imageio_ffmpeg
        fd, path = tempfile.mkstemp(suffix=".mp4")
        os.close(fd)
        cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error",
               "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{RW}x{RH}", "-r", str(FPS), "-i", "-",
               "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100", "-shortest",
               "-c:v", "libx264", "-preset", "superfast", "-crf", "21", "-pix_fmt", "yuv420p", "-threads", "2",
               "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", path]
        nice = (lambda: os.nice(10)) if os.name == "posix" else None      # site isteklerinin onune gecmesin
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, preexec_fn=nice)
        try:
            for i in range(int(self.t * FPS)):
                proc.stdin.write(self.frame(i / FPS).convert("RGB").tobytes())
            proc.stdin.close()
            proc.wait(timeout=900)
            with open(path, "rb") as f:
                return f.read()
        finally:
            if proc.poll() is None:
                proc.kill()
            try:
                os.unlink(path)
            except OSError:
                pass

    # ---------- ortak sahneler ----------
    def on_floor(self):
        return A.Art(self.floor, scale=1)

    def on_paper(self):
        return A.Art(self.paper, scale=1)

    def on_paint(self, court=True):
        art = A.Art(Image.new("RGB", (RW, RH), A.PAINT), scale=1)
        if court:                                  # boyali alan ve serbest atis yayi, yazilarin altinda
            art.rect((60, -20, RW - 60, 1290), outline=A.WHITE, width=8)
            art.arc((RW / 2 - 220, 1290 - 220, RW / 2 + 220, 1290 + 220), 0, 180, A.WHITE, 8)
            art.dashed_arc((RW / 2 - 220, 1290 - 220, RW / 2 + 220, 1290 + 220), 180, 360, A.WHITE, 8)
        return art

    def end_card(self, line):
        base = self.on_paint().img

        def fn(t, dur):
            art = A.Art(base, scale=1)
            y = 640 - 120 * (1 - ease(t / 0.5))
            art.text((RW / 2, y), "HOOPLIFENBA", "jersey", 112, A.WHITE, anchor="mm")
            art.text((RW / 2, y + 96), ".COM", "jersey", 72, A.PEACH, anchor="mm")
            if t > 0.3:
                art.text((RW / 2, 880), line.upper(), "cond-b", 40, A.PEACH, anchor="mm", spacing=3)
            if t > 0.6:
                art.rect((RW / 2 - 190, 960, RW / 2 + 190, 1050), fill=A.BALL, radius=45)
                art.text((RW / 2, 1006), "LINK IN BIO", "cond-x", 46, A.WHITE, anchor="mm", spacing=4)
            by = 1420 - abs(math.sin(t * 5.2)) * 200
            sq = 1 - min(1, abs(math.sin(t * 5.2)) * 4)
            art.ellipse((RW / 2 - 60 - 20 * sq, 1478, RW / 2 + 60 + 20 * sq, 1494), fill=(10, 30, 55))
            A.ball(art, RW / 2, by, 52)
            return art
        self.add(2.2, fn)

    def title_card(self, kicker, title, sub, bg="paper"):
        base = (self.on_paper() if bg == "paper" else self.on_paint(court=False)).img
        ink = A.PAINT if bg == "paper" else A.WHITE

        def fn(t, dur):
            art = A.Art(base, scale=1)
            art.text((80, 700), kicker, "cond-x", 44, A.BALL, anchor="ls", spacing=6)
            lines = art.wrap(title.upper(), "jersey", 150, RW - 160)
            size = 150 if len(lines) <= 3 else 110
            lines = art.wrap(title.upper(), "jersey", size, RW - 160)
            for k, ln in enumerate(lines[:4]):
                p = ease((t - 0.12 * k) / 0.45)
                art.text((80 - 500 * (1 - p), 860 + k * size * 0.95), ln, "jersey", art.fit(ln, "jersey", size, RW - 160), ink, anchor="ls")
            if t > 0.6 and sub:
                for k, ln in enumerate(art.wrap(sub, "sans-m", 40, RW - 160)[:3]):
                    art.text((82, 900 + len(lines[:4]) * size * 0.95 + k * 54), ln, "sans-m", 40, A.MUTED if bg == "paper" else A.PEACH, anchor="ls")
            return art
        return fn


# ==================== DUN GECE ====================

def reel_recap(day):
    data = P.recap_data(day - timedelta(days=1))
    if data.get("pending") or not data["games"] or not data["top"]:
        return None
    r = Reel(day.isoformat() + "-r1")
    r.add(2.0, r.title_card(P._date_label(data["day"]), "Last night in the NBA", f"{len(data['games'])} games in fifteen seconds."))

    p = data["top"][0]
    ph = photo(p["id"], 700)
    lane = r.on_floor()
    A.lane(lane, 140, 940, 1000, 230)
    lane_img = lane.img
    blocks = P.stat_blocks(p)

    def player(t, dur):
        art = A.Art(lane_img, scale=1)
        art.text((RW / 2, 180), "PLAYER OF THE NIGHT", "cond-x", 46, A.BALL, anchor="mm", spacing=6)
        if ph:
            y = 1000 - ph.height + 700 * (1 - ease(t / 0.6))
            art.img.paste(ph, (int(RW / 2 - ph.width / 2), int(y)), ph)
            art.rect((136, 996, 944, 1004), fill=A.WHITE)
        k = ease((t - 0.35) / 0.5)
        first = " ".join(w for w in p["name"].split()[:-1] if w not in P.SUFFIX).upper()
        last = P.surname(p["name"]).upper()
        x = 80 - 600 * (1 - k)
        if first:
            art.text((x, 1100), first, "jersey", 56, A.MUTED, anchor="ls")
        art.text((x, 1100 + 128), last, "jersey", art.fit(last, "jersey", 136, RW - 160), A.PAINT, anchor="ls")
        cw = (RW - 160) / 3
        for i, (key, v) in enumerate(blocks):
            c = ease((t - 0.8 - 0.15 * i) / 1.0)
            if c <= 0:
                continue
            cx = 80 + cw * i + cw / 2
            art.text((cx, 1420), str(round(v * c)), "jersey", 150, A.BALL if i == 0 else A.PAINT, anchor="ms")
            art.text((cx, 1478), {"3PM": "THREES"}.get(key, P.STAT_WORDS[key].upper()), "cond-x", 36, A.MUTED, anchor="ms", spacing=3)
        if t > 2.3:
            res = f"{P.nick(p['team']).upper()} {p['own']}, {P.nick(p['opp']).upper()} {p['oppsc']}"
            art.text((RW / 2, 1570), res, "cond-x", art.fit(res, "cond-x", 44, RW - 160, spacing=2), A.INK, anchor="ms", spacing=2)
        return art
    r.add(4.6, player)

    m = data["model"]
    if m and m["upset"]:
        u = m["upset"]
        pct = round(u["win_p"] * 100)
        paper = r.on_paper().img

        def upset(t, dur):
            art = A.Art(paper, scale=1)
            art.text((RW / 2, 420), "UPSET OF THE NIGHT", "cond-x", 50, A.PAINT, anchor="mm", spacing=6)
            v = round(pct * ease(t / 1.2))
            art.text((RW / 2, 820), f"{v}%", "jersey", 380, A.BALL, anchor="ms")
            where = "at the" if not u["winner_home"] else "at home against the"
            for k, ln in enumerate(art.wrap(f"The {P.poss(u['winner'])} chance {where} {P.nick(u['loser'])}, per our model.", "sans-s", 48, RW - 200)):
                art.text((RW / 2, 950 + k * 62), ln, "sans-s", 48, A.INK, anchor="ms")
            if t > 1.5:
                s = max(0.0, min(1.0, (t - 1.5) / 0.25))
                art.text((RW / 2, 1240), f"THEY WON {max(u['hs'], u['as'])}-{min(u['hs'], u['as'])}", "jersey", int(70 + 30 * (1 - s)), A.PAINT, anchor="ms")
            if t > 2.2:
                rr, nn = m["record"]
                art.text((RW / 2, 1380), f"The model went {rr}-{nn - rr} on the night.", "sans-m", 40, A.MUTED, anchor="ms")
            return art
        r.add(3.6, upset)

    games = data["games"]
    rows = (m or {}).get("rows") or [{"home": g["home_team"], "away": g["away_team"], "hs": int(g["home_score"] or 0),
                                      "as": int(g["away_score"] or 0)} for g in games]
    paper2 = r.on_paper()
    paper2.text((80, 330), "FINAL SCORES", "jersey", 110, A.PAINT, anchor="ls")
    paper2.double_rule(370, x0=80, x1=RW - 80)
    p2 = paper2.img
    rh = min(112, 1150 / max(len(rows), 1))

    def scores(t, dur):
        art = A.Art(p2, scale=1)
        for i, g in enumerate(rows):
            k = ease((t - 0.1 * i) / 0.4)
            if k <= 0:
                continue
            y = 430 + rh * i + rh / 2
            dx = 700 * (1 - k)
            A.chip(art, (80 + dx, y), g["away"], P.colors(g["away"])[0], size=min(40, rh * 0.38))
            art.text((420 + dx, y + 2), str(g["as"]), "jersey", min(64, rh * 0.58), A.INK if g["as"] > g["hs"] else A.DIM, anchor="rm")
            art.text((480 + dx, y), "@", "cond-b", 34, A.DIM, anchor="mm")
            art.text((540 + dx, y + 2), str(g["hs"]), "jersey", min(64, rh * 0.58), A.INK if g["hs"] > g["as"] else A.DIM, anchor="lm")
            A.chip(art, (RW - 80 + dx, y), g["home"], P.colors(g["home"])[0], size=min(40, rh * 0.38), anchor="r")
            art.line([(80 + dx, y + rh / 2), (RW - 80 + dx, y + rh / 2)], A.RULE, 2)
        return art
    r.add(max(3.2, 0.1 * len(rows) + 2.2), scores)
    r.end_card("Box scores, stats and playoff odds")
    return r


# ==================== GERI SAYIM ====================

def reel_countdown(day):
    s = P.stat_data(day)
    if not s:
        return None
    r = Reel(day.isoformat() + "-r2")
    r.add(2.3, r.title_card("STAT OF THE DAY", s["title"], s["sub"] + "."))
    paper = r.on_paper().img
    paint = r.on_paint(court=False).img
    for rank in range(5, 0, -1):
        p = s["top"][rank - 1]
        ph = photo(p["id"], 820 if rank == 1 else 720)
        num_end = p["value"]
        dec = 0 if s["key"] == "dd" else 1 if "%" in p["shown"] or s["key"] in ("stocks", "greb", "bigast", "p36") else 2

        def fn(t, dur, p=p, ph=ph, rank=rank, num_end=num_end, dec=dec):
            top1 = rank == 1
            art = A.Art(paint if top1 else paper, scale=1)
            art.text((70, 400), f"#{rank}", "jersey", 360, (44, 82, 128) if top1 else A.RULE, anchor="ls")
            if ph:
                x = RW - ph.width + 80 + 700 * (1 - ease(t / 0.5))
                art.img.paste(ph, (int(x), int(1260 - ph.height)), ph)
            art.rect((0, 1260, RW, 1270), fill=A.BALL if top1 else A.PAINT)
            k = ease((t - 0.2) / 0.45)
            ink = A.WHITE if top1 else A.PAINT
            first = " ".join(p["name"].split()[:-1]).upper()
            last = P.surname(p["name"]).upper()
            x = 80 - 600 * (1 - k)
            art.text((x, 1360), first, "jersey", 52, A.PEACH if top1 else A.MUTED, anchor="ls")
            art.text((x, 1470), last, "jersey", art.fit(last, "jersey", 120, RW - 160), ink, anchor="ls")
            A.chip(art, (x, 1530), p["team"], P.colors(p["team"])[0], size=40)
            c = ease((t - 0.45) / 0.8)
            v = num_end * c
            txt = (f"{v:.{dec}f}%" if "%" in p["shown"] else f"{v:.{dec}f}")
            art.text((RW - 80, 1660), txt, "jersey", 150, A.BALL, anchor="rs")
            return art
        r.add(3.0 if rank == 1 else 1.9, fn)
    r.end_card("Full player stats")
    return r


# ==================== DUELLO ====================

def reel_duel(day):
    d = F.duel_data(day)
    if not d:
        return None
    r = Reel(day.isoformat() + "-r3")
    a, b = d["a"], d["b"]
    ca, cb = P.colors(a["team"])[0], P.colors(b["team"])[0]
    pa, pb = photo(a["id"], 640), photo(b["id"], 640)

    def intro(t, dur):
        art = A.Art(Image.new("RGB", (RW, RH), ca), scale=1)
        cut = ease(t / 0.4)
        art.d.polygon([(RW, 0), (RW, RH), (RW * (1 - cut * 0.5) - 120, RH), (RW * (1 - cut * 0.5) + 120, 0)], fill=cb)
        k = ease((t - 0.15) / 0.5)
        if pa:
            art.img.paste(pa, (int(-pa.width * 0.12 - 500 * (1 - k)), int(980 - pa.height)), pa)
        if pb:
            art.img.paste(pb, (int(RW - pb.width * 0.88 + 500 * (1 - k)), int(1520 - pb.height)), pb)
        art.text((60, 1070), P.surname(a["name"]).upper(), "jersey", art.fit(P.surname(a["name"]).upper(), "jersey", 100, 560), A.on(ca), anchor="ls")
        art.text((RW - 60, 1610), P.surname(b["name"]).upper(), "jersey", art.fit(P.surname(b["name"]).upper(), "jersey", 100, 560), A.on(cb), anchor="rs")
        s = back((t - 0.5) / 0.35)
        if s > 0:
            rr = 110 * s
            art.ellipse((RW / 2 - rr, 1180 - rr, RW / 2 + rr, 1180 + rr), fill=A.BALL, outline=A.WHITE, width=8)
            art.text((RW / 2, 1182), "VS", "jersey", int(90 * s) or 1, A.WHITE, anchor="mm")
        art.text((RW / 2, 230), "PLAYER DUEL", "cond-x", 50, A.WHITE, anchor="mm", spacing=8)
        return art
    r.add(2.6, intro)

    paper = r.on_paper()
    for x, p in ((80, a), (RW - 80, b)):
        dsc = disc(p["id"], 150)
        if dsc:
            paper.img.paste(dsc, (int(x - (0 if x < RW / 2 else 150)), 250), dsc)
        paper.text((x, 450), P.surname(p["name"]).upper(), "jersey", 52, A.PAINT, anchor="ls" if x < RW / 2 else "rs")
    paper.text((RW / 2, 330), "VS", "jersey", 60, A.BALL, anchor="mm")
    pimg = paper.img

    def stats(t, dur):
        art = A.Art(pimg, scale=1)
        rh = 150
        for i, row in enumerate(d["rows"]):
            k = ease((t - 0.55 * i) / 0.5)
            if k <= 0:
                continue
            y = 560 + rh * i
            art.text((RW / 2, y + 20), row["k"], "cond-x", 40, A.MUTED, anchor="mm", spacing=3)
            tot = (abs(row["va"]) + abs(row["vb"])) or 1
            half = RW / 2 - 100
            wa, wb = half * abs(row["va"]) / tot * k, half * abs(row["vb"]) / tot * k
            art.rect((RW / 2 - 12 - wa, y + 50, RW / 2 - 12, y + 80), fill=A.BALL if row["win"] == "a" and k >= 1 else A.PAINT)
            art.rect((RW / 2 + 12, y + 50, RW / 2 + 12 + wb, y + 80), fill=A.BALL if row["win"] == "b" and k >= 1 else A.PAINT)
            art.text((80, y + 20), row["a"], "jersey", 60, A.INK if row["win"] == "a" else A.DIM, anchor="lm")
            art.text((RW - 80, y + 20), row["b"], "jersey", 60, A.INK if row["win"] == "b" else A.DIM, anchor="rm")
        return art
    r.add(0.55 * len(d["rows"]) + 1.6, stats)

    sa, sb = d["score"]
    lead = a if sa > sb else b if sb > sa else None
    paint = r.on_paint().img

    def verdict(t, dur):
        art = A.Art(paint, scale=1)
        s = back(t / 0.4)
        if lead:
            art.text((RW / 2, 560), P.surname(lead["name"]).upper(), "jersey", art.fit(P.surname(lead["name"]).upper(), "jersey", 140, RW - 160), A.WHITE, anchor="ms")
            art.text((RW / 2, 680), "TAKES IT", "jersey", 90, A.PEACH, anchor="ms")
        else:
            art.text((RW / 2, 620), "DEAD EVEN", "jersey", 140, A.WHITE, anchor="ms")
        art.text((RW / 2, 930), f"{max(sa, sb)}-{min(sa, sb)}", "jersey", max(1, int(260 * s)), A.BALL, anchor="ms")
        if t > 0.8:
            art.text((RW / 2, 1040), "Who are you taking?", "sans-s", 50, A.WHITE, anchor="ms")
        return art
    r.add(2.2, verdict)
    r.end_card("Full player stats")
    return r


# ==================== BU GECE ====================

def reel_slate(day):
    s = F.slate_data(day)
    if not s:
        return None
    r = Reel(day.isoformat() + "-r4")
    r.add(2.0, r.title_card("TONIGHT", f"{len(s['games'])} games tonight", "Win chances from the HoopLife Elo model.", bg="paint"))
    paper = r.on_paper()
    paper.text((80, 300), "THE ODDS", "jersey", 110, A.PAINT, anchor="ls")
    paper.double_rule(340, x0=80, x1=RW - 80)
    pimg = paper.img
    rows = s["games"]
    rh = min(250, 1250 / len(rows))

    def odds(t, dur):
        art = A.Art(pimg, scale=1)
        for i, g in enumerate(rows):
            k = ease((t - 0.12 * i) / 0.6)
            if k <= 0:
                continue
            y = 400 + rh * i
            cs = min(52, rh * 0.3)
            A.chip(art, (80, y + rh * 0.3), g["away"], P.colors(g["away"])[0], size=cs)
            A.chip(art, (RW - 80, y + rh * 0.3), g["home"], P.colors(g["home"])[0], size=cs, anchor="r")
            art.text((RW / 2, y + rh * 0.3), f"{g['tip']} ET", "cond-b", min(44, rh * 0.26), A.MUTED, anchor="mm")
            pa = 0.5 + (1 - g["p_home"] - 0.5) * k
            mid = 80 + (RW - 160) * pa
            bh = min(64, rh * 0.26)
            yb = y + rh * 0.66
            art.rect((80, yb - bh / 2, mid, yb + bh / 2), fill=P.colors(g["away"])[0])
            art.rect((mid, yb - bh / 2, RW - 80, yb + bh / 2), fill=P.colors(g["home"])[0])
            if k >= 1:
                art.text((92, yb + 1), f"{round((1 - g['p_home']) * 100)}%", "cond-x", bh * 0.85, A.on(P.colors(g["away"])[0]), anchor="lm")
                art.text((RW - 92, yb + 1), f"{round(g['p_home'] * 100)}%", "cond-x", bh * 0.85, A.on(P.colors(g["home"])[0]), anchor="rm")
        return art
    r.add(0.12 * len(rows) + 2.6, odds)

    f = s["flip"]
    ca, cb = P.colors(f["away"])[0], P.colors(f["home"])[0]

    def flip(t, dur):
        art = A.Art(Image.new("RGB", (RW, RH), ca), scale=1)
        art.rect((0, RH / 2, RW, RH), fill=cb)
        art.text((RW / 2, 260), "COIN FLIP OF THE NIGHT", "cond-x", 50, A.on(ca), anchor="mm", spacing=5)
        k = ease(t / 1.0)
        art.text((RW / 2, 640), P.nick(f["away"]).upper(), "jersey", art.fit(P.nick(f["away"]).upper(), "jersey", 120, RW - 160), A.on(ca), anchor="ms")
        art.text((RW / 2, 860), f"{round((1 - f['p_home']) * 100 * k)}%", "jersey", 200, A.on(ca), anchor="ms")
        art.text((RW / 2, 1240), f"{round(f['p_home'] * 100 * k)}%", "jersey", 200, A.on(cb), anchor="ms")
        art.text((RW / 2, 1420), P.nick(f["home"]).upper(), "jersey", art.fit(P.nick(f["home"]).upper(), "jersey", 120, RW - 160), A.on(cb), anchor="ms")
        A.ball(art, RW / 2, RH / 2, 70 * (0.6 + 0.4 * abs(math.cos(t * 6))))
        return art
    r.add(2.6, flip)
    r.end_card("Odds for every game")
    return r


# ==================== URETIM VE ONBELLEK ====================

BUILDERS = {"recap": reel_recap, "countdown": reel_countdown, "duel": reel_duel, "slate": reel_slate}
CAPTIONS = {
    "recap": lambda day: "Last night in the NBA, in fifteen seconds. Player of the night, the upset our model missed, every final.",
    "countdown": lambda day: "Stat of the day, counted down from five to one.",
    "duel": lambda day: "Two players, seven stats, one winner.",
    "slate": lambda day: "Tonight's games and our model's odds. Who are you taking in the coin flip?",
}
_CACHE = {}
_BUSY = {}
_LOCK = threading.Lock()
_DIR = os.path.join(tempfile.gettempdir(), "hl_reels")


def kind_for(day):
    return WEEK[day.weekday()]


def _caption(kind, day, extra=""):
    lines = [CAPTIONS[kind](day)]
    if extra:
        lines += ["", extra]
    lines += ["", "Box scores, player stats and playoff odds: link in bio.", "", "#NBA #NBAStats #Basketball #NBAReels"]
    return "\n".join(lines)


def _produce(day):
    kind = kind_for(day)
    order = [kind] + [k for k in ("countdown", "duel", "slate", "recap") if k != kind]
    for k in order:
        try:
            reel = BUILDERS[k](day)
        except Exception as exc:
            print(f"reel {k} failed: {exc}")
            reel = None
        if reel:
            extra = ""
            if k == "countdown":
                s = P.stat_data(day)
                extra = f"{s['title']}: " + ", ".join(f"{i}. {x['name']} {x['shown']}" for i, x in enumerate(s["top"], 1)) if s else ""
            elif k == "duel":
                d = F.duel_data(day)
                extra = f"{d['a']['name']} vs {d['b']['name']}, the top two in {d['cat']['title'].lower()}." if d else ""
            return {"kind": k, "video": reel.render(), "caption": _caption(k, day, extra), "title": f"Reel: {k}"}
    return None


def get(day, wait=False):
    """Hazir reel {kind, video, caption} ya da None. Yoksa arka planda uretmeye baslar."""
    key = day.isoformat()
    with _LOCK:
        hit = _CACHE.get(key)
        if hit:
            return hit
        busy = _BUSY.get(key)
    path = os.path.join(_DIR, f"{key}.mp4")
    if os.path.exists(path) and os.path.exists(path + ".txt"):
        try:
            with open(path, "rb") as f, open(path + ".txt", encoding="utf-8") as c:
                kind, _, caption = c.read().partition("\n")
                hit = {"kind": kind, "video": f.read(), "caption": caption, "title": f"Reel: {kind}"}
            with _LOCK:
                _CACHE[key] = hit
            return hit
        except OSError:
            pass
    if busy and busy.is_alive():
        if wait:
            busy.join()
            return _CACHE.get(key)
        return None

    def run():
        t0 = time.time()
        try:
            out = _produce(day)
        except Exception as exc:
            print(f"reel failed: {exc}")
            out = None
        if out:
            os.makedirs(_DIR, exist_ok=True)
            with open(path, "wb") as f:
                f.write(out["video"])
            with open(path + ".txt", "w", encoding="utf-8") as f:
                f.write(out["kind"] + "\n" + out["caption"])
            with _LOCK:
                _CACHE[key] = out
                for k in [k for k in _CACHE if k < (day - timedelta(days=3)).isoformat()]:
                    _CACHE.pop(k, None)
            print(f"reel {key} {out['kind']}: {len(out['video']) // 1024} KB in {time.time() - t0:.0f}s")

    th = threading.Thread(target=run, daemon=True, name=f"reel-{key}")
    with _LOCK:
        _BUSY[key] = th
    th.start()
    if wait:
        th.join()
        return _CACHE.get(key)
    return None
