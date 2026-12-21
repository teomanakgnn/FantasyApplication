"""
Instagram gorselleri icin "Hardwood" cizim takimi (sitedeki Hardwood temasinin karsiligi).

Akcaagac parke zemin (tohumlu: her gonderi biraz farkli tahta), boyali alan (lacivert, beyaz
saha cizgileri, serbest atis yayi), krem "skor kagidi" kartlari, takim renginde forma (numara
Graduate forma yazisiyla), takim renginde kisaltma etiketi, damga. Fotograf ya da logo
kullanilmaz: her sey takim renkleri ve yazi ile cizilir.

Yazi tipleri depoda (assets/fonts, SIL OFL): Graduate, Saira Condensed, Work Sans.
"""
import io
import math
import os
import random

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1080, 1350
_FONTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "fonts")

PAINT = (23, 58, 99)
PAINT2 = (15, 44, 78)
BALL = (226, 103, 27)
BALL_DK = (140, 58, 10)
PEACH = (247, 185, 140)
CREAM = (255, 250, 242)
CREAM2 = (246, 235, 218)
INK = (42, 27, 14)
MUTED = (107, 84, 64)
DIM = (154, 130, 105)
RULE = (226, 210, 186)
GOOD = (29, 122, 70)
BAD = (184, 50, 42)
WHITE = (255, 255, 255)

_FILES = {"jersey": "Graduate-Regular.ttf", "cond": "SairaCondensed-SemiBold.ttf", "cond-b": "SairaCondensed-Bold.ttf",
          "cond-x": "SairaCondensed-ExtraBold.ttf", "sans": "WorkSans-400.ttf", "sans-m": "WorkSans-500.ttf",
          "sans-s": "WorkSans-600.ttf", "sans-b": "WorkSans-700.ttf"}
_CACHE = {}


def font(kind, size):
    key = (kind, int(size))
    if key not in _CACHE:
        try:
            _CACHE[key] = ImageFont.truetype(os.path.join(_FONTS, _FILES[kind]), int(size))
        except OSError:
            _CACHE[key] = ImageFont.load_default(int(size))
    return _CACHE[key]


def fit(draw, text, kind, size, max_w, min_size=16, spacing=0):
    while size > min_size and width(draw, text, font(kind, size), spacing) > max_w:
        size -= 2
    return font(kind, size)


def width(draw, text, f, spacing=0):
    return draw.textlength(text, font=f) + spacing * max(len(text) - 1, 0)


def spaced(draw, xy, text, f, fill, spacing=0, anchor="l"):
    """Harf aralikli yazi (etiketler). anchor: l / m / r, y ortadan."""
    x, y = xy
    total = width(draw, text, f, spacing)
    x = x - total / 2 if anchor == "m" else x - total if anchor == "r" else x
    for ch in text:
        draw.text((x, y), ch, font=f, fill=fill, anchor="lm")
        x += draw.textlength(ch, font=f) + spacing


def wrap(draw, text, f, max_w):
    lines, cur = [], ""
    for w in text.split():
        nxt = (cur + " " + w).strip()
        if draw.textlength(nxt, font=f) <= max_w or not cur:
            cur = nxt
        else:
            lines.append(cur)
            cur = w
    return lines + ([cur] if cur else [])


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
    """Renk ustunde okunur yazi rengi."""
    return WHITE if contrast(color, WHITE) >= contrast(color, INK) else INK


def trim(color, alt):
    """Forma ustundeki numara/yazi rengi: takimin ikinci rengi okunuyorsa o, degilse beyaz ya da koyu."""
    return alt if alt and contrast(color, alt) >= 2.2 else on(color)


# ==================== ZEMIN ====================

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
            c = tuple(max(0, min(255, v + j)) for v in base)
            d.rectangle((x, y, x + bw - 1, y + ln - 1), fill=c)
            for _ in range(rng.randint(3, 6)):
                gx = x + rng.uniform(5, bw - 5)
                amp, ph, fr = rng.uniform(0.5, 2.4), rng.uniform(0, 6.3), rng.uniform(0.004, 0.014)
                pts = [(gx + amp * math.sin(yy * fr + ph), yy) for yy in range(y, y + ln, 10)]
                if len(pts) > 1:
                    d.line(pts, fill=(150, 98, 48, rng.randint(12, 28)), width=1)
            if rng.random() < 0.25:                                    # ara sira kucuk budak
                kx, ky = x + rng.uniform(12, bw - 12), y + rng.uniform(40, ln - 40)
                d.ellipse((kx - 5, ky - 9, kx + 5, ky + 9), outline=(150, 98, 48, 34), width=1)
            d.line((x, y + ln - 1, x + bw - 1, y + ln - 1), fill=(110, 70, 35, 70), width=2)
            y += ln
        d.line((x + bw - 1, 0, x + bw - 1, h), fill=(110, 70, 35, 50), width=2)
        x += bw
    sheen = Image.new("L", (1, h))
    for yy in range(h):
        t = yy / h
        sheen.putpixel((0, yy), int(60 * max(0, 1 - t * 1.6)))       # ustte cila parlamasi
    sheen = sheen.resize((w, h))
    img.paste(Image.new("RGB", (w, h), (255, 248, 236)), (0, 0), sheen)
    vig = Image.new("L", (w, h), 0)
    ImageDraw.Draw(vig).rectangle((0, 0, w, h), outline=70, width=46)
    vig = vig.filter(ImageFilter.GaussianBlur(60))
    img.paste(Image.new("RGB", (w, h), (120, 78, 38)), (0, 0), vig)
    return img


def shadow(canvas, box, radius=16, blur=14, offset=8, alpha=70):
    x0, y0, x1, y1 = (int(v) for v in box)
    pad = blur * 3
    layer = Image.new("L", (x1 - x0 + 2 * pad, y1 - y0 + 2 * pad), 0)
    ImageDraw.Draw(layer).rounded_rectangle((pad, pad + offset, pad + x1 - x0, pad + y1 - y0 + offset), radius=radius, fill=alpha)
    layer = layer.filter(ImageFilter.GaussianBlur(blur))
    canvas.paste(Image.new("RGB", layer.size, (70, 40, 15)), (x0 - pad, y0 - pad), layer)


def sheet(canvas, box, stripe=PAINT, radius=14, fill=CREAM):
    """Krem skor kagidi: golge, ustte boya seridi."""
    shadow(canvas, box, radius)
    d = ImageDraw.Draw(canvas)
    d.rounded_rectangle(box, radius=radius, fill=fill)
    if stripe:
        x0, y0, x1, _ = box
        d.rounded_rectangle((x0, y0, x1, y0 + 16), radius=radius, fill=stripe)
        d.rectangle((x0, y0 + 8, x1, y0 + 9), fill=stripe)
        d.rectangle((x0, y0 + 9, x1, y0 + 16), fill=fill)
    return d


def dashed_arc(d, box, start, end, fill, width, dash=14, gap=12):
    r = (box[2] - box[0]) / 2
    step = math.degrees((dash + gap) / r)
    on_deg = math.degrees(dash / r)
    a = start
    while a < end:
        d.arc(box, a, min(a + on_deg, end), fill=fill, width=width)
        a += step


def lane(canvas, x0, x1, bottom, ft_radius=190, line=9):
    """Boyali alan (ust kenara dayali), beyaz cizgiler; serbest atis yayi: icerisi kesikli, disari duz."""
    d = ImageDraw.Draw(canvas)
    d.rectangle((x0, -10, x1, bottom), fill=PAINT)
    pebble(canvas, (x0, 0, x1, bottom), alpha=10)
    d.rectangle((x0, -10, x1, bottom), outline=WHITE, width=line)
    cx = (x0 + x1) / 2
    box = (cx - ft_radius, bottom - ft_radius, cx + ft_radius, bottom + ft_radius)
    d.arc(box, 0, 180, fill=WHITE, width=line)
    dashed_arc(d, box, 180, 360, WHITE, line)
    return d


def apron(canvas, height, title, sub=None, sub_color=PEACH):
    """Ust bant: lacivert saha kenari, altinda beyaz cizgi."""
    d = ImageDraw.Draw(canvas)
    d.rectangle((0, 0, W, height), fill=PAINT)
    pebble(canvas, (0, 0, W, height), alpha=10)
    d.rectangle((0, height, W, height + 8), fill=WHITE)
    f = fit(d, title, "jersey", 72, W - 120)
    d.text((W / 2, height / 2 - (22 if sub else 0)), title, font=f, fill=WHITE, anchor="mm")
    if sub:
        spaced(d, (W / 2, height / 2 + 44), sub.upper(), font("cond-b", 28), sub_color, spacing=3, anchor="m")
    return d


def pebble(canvas, box, alpha=16, step=5):
    """Top derisi gibi cok ince nokta dokusu."""
    x0, y0, x1, y1 = (int(v) for v in box)
    layer = Image.new("RGBA", (max(1, x1 - x0), max(1, y1 - y0)), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    for yy in range(0, y1 - y0, step):
        off = (yy // step) % 2 * (step // 2)
        for xx in range(off, x1 - x0, step):
            ld.point((xx, yy), fill=(0, 0, 0, alpha))
    canvas.paste(layer, (x0, y0), layer)


def sideline(canvas, left="HOOPLIFENBA.COM", right=None, h=96):
    """Alt bant: lacivert saha disi, ustte beyaz sinir cizgisi."""
    d = ImageDraw.Draw(canvas)
    d.rectangle((0, H - h, W, H), fill=PAINT)
    d.rectangle((0, H - h, W, H - h + 7), fill=WHITE)
    d.text((48, H - h / 2 + 4), left, font=font("jersey", 34), fill=WHITE, anchor="lm")
    if right:
        spaced(d, (W - 48, H - h / 2 + 4), right.upper(), font("cond-b", 26), PEACH, spacing=2, anchor="r")


def chip(canvas, xy, abbr, color, size=34, anchor="l", pad=12):
    """Takim kisaltmasi, takim renginde etiket. Genisligi doner."""
    d = ImageDraw.Draw(canvas)
    f = font("cond-x", size)
    tw = d.textlength(abbr, font=f)
    w, h = tw + 2 * pad, size + 10
    x, y = xy
    x = x - w if anchor == "r" else x - w / 2 if anchor == "m" else x
    d.rounded_rectangle((x, y - h / 2, x + w, y + h / 2), radius=7, fill=color)
    d.text((x + w / 2, y + 1), abbr, font=f, fill=on(color), anchor="mm")
    return w


def _jersey_points(x, y, w):
    """Atlet forma silueti (ust orta x, ust y, genislik w)."""
    h = w * 1.18
    pts = []
    L = x - w / 2

    def P(u, v):
        return (L + u * w, y + v * h)

    pts += [P(0.20, 0.0), P(0.35, 0.0)]
    for i in range(0, 13):                     # yaka (U)
        t = math.pi * i / 12
        pts.append(P(0.5 - 0.15 * math.cos(t), 0.0 + 0.17 * math.sin(t)))
    pts += [P(0.65, 0.0), P(0.80, 0.0)]
    for i in range(0, 11):                     # sag kol oyugu
        t = (math.pi / 2) * i / 10
        pts.append(P(0.80 + 0.20 * math.sin(t), 0.36 * (1 - math.cos(t))))
    pts += [P(1.0, 0.40), P(0.985, 1.0), P(0.015, 1.0), P(0.0, 0.40)]
    for i in range(10, -1, -1):                # sol kol oyugu
        t = (math.pi / 2) * i / 10
        pts.append(P(0.20 - 0.20 * math.sin(t), 0.36 * (1 - math.cos(t))))
    return pts, h


def jersey(canvas, cx, top, w, color, alt, number="", name="", shade=True):
    """Takim renginde forma, sirtta isim ve numara (forma yazisi)."""
    pts, h = _jersey_points(cx, top, w)
    x0, y0 = int(cx - w / 2), int(top)
    shadow(canvas, (x0 + 10, y0 + 20, x0 + w - 10, y0 + h), radius=30, blur=18, offset=14, alpha=90)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    ld.polygon(pts, fill=color + (255,))
    tc = trim(color, alt)
    lw = max(4, int(w * 0.035))
    ld.line(pts[1:16], fill=tc + (255,), width=lw, joint="curve")                  # yaka seridi
    ld.line(pts[16:28], fill=tc + (255,), width=lw, joint="curve")                 # kol seritleri
    ld.line(pts[-11:], fill=tc + (255,), width=lw, joint="curve")
    if shade:                                                                      # kumas golgesi ve file dokusu
        mask = Image.new("L", (W, H), 0)
        ImageDraw.Draw(mask).polygon(pts, fill=255)
        grad = Image.new("L", (W, H), 0)
        gd = ImageDraw.Draw(grad)
        for i in range(int(w)):
            gd.line((x0 + i, 0, x0 + i, H), fill=int(46 * abs(i / w - 0.42) ** 1.4 * 2))
        dark = Image.new("RGBA", (W, H), (0, 0, 0, 255))
        dark.putalpha(Image.composite(grad, Image.new("L", (W, H), 0), mask))
        layer = Image.alpha_composite(layer, dark)
        mesh = Image.new("RGBA", (W, H), (0, 0, 0, 0))                           # file dokusu ayri katmanda harmanlanir
        md = ImageDraw.Draw(mesh)
        for yy in range(y0 + 6, int(y0 + h), 7):
            for xx in range(x0 + 3 + (yy // 7 % 2) * 3, x0 + w, 7):
                md.point((xx, yy), fill=(0, 0, 0, 26))
        mesh.putalpha(Image.composite(mesh.getchannel("A"), Image.new("L", (W, H), 0), mask))
        layer = Image.alpha_composite(layer, mesh)
        ld = ImageDraw.Draw(layer)
    stroke = on(tc) if contrast(tc, color) < 3 else color
    if name:
        f = fit(ld, name.upper(), "jersey", w * 0.11, w * 0.62, min_size=12)
        ld.text((cx, top + h * 0.27), name.upper(), font=f, fill=tc + (255,), anchor="mm")
    if number != "":
        f = font("jersey", w * (0.46 if len(str(number)) < 2 else 0.40))
        ld.text((cx, top + h * 0.62), str(number), font=f, fill=tc + (255,), anchor="mm",
                stroke_width=max(2, int(w * 0.012)), stroke_fill=stroke + (255,))
    canvas.paste(layer, (0, 0), layer)
    return h


def stamp(canvas, center, lines, color=BALL, angle=-7, size=40):
    """Mürekkep damgasi: cerceveli, hafif egik, puruzlu."""
    tmp = Image.new("RGBA", (900, 300), (0, 0, 0, 0))
    td = ImageDraw.Draw(tmp)
    fonts = [font("cond-x", size * 0.62), font("jersey", size)]
    ws = [td.textlength(t, font=f) for t, f in zip(lines, fonts)]
    bw = max(ws) + 60
    bh = sum(f.size for f in fonts) + 56
    x0, y0 = (900 - bw) / 2, (300 - bh) / 2
    td.rounded_rectangle((x0, y0, x0 + bw, y0 + bh), radius=10, outline=color + (235,), width=6)
    td.rounded_rectangle((x0 + 10, y0 + 10, x0 + bw - 10, y0 + bh - 10), radius=6, outline=color + (200,), width=2)
    y = y0 + 26
    for t, f in zip(lines, fonts):
        td.text((450, y + f.size / 2), t, font=f, fill=color + (235,), anchor="mm")
        y += f.size + 6
    rng = random.Random("".join(lines))
    a = tmp.getchannel("A")
    holes = Image.new("L", tmp.size, 255)
    hd = ImageDraw.Draw(holes)
    for _ in range(900):
        px, py = rng.randint(0, 899), rng.randint(0, 299)
        r = rng.choice((1, 1, 2, 3))
        hd.ellipse((px - r, py - r, px + r, py + r), fill=rng.randint(40, 160))
    from PIL import ImageChops
    tmp.putalpha(ImageChops.multiply(a, holes))
    tmp = tmp.rotate(angle, resample=Image.BICUBIC, expand=True)
    canvas.paste(tmp, (int(center[0] - tmp.width / 2), int(center[1] - tmp.height / 2)), tmp)


def check(d, x, y, s, color=GOOD, w=6):
    d.line((x - s * 0.5, y, x - s * 0.12, y + s * 0.4, x + s * 0.55, y - s * 0.45), fill=color, width=w, joint="curve")


def cross(d, x, y, s, color=BAD, w=6):
    d.line((x - s * 0.4, y - s * 0.4, x + s * 0.4, y + s * 0.4), fill=color, width=w)
    d.line((x - s * 0.4, y + s * 0.4, x + s * 0.4, y - s * 0.4), fill=color, width=w)


def jpeg(canvas):
    out = io.BytesIO()
    canvas.convert("RGB").save(out, format="JPEG", quality=92, optimize=True, subsampling=0)
    return out.getvalue()
