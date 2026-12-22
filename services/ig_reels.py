"""
Instagram Reels: gunde bir dikey video (1080x1920, 30 kare/sn, ~12 sn, sessiz ses izi; muzik Instagram'da eklenir).

Ilk saniyede kanca: soru ("Who is #1...?", "Who did this last night?") ve karanlik siluet; "Comment your guess"
cikartmasi; sonunda flas, yakinlasan fotograf, ekran sarsintisi, konfeti ile acilis. Ustte ilerleme cubugu,
takim renginde akan seritler, sayilar ekrana carparak gelir, sert kesmeler. Son kare basa baglanir (dongu).

Format haftanin gunune gore doner (her biri haftada iki kez, pazar bir kez slate):
  recap      Dun gecenin en iyi performansi: once sayilar ve siluet, sonra kim oldugu; modelin surprizi (ibre)
  countdown  Gunun istatistiginde 5'ten 1'e; 1 numara sona kadar siluet
  duel       Iki oyuncu, yedi tur: her istatistik bir tur, skor tabelasi, kazanan
  slate      Bu gecenin maclari ve modelin yazi-turasi

Video sitenin sunucusunda URETILMEZ (Python kilidi yuzunden site dakikalarca yavasliyordu): GitHub Actions her gun
scripts/make_reel.py ile uretir ve /api/ig/reel'e yukler; site veritabanindan (app_settings "ig_reel:{gun}") sunar.
"""
import math
import os
import random
import subprocess
import tempfile
import threading
from datetime import timedelta

from PIL import Image, ImageDraw, ImageFilter

from services import ig_art as A
from services import ig_formats as F
from services import ig_posts as P

RW, RH, FPS = 1080, 1920, 30
WEEK = {0: "recap", 1: "countdown", 2: "duel", 3: "recap", 4: "countdown", 5: "duel", 6: "slate"}
HANDLE = "@HOOPLIFENBA"
DARK = (10, 18, 32)
BLACK = (0, 0, 0)
SAFE_R = 920            # sag kenarda Instagram dugmeleri var
SAFE_B = 1520           # altta aciklama ve dugmeler


# ==================== HAREKET ====================

def clamp(t):
    return max(0.0, min(1.0, t))


def ease(t):
    return 1 - (1 - clamp(t)) ** 3


def back(t):
    t = clamp(t)
    c = 1.9
    return 1 + (c + 1) * (t - 1) ** 3 + c * (t - 1) ** 2


def slam(t, dur=0.22, big=1.7):
    """Ekrana carpma: buyukten normale, hafif tasarak."""
    return big - (big - 1) * back(t / dur)


def shake(t, t0, amp=26, decay=7.0):
    if t < t0:
        return 0, 0
    k = amp * math.exp(-(t - t0) * decay)
    return int(k * math.sin((t - t0) * 61)), int(k * math.cos((t - t0) * 47))


# ==================== GORSEL PARCALAR ====================

_SRC = {}


def _src(pid):
    if pid not in _SRC:
        _SRC[pid] = P.headshot(pid)
    return _SRC[pid]


def photo(pid, height):
    img = _src(pid)
    if not img:
        return None
    return img.resize((max(1, int(img.width * height / img.height)), int(height)), Image.LANCZOS)


def silhouette(img, rim=A.BALL, fill=(4, 8, 16)):
    """Karanlik siluet, kenarinda renkli parlama."""
    a = img.getchannel("A")
    out = Image.new("RGBA", img.size, (0, 0, 0, 0))
    glow = a.filter(ImageFilter.MaxFilter(15)).filter(ImageFilter.GaussianBlur(6))
    out.paste(Image.new("RGBA", img.size, rim + (255,)), (0, 0), glow)
    body = Image.new("RGBA", img.size, fill + (255,))
    out.paste(body, (0, 0), a)
    return out


def scaled(img, s):
    if abs(s - 1) < 0.01:
        return img
    return img.resize((max(1, int(img.width * s)), max(1, int(img.height * s))), Image.BILINEAR)


def paste_c(canvas, img, cx, bottom, s=1.0):
    """Alt-orta hizali, olcekli yapistir."""
    im = scaled(img, s)
    canvas.paste(im, (int(cx - im.width / 2), int(bottom - im.height)), im)


class Stripes:
    """Takim renginde, capraz akan hiz seritleri + kenar karartmasi."""

    def __init__(self, color):
        self.color = color
        light = tuple(min(255, int(v * 0.86 + 255 * 0.14)) for v in color) if A.lum(color) < 0.5 else A.shade(color, 0.9)
        pat = Image.new("RGB", (RW + 400, RH), color)
        d = ImageDraw.Draw(pat)
        for x in range(-RH, RW + 400, 200):
            d.polygon([(x, RH), (x + 90, RH), (x + 90 + RH * 0.45, 0), (x + RH * 0.45, 0)], fill=light)
        self.pat = pat

    def frame(self, t):
        off = int((t * 260) % 200)
        img = self.pat.crop((off, 0, off + RW, RH))
        img.paste(BLACK, (0, 0), _vignette())
        return img


_VIG = {}


def _vignette():
    if "v" not in _VIG:
        m = Image.radial_gradient("L").resize((RW, RH))
        _VIG["v"] = m.point(lambda v: int(min(255, max(0, (v - 90) * 1.1))))
    return _VIG["v"]


def spotlight():
    if "s" not in _VIG:
        img = Image.new("RGB", (RW, RH), DARK)
        glow = Image.radial_gradient("L").resize((RW, int(RH * 0.9))).point(lambda v: int(max(0, 150 - v)))
        layer = Image.new("RGB", glow.size, (44, 74, 120))
        img.paste(layer, (0, int(RH * 0.18)), glow)
        _VIG["s"] = img
    return _VIG["s"].copy()


def headline(art, text, t, start, y, size=118, color=A.WHITE, per=0.08, max_w=RW - 140, stroke=7):
    """Kelime kelime carparak gelen baslik (ortali). Son satirin altinin y'sini doner."""
    lines = art.wrap(text, "jersey", size, max_w)
    while len(lines) > 3 and size > 60:
        size -= 8
        lines = art.wrap(text, "jersey", size, max_w)
    size = min(size, min(art.fit(ln, "jersey", size, max_w) for ln in lines))
    lh = size * 1.02
    k = 0
    for li, ln in enumerate(lines):
        words = ln.split()
        widths = [art.tw(w, "jersey", size) for w in words]
        space = art.tw(" ", "jersey", size)
        x = RW / 2 - (sum(widths) + space * (len(words) - 1)) / 2
        for w, ww in zip(words, widths):
            appear = start + k * per
            k += 1
            if t >= appear:
                sc = slam(t - appear, 0.2, 1.5)
                art.text((x + ww / 2, y + li * lh), w, "jersey", size * sc, color, anchor="ms",
                         stroke=stroke, stroke_fill=BLACK)
            x += ww + space
    return y + (len(lines) - 1) * lh


def sticker(art, text, cy, t, start, color=A.BALL):
    if t < start:
        return
    sc = slam(t - start, 0.25, 1.6)
    size = 44 * sc
    tw = art.tw(text, "cond-x", size, spacing=2)
    cy = cy + math.sin(t * 9) * 5
    art.rect((RW / 2 - tw / 2 - 34, cy - size * 0.75, RW / 2 + tw / 2 + 34, cy + size * 0.75), fill=A.WHITE, radius=18,
             outline=color, width=6)
    art.text((RW / 2, cy + 2), text, "cond-x", size, A.INK, anchor="mm", spacing=2)


def confetti(img, t, t0, seed="c"):
    if t < t0:
        return
    rng = random.Random(seed)
    d = ImageDraw.Draw(img)
    tt = t - t0
    for _ in range(90):
        x = rng.uniform(0, RW) + rng.uniform(-260, 260) * tt
        y = -60 + rng.uniform(300, 900) * tt + 700 * tt * tt - rng.uniform(0, 500)
        if y > RH or y < -40:
            continue
        col = rng.choice((A.BALL, A.WHITE, A.PEACH, (255, 214, 64)))
        s = rng.uniform(8, 18)
        a = rng.uniform(0, 6) + tt * rng.uniform(4, 10)
        pts = [(x + s * math.cos(a + q), y + s * 0.5 * math.sin(a + q)) for q in (0, 1.57, 3.14, 4.71)]
        d.polygon(pts, fill=col)


def flash(img, t, t0, dur=0.14):
    if t0 <= t < t0 + dur:
        return Image.blend(img, Image.new("RGB", img.size, A.WHITE), 1 - (t - t0) / dur)
    return img


def shaken(img, t, t0, amp=26):
    dx, dy = shake(t, t0, amp)
    if not dx and not dy:
        return img
    out = Image.new("RGB", img.size, img.getpixel((5, 5)))
    out.paste(img, (dx, dy))
    return out


def stat_slam(art, value, label, cx, y, t, start, size=150, color=A.WHITE):
    if t < start:
        return
    sc = slam(t - start, 0.22, 1.8)
    art.text((cx, y), value, "jersey", size * sc, color, anchor="ms", stroke=8, stroke_fill=BLACK)
    if t > start + 0.12:
        art.text((cx, y + 52), label, "cond-x", 36, A.PEACH, anchor="ms", spacing=3, stroke=3, stroke_fill=BLACK)


def name_block(art, name, team, y, t, start, color=A.WHITE):
    if t < start:
        return
    k = ease((t - start) / 0.3)
    first = " ".join(w for w in name.split()[:-1] if w not in P.SUFFIX).upper()
    last = P.surname(name).upper()
    x = 70 - 500 * (1 - k)
    if first:
        art.text((x, y), first, "cond-x", 50, A.PEACH, anchor="ls", spacing=3, stroke=3, stroke_fill=BLACK)
    size = art.fit(last, "jersey", 130, SAFE_R - 80)
    art.text((x - 4, y + size * 0.95), last, "jersey", size, color, anchor="ls", stroke=7, stroke_fill=BLACK)
    if team and t > start + 0.15:
        A.chip(art, (x, y + size * 0.95 + 50), team, P.colors(team)[0], size=38)


# ==================== MOTOR ====================

class Reel:
    def __init__(self, seed):
        self.scenes = []
        self.t = 0.0
        self.seed = seed

    def add(self, dur, fn):
        self.scenes.append((self.t, dur, fn))
        self.t += dur

    def frame(self, t):
        img = None
        for i, (start, dur, fn) in enumerate(self.scenes):
            if t < start + dur or i == len(self.scenes) - 1:
                out = fn(min(t - start, dur), dur)
                img = out.img if isinstance(out, A.Art) else out
                break
        img = img.convert("RGB")
        d = ImageDraw.Draw(img, "RGBA")
        d.rounded_rectangle((40, 44, RW - 40, 54), radius=5, fill=(255, 255, 255, 70))      # ilerleme cubugu
        d.rounded_rectangle((40, 44, 40 + (RW - 80) * clamp(t / self.t), 54), radius=5, fill=(255, 255, 255, 235))
        d.text((42, 74), HANDLE, font=A.font("cond-x", 30), fill=(255, 255, 255, 220), stroke_width=2, stroke_fill=(0, 0, 0, 160))
        return img

    def render(self):
        import imageio_ffmpeg
        fd, path = tempfile.mkstemp(suffix=".mp4")
        os.close(fd)
        cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error",
               "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{RW}x{RH}", "-r", str(FPS), "-i", "-",
               "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100", "-shortest",
               "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", path]
        nice = (lambda: os.nice(10)) if os.name == "posix" else None
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, preexec_fn=nice)
        try:
            for i in range(int(self.t * FPS)):
                proc.stdin.write(self.frame(i / FPS).tobytes())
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

    def outro(self, line):
        st = Stripes(A.PAINT)

        def fn(t, dur):
            art = A.Art(st.frame(t), scale=1)
            art.text((RW / 2, 640), "FOLLOW", "jersey", 150 * slam(t, 0.25, 1.6), A.WHITE, anchor="ms", stroke=8, stroke_fill=BLACK)
            if t > 0.15:
                for k, ln in enumerate(art.wrap(line.upper(), "cond-x", 52, RW - 200)):
                    art.text((RW / 2, 740 + k * 62), ln, "cond-x", 52, A.PEACH, anchor="ms", spacing=3, stroke=3, stroke_fill=BLACK)
            if t > 0.3:
                art.text((RW / 2, 1010), HANDLE, "jersey", 92 * slam(t - 0.3, 0.2, 1.5), A.BALL, anchor="ms", stroke=7, stroke_fill=BLACK)
            A.ball(art, RW / 2, 1300 - abs(math.sin(t * 6)) * 180, 58)
            return art
        self.add(1.4, fn)


# ==================== GERI SAYIM ====================

HOOKS = {
    "ts": "Who is the most efficient scorer in the NBA?",
    "stocks": "Who leads the NBA in steals plus blocks?",
    "astto": "The safest passer in the NBA is...",
    "pps": "Nobody scores more per shot than...",
    "ftr": "Who lives at the free throw line?",
    "tp": "The deadliest shooter in the NBA right now",
    "greb": "The guard who rebounds like a big man",
    "bigast": "The best passing big in the NBA",
    "p36": "The bench scorer nobody talks about",
    "gblk": "A guard who blocks shots like a center",
    "dd": "The double-double king this season",
    "lowto": "He never turns it over. Guess who.",
}


def reel_countdown(day):
    s = P.stat_data(day)
    if not s:
        return None
    hero = s["top"][0]
    hero_img = photo(hero["id"], 840)
    hero_big = photo(hero["id"], 1240)
    hero_sil = silhouette(hero_big) if hero_big else None
    r = Reel(day.isoformat() + "-cd")
    hook = HOOKS.get(s["key"], f"Who is number one in {s['title'].lower()}?")

    def intro(t, dur):
        img = spotlight()
        if hero_sil:
            paste_c(img, hero_sil, RW / 2, RH + 30, 1.0 + 0.04 * t)
        art = A.Art(img, scale=1)
        art.text((RW / 2, 230), "STAT OF THE DAY", "cond-x", 40, A.PEACH, anchor="ms", spacing=6)
        headline(art, hook.upper(), t, 0.05, 380, size=112)
        if t > 1.1:
            art.text((RW / 2, 1210), s["sub"], "sans-s", art.fit(s["sub"], "sans-s", 36, RW - 160), A.WHITE, anchor="ms", stroke=3, stroke_fill=BLACK)
        sticker(art, "COMMENT YOUR GUESS FOR #1", 1340, t, 1.0)
        return art
    r.add(2.4, intro)

    for rank in range(5, 1, -1):
        p = s["top"][rank - 1]
        col = P.colors(p["team"])[0]
        st = Stripes(col)
        ph = photo(p["id"], 760)

        def fn(t, dur, p=p, st=st, ph=ph, rank=rank):
            img = st.frame(t)
            if ph:
                paste_c(img, ph, 520 + 300 * (1 - ease(t / 0.25)), 1230, 1.0 + 0.12 * (1 - ease(t / 0.35)))
            art = A.Art(img, scale=1)
            art.text((60, 400), f"#{rank}", "jersey", 200 * slam(t, 0.2, 1.6), A.WHITE, anchor="ls", stroke=9, stroke_fill=BLACK)
            stat_slam(art, p["shown"], "", SAFE_R - 150, 360, t, 0.25, size=110)
            name_block(art, p["name"], p["team"], 1290, t, 0.15)
            return art
        r.add(1.35, fn)

    col = P.colors(hero["team"])[0]
    st = Stripes(col)

    def number_one(t, dur):
        reveal = 1.0
        if t < reveal:
            img = spotlight()
            if hero_sil:
                paste_c(img, hero_sil, RW / 2 + math.sin(t * 40) * 6 * t, RH + 30, 0.96 + 0.05 * t)
            art = A.Art(img, scale=1)
            headline(art, "AND NUMBER ONE IS...", t, 0.0, 400, size=120, per=0.12)
            return art
        tt = t - reveal
        img = st.frame(t)
        if hero_img:
            paste_c(img, hero_img, RW / 2 + 40, 1250, 1.0 + 0.35 * (1 - ease(tt / 0.3)))
        confetti(img, t, reveal, hero["id"])
        art = A.Art(img, scale=1)
        art.text((60, 400), "#1", "jersey", 210 * slam(tt, 0.2, 1.8), A.BALL, anchor="ls", stroke=10, stroke_fill=BLACK)
        stat_slam(art, hero["shown"], s["title"].upper(), SAFE_R - 170, 330, tt, 0.3, size=120, color=A.BALL)
        name_block(art, hero["name"], hero["team"], 1290, tt, 0.2)
        out = shaken(art.img, t, reveal)
        return flash(out, t, reveal)
    r.add(3.6, number_one)
    r.outro("for a new NBA stat every day")
    return r


# ==================== DUN GECE ====================

def reel_recap(day):
    data = P.recap_data(day - timedelta(days=1))
    if data.get("pending") or not data["games"] or not data["top"]:
        return None
    p = data["top"][0]
    img_full = photo(p["id"], 800)
    big = photo(p["id"], 1240)
    sil = silhouette(big) if big else None
    blocks = P.stat_blocks(p)
    r = Reel(day.isoformat() + "-rc")

    def hook(t, dur):
        img = spotlight()
        if sil:
            paste_c(img, sil, RW / 2, RH + 30, 1.0 + 0.04 * t)
        art = A.Art(img, scale=1)
        art.text((RW / 2, 230), "LAST NIGHT", "cond-x", 42, A.PEACH, anchor="ms", spacing=6)
        cw = (SAFE_R - 80) / 3
        for i, (k, v) in enumerate(blocks):
            stat_slam(art, str(v), {"3PM": "THREES"}.get(k, P.STAT_WORDS[k].upper()), 80 + cw * i + cw / 2, 430, t, 0.1 + 0.28 * i, size=150)
        if t > 1.0:
            headline(art, "WHO DID THIS LAST NIGHT?", t, 1.0, 680, size=104)
        sticker(art, "COMMENT YOUR GUESS", 1380, t, 1.5)
        return art
    r.add(2.8, hook)

    col = P.colors(p["team"])[0]
    st = Stripes(col)

    def reveal(t, dur):
        img = st.frame(t)
        if img_full:
            paste_c(img, img_full, RW / 2, 1230, 1.0 + 0.3 * (1 - ease(t / 0.3)))
        confetti(img, t, 0.0, p["id"])
        art = A.Art(img, scale=1)
        cw = (SAFE_R - 80) / 3
        for i, (k, v) in enumerate(blocks):
            art.text((80 + cw * i + cw / 2, 290), str(v), "jersey", 100, A.WHITE, anchor="ms", stroke=7, stroke_fill=BLACK)
            art.text((80 + cw * i + cw / 2, 332), k, "cond-x", 30, A.PEACH, anchor="ms", spacing=3, stroke=3, stroke_fill=BLACK)
        name_block(art, p["name"], None, 1270, t, 0.15)
        if t > 0.5:
            res = f"{P.nick(p['team']).upper()} {p['own']}, {P.nick(p['opp']).upper()} {p['oppsc']}"
            art.text((70, 1500), res, "cond-x", art.fit(res, "cond-x", 46, SAFE_R - 80, spacing=2), A.WHITE, anchor="ls", spacing=2, stroke=3, stroke_fill=BLACK)
        return flash(shaken(art.img, t, 0.0), t, 0.0)
    r.add(2.6, reveal)

    m = data["model"]
    if m and m["upset"]:
        u = m["upset"]
        pct = u["win_p"]
        stamp_img = A.stamp(["UPSET", f"THEY WON {max(u['hs'], u['as'])}-{min(u['hs'], u['as'])}"], color=A.BALL, angle=-9, size=70)
        stamp_img = stamp_img.resize((stamp_img.width // A.S, stamp_img.height // A.S), Image.LANCZOS)

        def upset(t, dur):
            img = spotlight()
            art = A.Art(img, scale=1)
            headline(art, f"OUR MODEL GAVE THE {P.nick(u['winner']).upper()}", t, 0.0, 330, size=100)
            cx, cy, rad = RW / 2, 1020, 330
            box = (cx - rad, cy - rad, cx + rad, cy + rad)
            art.arc(box, 180, 360, (70, 90, 120), 46)
            k = ease((t - 0.5) / 0.9)
            art.arc(box, 180, 180 + 180 * pct * k, A.BALL, 46)
            ang = math.pi + math.pi * pct * k
            art.line([(cx, cy), (cx + (rad - 70) * math.cos(ang), cy + (rad - 70) * math.sin(ang))], A.WHITE, 12)
            art.ellipse((cx - 22, cy - 22, cx + 22, cy + 22), fill=A.WHITE)
            art.text((cx, cy + 170), f"{round(pct * 100 * k)}%", "jersey", 170, A.WHITE, anchor="ms", stroke=8, stroke_fill=BLACK)
            where = f"AT THE {P.nick(u['loser']).upper()}" if not u["winner_home"] else f"VS THE {P.nick(u['loser']).upper()}"
            art.text((cx, cy + 240), where, "cond-x", 46, A.PEACH, anchor="ms", spacing=3)
            out = art.img
            if t > 1.6:
                s2 = slam(t - 1.6, 0.18, 2.2)
                sti = scaled(stamp_img, s2)
                out.paste(sti, (int(cx - sti.width / 2), int(1440 - sti.height / 2)), sti)
            return shaken(out, t, 1.6, 22)
        r.add(3.2, upset)

    r.outro("for every NBA night in 15 seconds")
    return r


# ==================== DUELLO ====================

def reel_duel(day):
    d = F.duel_data(day)
    if not d:
        return None
    a, b = d["a"], d["b"]
    ca, cb = P.colors(a["team"])[0], P.colors(b["team"])[0]
    pa, pb = photo(a["id"], 600), photo(b["id"], 600)
    sa_img, sb_img = Stripes(ca), Stripes(cb)
    r = Reel(day.isoformat() + "-du")

    def intro(t, dur):
        left, right = sa_img.frame(t), sb_img.frame(t)
        img = left.copy()
        mask = Image.new("L", (RW, RH), 0)
        cut = ease(t / 0.3)
        ImageDraw.Draw(mask).polygon([(RW, 0), (RW, RH), (RW * (1 - 0.5 * cut) - 130, RH), (RW * (1 - 0.5 * cut) + 130, 0)], fill=255)
        img.paste(right, (0, 0), mask)
        k = ease((t - 0.1) / 0.35)
        if pa:
            img.paste(pa, (int(-60 - 500 * (1 - k)), int(1010 - pa.height)), pa)
        if pb:
            img.paste(pb, (int(RW - pb.width + 60 + 500 * (1 - k)), int(1460 - pb.height)), pb)
        art = A.Art(img, scale=1)
        headline(art, "WHO'S BETTER?", t, 0.0, 230, size=104)
        art.text((60, 1070), P.surname(a["name"]).upper(), "jersey", art.fit(P.surname(a["name"]).upper(), "jersey", 92, 520), A.WHITE, anchor="ls", stroke=6, stroke_fill=BLACK)
        art.text((SAFE_R, 1530), P.surname(b["name"]).upper(), "jersey", art.fit(P.surname(b["name"]).upper(), "jersey", 92, 520), A.WHITE, anchor="rs", stroke=6, stroke_fill=BLACK)
        s = back((t - 0.45) / 0.3)
        if s > 0:
            rr = 105 * s
            art.ellipse((RW / 2 - rr, 1170 - rr, RW / 2 + rr, 1170 + rr), fill=A.BALL, outline=A.WHITE, width=8)
            art.text((RW / 2, 1172), "VS", "jersey", max(1, int(86 * s)), A.WHITE, anchor="mm")
        sticker(art, "COMMENT YOUR PICK", 1660 - 260, t, 1.1)
        return art
    r.add(2.3, intro)

    da, db_ = P.face_disc(_src(a["id"]), 150 / A.S) if _src(a["id"]) else None, P.face_disc(_src(b["id"]), 150 / A.S) if _src(b["id"]) else None
    rows = d["rows"]
    per = 0.78

    def rounds(t, dur):
        i = min(int(t / per), len(rows) - 1)
        tt = t - i * per
        row = rows[i]
        sa = sum(1 for x in rows[:i] if x["win"] == "a") + (1 if row["win"] == "a" and tt > 0.5 else 0)
        sb = sum(1 for x in rows[:i] if x["win"] == "b") + (1 if row["win"] == "b" and tt > 0.5 else 0)
        img = spotlight()
        if da:
            img.paste(da, (80, 170), da)
        if db_:
            img.paste(db_, (SAFE_R - 150, 170), db_)
        art = A.Art(img, scale=1)
        art.text((155, 380), P.surname(a["name"]).upper(), "cond-x", 38, A.WHITE, anchor="ms", spacing=2)
        art.text((SAFE_R - 75, 380), P.surname(b["name"]).upper(), "cond-x", 38, A.WHITE, anchor="ms", spacing=2)
        art.text(((155 + SAFE_R - 75) / 2, 300), f"{sa} - {sb}", "jersey", 120, A.BALL, anchor="ms", stroke=6, stroke_fill=BLACK)
        art.text((RW / 2 - 40, 620), f"ROUND {i + 1}", "cond-x", 44, A.PEACH, anchor="ms", spacing=5)
        art.text((RW / 2 - 40, 760), row["k"], "jersey", 130 * slam(tt, 0.18, 1.5), A.WHITE, anchor="ms", stroke=7, stroke_fill=BLACK)
        k = ease(tt / 0.45)
        for side, cx in (("a", 270), ("b", SAFE_R - 190)):
            v = row["va"] if side == "a" else row["vb"]
            txt = f"{v * k:.1f}"
            won = row["win"] == side and tt > 0.5
            art.text((cx, 1060), txt, "jersey", 140 * (slam(tt - 0.5, 0.16, 1.4) if won else 1), A.BALL if won else A.WHITE, anchor="ms", stroke=7, stroke_fill=BLACK)
            if won:
                art.d.polygon([(cx - 60, 860), (cx - 60, 800), (cx - 30, 830), (cx, 790), (cx + 30, 830), (cx + 60, 800), (cx + 60, 860)], fill=(255, 214, 64))
        return art
    r.add(per * len(rows), rounds)

    sa, sb = d["score"]
    lead = a if sa > sb else b if sb > sa else None
    win = lead or a
    stw = Stripes(P.colors(win["team"])[0])
    wimg = photo(win["id"], 780)

    def verdict(t, dur):
        img = stw.frame(t)
        if wimg:
            paste_c(img, wimg, RW / 2 - 40, 1320, 1.0 + 0.3 * (1 - ease(t / 0.3)))
        confetti(img, t, 0.0, win["id"])
        art = A.Art(img, scale=1)
        headline(art, f"{P.surname(win['name']).upper()} WINS {max(sa, sb)}-{min(sa, sb)}" if lead else f"DEAD EVEN {sa}-{sb}", t, 0.05, 280, size=104)
        if t > 0.6:
            art.text((RW / 2 - 40, 1440), "AGREE?", "jersey", 110 * slam(t - 0.6, 0.2, 1.6), A.WHITE, anchor="ms", stroke=7, stroke_fill=BLACK)
        return flash(shaken(art.img, t, 0.0), t, 0.0)
    r.add(2.2, verdict)
    r.outro("for a new NBA stat every day")
    return r


# ==================== BU GECE ====================

def reel_slate(day):
    s = F.slate_data(day)
    if not s:
        return None
    r = Reel(day.isoformat() + "-sl")
    f = s["flip"]

    def hook(t, dur):
        art = A.Art(spotlight(), scale=1)
        headline(art, f"{len(s['games'])} GAMES TONIGHT. ONE IS A COIN FLIP.", t, 0.0, 420, size=118)
        w = abs(math.cos(t * 7)) * 170 + 6
        art.ellipse((RW / 2 - w, 1080 - 170, RW / 2 + w, 1080 + 170), fill=(255, 196, 60), outline=(150, 100, 10), width=10)
        return art
    r.add(2.2, hook)

    rows = s["games"]
    rh = min(260, 1150 / len(rows))

    def odds(t, dur):
        art = A.Art(spotlight(), scale=1)
        art.text((RW / 2, 260), "WIN CHANCES · HOOPLIFE MODEL", "cond-x", 40, A.PEACH, anchor="ms", spacing=4)
        for i, g in enumerate(rows):
            k = ease((t - 0.08 * i) / 0.5)
            if k <= 0:
                continue
            y = 340 + rh * i
            cs = min(56, rh * 0.24)
            ca_, cb_ = P.colors(g["away"])[0], P.colors(g["home"])[0]
            A.chip(art, (70, y + rh * 0.28), g["away"], ca_, size=cs)
            A.chip(art, (SAFE_R, y + rh * 0.28), g["home"], cb_, size=cs, anchor="r")
            art.text((RW / 2 - 70, y + rh * 0.28), f"{g['tip']} ET", "cond-b", min(40, rh * 0.24), A.WHITE, anchor="mm")
            pa = 0.5 + (1 - g["p_home"] - 0.5) * k
            mid = 70 + (SAFE_R - 70) * pa
            bh = min(72, rh * 0.3)
            yb = y + rh * 0.66
            art.rect((70, yb - bh / 2, mid, yb + bh / 2), fill=ca_)
            art.rect((mid, yb - bh / 2, SAFE_R, yb + bh / 2), fill=cb_)
            if k >= 1:
                art.text((84, yb + 1), f"{round((1 - g['p_home']) * 100)}%", "cond-x", bh * 0.85, A.on(ca_), anchor="lm")
                art.text((SAFE_R - 14, yb + 1), f"{round(g['p_home'] * 100)}%", "cond-x", bh * 0.85, A.on(cb_), anchor="rm")
        return art
    r.add(0.08 * len(rows) + 2.0, odds)

    ca, cb = P.colors(f["away"])[0], P.colors(f["home"])[0]
    s1, s2 = Stripes(ca), Stripes(cb)

    def flip(t, dur):
        img = s1.frame(t)
        img.paste(s2.frame(t).crop((0, RH // 2, RW, RH)), (0, RH // 2))
        art = A.Art(img, scale=1)
        headline(art, "THE COIN FLIP", t, 0.0, 260, size=100)
        k = ease(t / 1.0)
        art.text((RW / 2 - 40, 640), P.nick(f["away"]).upper(), "jersey", art.fit(P.nick(f["away"]).upper(), "jersey", 120, SAFE_R - 100), A.WHITE, anchor="ms", stroke=7, stroke_fill=BLACK)
        art.text((RW / 2 - 40, 850), f"{round((1 - f['p_home']) * 100 * k)}%", "jersey", 190, A.WHITE, anchor="ms", stroke=8, stroke_fill=BLACK)
        art.text((RW / 2 - 40, 1230), f"{round(f['p_home'] * 100 * k)}%", "jersey", 190, A.WHITE, anchor="ms", stroke=8, stroke_fill=BLACK)
        art.text((RW / 2 - 40, 1400), P.nick(f["home"]).upper(), "jersey", art.fit(P.nick(f["home"]).upper(), "jersey", 120, SAFE_R - 100), A.WHITE, anchor="ms", stroke=7, stroke_fill=BLACK)
        w = abs(math.cos(t * 7)) * 80 + 4
        art.ellipse((RW / 2 - 40 - w, RH / 2 - 80, RW / 2 - 40 + w, RH / 2 + 80), fill=(255, 196, 60), outline=(150, 100, 10), width=6)
        sticker(art, "WHO YOU GOT?", 1520 - 30, t, 1.2)
        return art
    r.add(2.8, flip)
    r.outro("for tonight's odds every day")
    return r


# ==================== URETIM VE ONBELLEK ====================

BUILDERS = {"recap": reel_recap, "countdown": reel_countdown, "duel": reel_duel, "slate": reel_slate}
CAPTIONS = {
    "recap": lambda day: "Who did this last night? Guess before the reveal, then tell us in the comments.",
    "countdown": lambda day: "Guess number one before the reveal. Comment your pick.",
    "duel": lambda day: "Seven rounds, one winner. Who are you taking?",
    "slate": lambda day: "Tonight's games and our model's odds. Who wins the coin flip?",
}
_CACHE = {}
_LOCK = threading.Lock()


def kind_for(day):
    return WEEK[day.weekday()]


def _caption(kind, day, extra=""):
    lines = [CAPTIONS[kind](day)]
    if extra:
        lines += ["", extra]
    lines += ["", "Box scores, player stats and playoff odds: link in bio.", "", "#NBA #NBAStats #Basketball #NBAReels"]
    return "\n".join(lines)


def produce(day):
    """Gunun reel'ini cizip kodlar: {kind, video, caption}. AGIR: sitenin sunucusunda calistirma
    (Python kilidi yuzunden site yavaslar). GitHub Actions'ta scripts/make_reel.py ile calisir."""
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
            return {"kind": k, "video": reel.render(), "caption": _caption(k, day, extra)}
    return None


def store(day, kind, caption, video):
    """Hazir videoyu veritabanina yaz (sunucu yeniden baslasa da kalsin) ve bellege al."""
    import base64
    import json
    from services.database import db
    key = day.isoformat()
    item = {"kind": kind, "video": video, "caption": caption, "title": f"Reel: {kind}"}
    if db.available:
        db.set_setting(f"ig_reel:{key}", json.dumps({"kind": kind, "caption": caption,
                                                     "video": base64.b64encode(video).decode("ascii")}))
        for row in db.settings_like("ig_reel:", 30)[7:]:            # bir haftadan eskiler silinir
            db.set_setting(row["key"], "")
    with _LOCK:
        _CACHE[key] = item
    return item


def get(day):
    """Hazir reel {kind, video, caption, title} ya da None. Burada video URETILMEZ."""
    import base64
    import json
    from services.database import db
    key = day.isoformat()
    with _LOCK:
        hit = _CACHE.get(key)
    if hit:
        return hit
    raw = db.setting(f"ig_reel:{key}") if db.available else None
    if not raw:
        return None
    try:
        d = json.loads(raw)
        item = {"kind": d["kind"], "caption": d["caption"], "video": base64.b64decode(d["video"]), "title": f"Reel: {d['kind']}"}
    except (ValueError, KeyError):
        return None
    with _LOCK:
        _CACHE[key] = item
        for k in [k for k in _CACHE if k < (day - timedelta(days=3)).isoformat()]:
            _CACHE.pop(k, None)
    return item
