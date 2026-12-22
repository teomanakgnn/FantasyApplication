"""
Instagram gorselleri icin "Hardwood" cizim takimi (sitedeki Hardwood temasinin karsiligi).

Iki zemin: akcaagac parke (tohumlu, her gun biraz farkli tahta) ve baski kagidi (krem, ince lif ve
leke dokusu). Ustune duz baski gibi lacivert murekkep, top turuncusu, kalin/ince cift cizgi, takim
renginde forma. Golgeli yuvarlak kutu yigini yok: gazete spor sayfasi ve basili bulmaca dili.

Her sey 2 kat buyuklukte cizilip kucultulur (Pillow sekil kenarlarini yumusatmiyor; boylece kenarlar
temiz). Koordinatlar 1080x1350 uzerinden verilir.

Fotograf ya da logo kullanilmaz. Yazi tipleri depoda (assets/fonts, SIL OFL): Graduate (forma yazisi),
Saira Condensed, Work Sans.
"""
import io
import math
import os
import random
import zlib

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

W, H = 1080, 1350
S = 2
_FONTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "fonts")

PAINT = (23, 58, 99)
PAINT2 = (15, 44, 78)
BALL = (226, 103, 27)
BALL_DK = (160, 66, 12)
PEACH = (247, 185, 140)
CREAM = (250, 243, 230)
CREAM2 = (241, 230, 210)
INK = (36, 26, 18)
MUTED = (107, 84, 64)
DIM = (150, 128, 104)
RULE = (214, 198, 172)
GOOD = (29, 122, 70)
BAD = (184, 50, 42)
WHITE = (255, 255, 255)

_FILES = {"jersey": "Graduate-Regular.ttf", "cond": "SairaCondensed-SemiBold.ttf", "cond-b": "SairaCondensed-Bold.ttf",
          "cond-x": "SairaCondensed-ExtraBold.ttf", "sans": "WorkSans-400.ttf", "sans-m": "WorkSans-500.ttf",
          "sans-s": "WorkSans-600.ttf", "sans-b": "WorkSans-700.ttf"}
_CACHE = {}


def font(kind, px):
    key = (kind, int(px))
    if key not in _CACHE:
        try:
            _CACHE[key] = ImageFont.truetype(os.path.join(_FONTS, _FILES[kind]), int(px))
        except OSError:
            _CACHE[key] = ImageFont.load_default(int(px))
    return _CACHE[key]


# ==================== RENK ====================

def hexrgb(h, default=(120, 120, 120)):
    try:
        h = h.lstrip("#")
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    except (AttributeError, ValueError):
        return default


def lum(c):
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(v) for v in c[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def on(color):
    return WHITE if contrast(color, WHITE) >= contrast(color, INK) else INK


def trim(color, alt):
    return alt if alt and contrast(color, alt) >= 2.2 else on(color)


def shade(c, k):
    return tuple(max(0, min(255, int(v * k))) for v in c)


# ==================== ZEMINLER (1x uretilir, 2x'e buyutulur) ====================

def floor(seed, w=W, h=H):
    """Akcaagac parke: dikey tahtalar, kaydirilmis eklemler, soluk damar, ustte cila parlamasi."""
    rng = random.Random(f"floor-{seed}")
    img = Image.new("RGB", (w, h), (234, 211, 174))
    d = ImageDraw.Draw(img, "RGBA")
    tones = [(238, 216, 180), (233, 208, 168), (241, 222, 189), (229, 202, 161), (236, 213, 176), (231, 206, 166)]
    bw, x = 56, -rng.randint(0, 40)
    while x < w:
        y = -rng.randint(0, 700)
        while y < h:
            ln = rng.randint(420, 1100)
            base = rng.choice(tones)
            j = rng.randint(-5, 5)
            d.rectangle((x, y, x + bw - 1, y + ln - 1), fill=tuple(max(0, min(255, v + j)) for v in base))
            for _ in range(rng.randint(3, 6)):
                gx = x + rng.uniform(5, bw - 5)
                amp, ph, fr = rng.uniform(0.5, 2.4), rng.uniform(0, 6.3), rng.uniform(0.004, 0.014)
                pts = [(gx + amp * math.sin(yy * fr + ph), yy) for yy in range(y, y + ln, 10)]
                if len(pts) > 1:
                    d.line(pts, fill=(150, 98, 48, rng.randint(12, 26)), width=1)
            d.line((x, y + ln - 1, x + bw - 1, y + ln - 1), fill=(110, 70, 35, 60), width=2)
            y += ln
        d.line((x + bw - 1, 0, x + bw - 1, h), fill=(110, 70, 35, 44), width=2)
        x += bw
    sheen = Image.linear_gradient("L").resize((w, h)).point(lambda v: int(max(0, 70 - v * 0.45)))
    img.paste(Image.new("RGB", (w, h), (255, 248, 236)), (0, 0), sheen)
    return img


def paper(seed, w=W, h=H, tone=CREAM):
    """Baski kagidi: krem, ince gren, cok soluk buyuk lekeler, birkac lif."""
    rng = np.random.default_rng(zlib.crc32(f"paper-{seed}".encode()))
    grain = rng.normal(0, 3.2, (h, w))
    low = Image.fromarray(np.uint8(np.clip(rng.normal(128, 40, (h // 90 + 2, w // 90 + 2)), 0, 255))).resize((w, h), Image.BICUBIC)
    blot = (np.asarray(low, dtype=np.float32) - 128) / 128 * 4.5
    arr = np.asarray(Image.new("RGB", (w, h), tone), dtype=np.float32)
    arr += (grain + blot)[..., None]
    img = Image.fromarray(np.uint8(np.clip(arr, 0, 255)))
    d = ImageDraw.Draw(img, "RGBA")
    r = random.Random(f"fiber-{seed}")
    for _ in range(140):
        x, y = r.uniform(0, w), r.uniform(0, h)
        a, ln = r.uniform(0, math.pi), r.uniform(6, 22)
        d.line((x, y, x + math.cos(a) * ln, y + math.sin(a) * ln), fill=(120, 90, 60, r.randint(10, 26)), width=1)
    return img


# ==================== TUVAL ====================

class Art:
    """1080x1350 koordinatlarla cizer, ici 2 kat buyuk."""

    def __init__(self, base, mode="RGB", scale=S):
        self.s = scale
        self.w, self.h = base.size
        img = base.convert(mode)
        self.img = img.resize((self.w * scale, self.h * scale), Image.BICUBIC) if scale != 1 else img.copy()
        self.d = ImageDraw.Draw(self.img, "RGBA")

    def f(self, kind, size):
        return font(kind, size * self.s)

    def flat(self):
        """1x goruntu (RGB ya da RGBA)."""
        return self.img.resize((self.w, self.h), Image.LANCZOS) if self.s != 1 else self.img

    def tw(self, text, kind, size, spacing=0):
        return (self.d.textlength(text, font=self.f(kind, size)) + spacing * self.s * max(len(text) - 1, 0)) / self.s

    def fit(self, text, kind, size, max_w, min_size=14, spacing=0):
        while size > min_size and self.tw(text, kind, size, spacing) > max_w:
            size -= 1
        return size

    def text(self, xy, text, kind, size, fill, anchor="la", spacing=0, stroke=0, stroke_fill=None):
        x, y = xy
        fnt = self.f(kind, size)
        if not spacing:
            self.d.text((x * self.s, y * self.s), text, font=fnt, fill=fill, anchor=anchor,
                        stroke_width=int(stroke * self.s), stroke_fill=stroke_fill)
            return
        total = self.tw(text, kind, size, spacing)
        x = x - total / 2 if anchor[0] == "m" else x - total if anchor[0] == "r" else x
        for ch in text:
            self.d.text((x * self.s, y * self.s), ch, font=fnt, fill=fill, anchor="l" + anchor[1])
            x += self.d.textlength(ch, font=fnt) / self.s + spacing

    def wrap(self, text, kind, size, max_w):
        lines, cur = [], ""
        for w in text.split():
            nxt = (cur + " " + w).strip()
            if self.tw(nxt, kind, size) <= max_w or not cur:
                cur = nxt
            else:
                lines.append(cur)
                cur = w
        return lines + ([cur] if cur else [])

    def rect(self, box, fill=None, outline=None, width=1, radius=0):
        b = [v * self.s for v in box]
        if radius:
            self.d.rounded_rectangle(b, radius=radius * self.s, fill=fill, outline=outline, width=int(width * self.s))
        else:
            self.d.rectangle(b, fill=fill, outline=outline, width=int(width * self.s))

    def line(self, pts, fill, width=1):
        self.d.line([v * self.s for p in pts for v in p], fill=fill, width=max(1, int(width * self.s)), joint="curve")

    def ellipse(self, box, fill=None, outline=None, width=1):
        self.d.ellipse([v * self.s for v in box], fill=fill, outline=outline, width=int(width * self.s))

    def arc(self, box, a0, a1, fill, width=1):
        self.d.arc([v * self.s for v in box], a0, a1, fill=fill, width=int(width * self.s))

    def dashed_arc(self, box, a0, a1, fill, width, dash=16, gap=14):
        r = (box[2] - box[0]) / 2
        step, on_deg = math.degrees((dash + gap) / r), math.degrees(dash / r)
        a = a0
        while a < a1:
            self.arc(box, a, min(a + on_deg, a1), fill, width)
            a += step

    def paste(self, img, xy, shadow=None):
        """img 2x RGBA. shadow=(dx, dy, blur, alpha): sekle gore yumusak golge."""
        x, y = int(xy[0] * self.s), int(xy[1] * self.s)
        if shadow:
            dx, dy, blur, alpha = shadow
            pad = blur * self.s * 3
            a = img.getchannel("A")
            m = Image.new("L", (a.width + 2 * pad, a.height + 2 * pad), 0)
            m.paste(a.point(lambda v: v * alpha // 255), (pad, pad))
            m = m.filter(ImageFilter.GaussianBlur(blur * self.s))
            self.img.paste(Image.new("RGB", m.size, (55, 32, 12)), (x - pad + dx * self.s, y - pad + dy * self.s), m)
        self.img.paste(img, (x, y), img)

    def hatch(self, box, color, step=14, width=3):
        x0, y0, x1, y1 = box
        layer = Image.new("RGBA", (int((x1 - x0) * self.s), int((y1 - y0) * self.s)), (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        h = (y1 - y0) * self.s
        for k in range(-int(h), layer.width, step * self.s):
            ld.line((k, h, k + h, 0), fill=color, width=width * self.s)
        self.img.paste(layer, (int(x0 * self.s), int(y0 * self.s)), layer)

    def double_rule(self, y, x0=48, x1=W - 48, color=PAINT):
        self.rect((x0, y, x1, y + 6), fill=color)
        self.rect((x0, y + 11, x1, y + 13), fill=color)

    def jpeg(self):
        out = io.BytesIO()
        self.img.resize((self.w, self.h), Image.LANCZOS).convert("RGB").save(out, format="JPEG", quality=92, optimize=True, subsampling=0)
        return out.getvalue()


# ==================== PARCALAR ====================

def header(art, kicker, title, y=58, accent=None, sub=None):
    """Gazete basligi: ustte kucuk turuncu etiket, iri forma yazisi, altinda cift cizgi. Alt kenari doner."""
    art.text((48, y), kicker, "cond-x", 25, BALL, anchor="ls", spacing=4)
    size = art.fit(title + (accent or ""), "jersey", 96, W - 96)
    base = y + 14 + size
    art.text((46, base), title, "jersey", size, PAINT, anchor="ls")
    if accent:
        art.text((46 + art.tw(title, "jersey", size), base), accent, "jersey", size, BALL, anchor="ls")
    if sub:
        base += 46
        art.text((48, base), sub, "sans-m", 28, MUTED, anchor="ls")
    art.double_rule(base + 26)
    return base + 40


def sideline(art, right=None, h=70):
    art.rect((0, H - h, W, H), fill=PAINT)
    art.rect((0, H - h, W, H - h + 5), fill=WHITE)
    art.text((48, H - h / 2 + 3), "HOOPLIFENBA.COM", "jersey", 28, WHITE, anchor="lm")
    if right:
        art.text((W - 48, H - h / 2 + 3), right.upper(), "cond-b", 22, PEACH, anchor="rm", spacing=2)


def chip(art, xy, abbr, color, size=30, anchor="l"):
    """Takim kisaltmasi, takim renginde basili etiket. Genisligini doner."""
    pad = size * 0.32
    tw = art.tw(abbr, "cond-x", size)
    w, h = tw + 2 * pad, size * 1.18
    x, y = xy
    x = x - w if anchor == "r" else x - w / 2 if anchor == "m" else x
    art.rect((x, y - h / 2, x + w, y + h / 2), fill=color, radius=3)
    art.text((x + w / 2, y + size * 0.04), abbr, "cond-x", size, on(color), anchor="mm")
    return w


def lane(art, x0, x1, bottom, ft_radius, line=8):
    """Boyali alan (ust kenara dayali), beyaz cizgiler; serbest atis yayi: icerisi kesikli, disari duz."""
    art.rect((x0, -20, x1, bottom), fill=PAINT)
    art.rect((x0, -20, x1, bottom), outline=WHITE, width=line)
    cx = (x0 + x1) / 2
    box = (cx - ft_radius, bottom - ft_radius, cx + ft_radius, bottom + ft_radius)
    art.arc(box, 0, 180, WHITE, line)
    art.dashed_arc(box, 180, 360, WHITE, line)


def ball(art, cx, cy, r):
    """Kucuk basketbol topu: turuncu, siyah dikisler."""
    art.ellipse((cx - r, cy - r, cx + r, cy + r), fill=BALL, outline=INK, width=max(2, r / 9))
    w = max(2, r / 11)
    art.line([(cx, cy - r), (cx, cy + r)], INK, w)
    art.line([(cx - r, cy), (cx + r, cy)], INK, w)
    art.arc((cx - r * 1.55, cy - r * 0.9, cx - r * 0.25, cy + r * 0.9), -62, 62, INK, w)
    art.arc((cx + r * 0.25, cy - r * 0.9, cx + r * 1.55, cy + r * 0.9), 118, 242, INK, w)


def check(art, x, y, s, color=GOOD, w=5):
    art.line([(x - s * 0.5, y), (x - s * 0.12, y + s * 0.4), (x + s * 0.55, y - s * 0.45)], color, w)


def cross(art, x, y, s, color=BAD, w=5):
    art.line([(x - s * 0.4, y - s * 0.4), (x + s * 0.4, y + s * 0.4)], color, w)
    art.line([(x - s * 0.4, y + s * 0.4), (x + s * 0.4, y - s * 0.4)], color, w)


# ==================== FORMA ====================

def _arc_text(img, text, fnt, cx, cy, radius, fill):
    """Yazi yay uzerinde (formanin sirtindaki isim gibi). cx, cy yayin merkezi (yazinin altinda)."""
    d = ImageDraw.Draw(img)
    widths = [d.textlength(ch, font=fnt) for ch in text]
    track = fnt.size * 0.06
    total = sum(widths) + track * (len(text) - 1)
    ang = -total / radius / 2
    for ch, cw in zip(text, widths):
        a = ang + (cw / 2) / radius
        tile = Image.new("RGBA", (int(fnt.size * 2), int(fnt.size * 2)), (0, 0, 0, 0))
        ImageDraw.Draw(tile).text((tile.width / 2, tile.height / 2), ch, font=fnt, fill=fill, anchor="mm")
        tile = tile.rotate(-math.degrees(a), resample=Image.BICUBIC)
        x = cx + radius * math.sin(a) - tile.width / 2
        y = cy - radius * math.cos(a) - tile.height / 2
        img.paste(tile, (int(x), int(y)), tile)
        ang += (cw + track) / radius


def jersey(w, color, alt, number="", name="", angle=0.0):
    """Takim renginde atlet forma (2x RGBA). w: 1080 olcegindeki genislik."""
    k = w * S
    pad = int(k * 0.16)
    img = Image.new("RGBA", (int(k + 2 * pad), int(k * 1.3 + 2 * pad)), (0, 0, 0, 0))

    def P(u, v):
        return (pad + u * k, pad + v * k)

    neck = [P(0.5 - 0.16 * math.cos(t), 0.2 * math.sin(t)) for t in np.linspace(0, math.pi, 24)]
    rarm = [P(1.0 - 0.18 * math.cos(t), 0.42 * math.sin(t)) for t in np.linspace(0, math.pi / 2, 16)]
    larm = [P(0.18 * math.cos(t), 0.42 * math.sin(t)) for t in np.linspace(math.pi / 2, 0, 16)]
    hem = [P(1.03 - 1.06 * t, 1.2 + 0.05 * math.sin(math.pi * t)) for t in np.linspace(0, 1, 20)]
    pts = [P(0.18, 0), P(0.34, 0)] + neck + [P(0.66, 0), P(0.82, 0)] + rarm + [P(1.03, 1.2)] + hem + [P(-0.03, 1.2)] + larm

    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).polygon(pts, fill=255)
    body = Image.new("RGBA", img.size, color + (255,))
    tc = trim(color, alt)
    third = WHITE if tc != WHITE and contrast(color, WHITE) > 1.6 else shade(color, 0.6)
    deco = Image.new("RGBA", img.size, (0, 0, 0, 0))
    dd = ImageDraw.Draw(deco)
    tw = k * 0.05
    for path in (neck, rarm, larm):
        dd.line(path, fill=tc + (255,), width=int(tw * 2), joint="curve")
        dd.line(path, fill=third + (255,), width=int(tw * 0.75), joint="curve")
    for side in (0, 1):                                                   # yan seritler
        x0 = P(0.94, 0)[0] if side else P(0.0, 0)[0]
        dd.polygon([(x0, P(0, 0.42)[1]), (x0 + k * 0.06, P(0, 0.42)[1]), (x0 + k * 0.08, P(0, 1.3)[1]), (x0 + k * 0.02, P(0, 1.3)[1])],
                   fill=tc + (255,))
    dd.line([P(-0.05, 1.17), P(1.05, 1.17)], fill=tc + (255,), width=int(tw * 0.8))
    body = Image.alpha_composite(body, deco)
    bd = ImageDraw.Draw(body)
    if name:
        size = int(k * 0.11)
        probe = ImageDraw.Draw(body)
        while size > 10 and probe.textlength(name.upper(), font=font("jersey", size)) * 1.08 > k * 0.56:
            size -= 1
        nf = font("jersey", size)
        _arc_text(body, name.upper(), nf, pad + k * 0.5, pad + k * 1.32, k * 1.02, tc + (255,))
    if number != "":
        nf = font("jersey", int(k * (0.5 if len(str(number)) < 2 else 0.42)))
        bd.text(P(0.5, 0.74), str(number), font=nf, fill=tc + (255,), anchor="mm",
                stroke_width=max(3, int(k * 0.016)), stroke_fill=third + (255,))
    # kumas: kenarlara dogru koyulasan isik, iki yumusak kirisim, file dokusu
    xs = np.linspace(-1, 1, img.width)
    light = (1 - 0.22 * np.abs(xs + 0.15) ** 1.6)[None, :].repeat(img.height, 0)
    arr = np.asarray(body, dtype=np.float32)
    arr[..., :3] *= light[..., None]
    body = Image.fromarray(np.uint8(np.clip(arr, 0, 255)))
    folds = Image.new("L", img.size, 0)
    fd = ImageDraw.Draw(folds)
    fd.line([P(0.25, 0.55), P(0.42, 1.15)], fill=40, width=int(k * 0.05))
    fd.line([P(0.78, 0.5), P(0.66, 1.1)], fill=28, width=int(k * 0.04))
    folds = folds.filter(ImageFilter.GaussianBlur(k * 0.03))
    body = Image.composite(Image.new("RGBA", img.size, (255, 255, 255, 255)), body, folds)
    mesh = Image.new("L", img.size, 0)
    md = ImageDraw.Draw(mesh)
    st = max(4, int(k * 0.016))
    for yy in range(0, img.height, st):
        for xx in range((yy // st) % 2 * st // 2, img.width, st):
            md.point((xx, yy), fill=34)
    body = Image.composite(Image.new("RGBA", img.size, (0, 0, 0, 255)), body, mesh)
    body.putalpha(mask)
    if angle:
        body = body.rotate(angle, resample=Image.BICUBIC, expand=True)
    return body


def stamp(text_lines, color=BAD, angle=-7, size=42):
    """Murekkep damgasi (2x RGBA): cift cerceve, hafif egik, puruzlu murekkep."""
    s = size * S
    fonts = [font("cond-x", s * 0.6), font("jersey", s)]
    probe = ImageDraw.Draw(Image.new("L", (1, 1)))
    bw = max(probe.textlength(t, font=f) for t, f in zip(text_lines, fonts)) + 64 * S
    bh = sum(f.size for f in fonts) + 54 * S
    tmp = Image.new("RGBA", (int(bw + 40 * S), int(bh + 40 * S)), (0, 0, 0, 0))
    td = ImageDraw.Draw(tmp)
    x0, y0 = 20 * S, 20 * S
    td.rounded_rectangle((x0, y0, x0 + bw, y0 + bh), radius=10 * S, outline=color + (235,), width=6 * S)
    td.rounded_rectangle((x0 + 10 * S, y0 + 10 * S, x0 + bw - 10 * S, y0 + bh - 10 * S), radius=6 * S, outline=color + (210,), width=2 * S)
    y = y0 + 24 * S
    for t, f in zip(text_lines, fonts):
        td.text((x0 + bw / 2, y + f.size / 2), t, font=f, fill=color + (235,), anchor="mm")
        y += f.size + 6 * S
    rng = random.Random("".join(text_lines))
    holes = Image.new("L", tmp.size, 255)
    hd = ImageDraw.Draw(holes)
    for _ in range(int(tmp.width * tmp.height / 900)):
        px, py, r = rng.randint(0, tmp.width), rng.randint(0, tmp.height), rng.choice((1, 2, 2, 3, 4))
        hd.ellipse((px - r, py - r, px + r, py + r), fill=rng.randint(30, 170))
    tmp.putalpha(ImageChops.multiply(tmp.getchannel("A"), holes))
    return tmp.rotate(angle, resample=Image.BICUBIC, expand=True)
