"""
NBA Auction - Party modu: 2-8 kisi, herkes ayni anda teklif verir (canli acik artirma).

Iki kisilik oyundan (services/auction.py) farki: sira yok. Her oyuncuyu sirayla biri acar
(acan otomatik 1 dolar vermis sayilir), sonra parasi yeten herkes istedigi an artirabilir.
Her teklif saati yeniden kurar; saat biterse en yuksek teklifi veren alir. Kimse daha
yukari cikamiyorsa beklemeden satilir. Havuz, kartlar, puanlama ve bot degeri iki kisilik
oyunla ayni.

Kurallar:
  - Herkes 20 dolar, bes kisilik kadro; her bos yer icin 1 dolar ayrilmali.
  - Acilis sirasi kadrosu dolmamis oyuncular arasinda doner.
  - Kadrosu dolan cikar. Tek kisi kalirsa kalan oyunculari 1'er dolara alir.

Sonuc: herkes 100 uzerinden puanlanir ve siralanir. H2H puanlamada her kategoride
gectigin her takim 1 puan (esitlik 0.5); en cok puan alan kazanir, esitlikte 100 uzerinden
puan, sonra kalan para.
"""
import random

from services import auction

MIN_SEATS = 2
MAX_SEATS = 8
OPEN_SECS = 12       # oyuncu acildiginda
BID_SECS = 7         # her tekliften sonra en az bu kadar kalir


def new_game(seed, seats, opener=0, blind=False, scoring="judge", now=0.0):
    rng = random.Random(seed)
    scoring = scoring if scoring in auction.SCORINGS else "judge"
    if blind:
        lots, labels, means = auction.build_blind_lots(rng, scoring, count=seats * auction.ROSTER + 2)
    else:
        lots, labels, means = auction.build_lots(rng, scoring), None, None
    g = {"lots": lots, "labels": labels, "means": means, "blind": bool(blind), "scoring": scoring, "i": 0,
         "bid": 0, "bidder": None, "opener": None, "n": seats, "deadline": None,
         "seats": [{"money": auction.START_MONEY, "roster": []} for _ in range(seats)],
         "over": False, "events": [], "turn": None, "bot_v": {}}
    _open_lot(g, now, first=opener % seats)
    return g


def open_slots(g, seat):
    return auction.ROSTER - len(g["seats"][seat]["roster"])


def max_bid(g, seat):
    return auction.max_bid(g, seat)


def current(g):
    return auction.current(g)


def current_label(g):
    return auction.current_label(g)


def can_raise(g, seat):
    """Bu oyuncu su an artirabilir mi (en yuksek teklif zaten onda degilse)."""
    return (not g["over"] and current(g) is not None and seat != g["bidder"]
            and open_slots(g, seat) > 0 and max_bid(g, seat) > g["bid"])


def rivals(g):
    return [s for s in range(g["n"]) if can_raise(g, s)]


def _event(g, kind, **kw):
    g["events"].append({"kind": kind, **kw})
    g["events"] = g["events"][-60:]


def _finish(g):
    g["over"] = True
    g["deadline"] = None
    g["bidder"] = None


def _award(g, now):
    seat, price = g["bidder"], g["bid"]
    pid = current(g)
    s = g["seats"][seat]
    s["money"] -= price
    s["roster"].append({"id": pid, "price": price})
    _event(g, "sold", seat=seat, price=price, name=auction.player(pid)["name"], id=pid)
    g["i"] += 1
    _open_lot(g, now)


def _open_lot(g, now, first=None):
    """Siradaki oyuncuyu ac. Acan 1 dolar vermis sayilir; rakip yoksa hemen satilir."""
    while True:
        g["bid"], g["bidder"] = 0, None
        alive = [s for s in range(g["n"]) if open_slots(g, s) > 0]
        if not alive or g["i"] >= len(g["lots"]):
            return _finish(g)
        if first is not None and first in alive:
            opener = first
        else:
            prev = g["opener"] if g["opener"] is not None else -1
            opener = next(s for s in sorted(alive, key=lambda s: (s - prev - 1) % g["n"]))
        first = None
        g["opener"] = opener
        g["bid"], g["bidder"] = 1, opener
        _event(g, "open", seat=opener, price=1)
        if rivals(g):
            g["deadline"] = now + OPEN_SECS
            return
        # Kimse gecemiyor (tek kalan ya da herkesin parasi bitti): beklemeden sat
        seat = g["bidder"]
        s = g["seats"][seat]
        pid = current(g)
        s["money"] -= 1
        s["roster"].append({"id": pid, "price": 1})
        _event(g, "sold", seat=seat, price=1, name=auction.player(pid)["name"], id=pid, auto=True)
        g["i"] += 1


def bid(g, seat, amount, now):
    """(tamam mi, hata)."""
    if g["over"] or current(g) is None:
        return False, "The auction is over."
    if seat == g["bidder"]:
        return False, "You already have the top bid."
    if open_slots(g, seat) <= 0:
        return False, "Your roster is full."
    try:
        amount = int(amount)
    except (TypeError, ValueError):
        return False, "Bad bid."
    if amount <= g["bid"]:
        return False, f"Someone already bid ${g['bid']}. Go higher."
    limit = max_bid(g, seat)
    if amount > limit:
        return False, f"You can bid up to ${limit}: keep $1 for each open spot."
    g["bid"], g["bidder"] = amount, seat
    _event(g, "bid", seat=seat, price=amount)
    if not rivals(g):
        _award(g, now)
    else:
        g["deadline"] = max(g["deadline"] or 0, now + BID_SECS)
    return True, None


def tick(g, now):
    """Saat doldu mu: dolduysa sat. Degisiklik olduysa True."""
    if g["over"] or g["deadline"] is None or now < g["deadline"]:
        return False
    _award(g, now)
    return True


# ==================== BOT ====================

def bot_wants(g, seat, rng=None):
    """Botun bu oyuncuya verecegi en yuksek tutar (oyuncu basina bir kez belirlenir)."""
    rng = rng or random
    key = (g["i"], seat)
    if key not in g["bot_v"]:
        g["bot_v"] = {k: v for k, v in g["bot_v"].items() if k[0] == g["i"]}
        g["bot_v"][key] = auction.bot_value(g, seat, rng)
    return g["bot_v"][key]


def bot_move(g, seat, rng=None):
    """Teklif tutari ya da None (bekle / birak)."""
    rng = rng or random
    if not can_raise(g, seat):
        return None
    v = bot_wants(g, seat, rng)
    nxt = g["bid"] + 1
    if v < nxt:
        return None
    step = 2 if v - nxt >= 4 and rng.random() < 0.3 else 1
    return min(max_bid(g, seat), int(v), nxt + step - 1) if int(v) >= nxt else None


# ==================== SONUC ====================

def result(g, names):
    teams = []
    for s in g["seats"]:
        t = auction.score_team(s["roster"])
        t["money_left"] = s["money"]
        teams.append(t)
    n = g["n"]
    out = {"teams": teams, "by": "engine"}
    points = [0.0] * n
    if g["scoring"] in auction.H2H:
        cats = []
        for key, label in auction.H2H[g["scoring"]]:
            vals = [round(sum(auction.player(x["id"]).get(key, 0) for x in s["roster"]), 1) for s in g["seats"]]
            for i in range(n):
                points[i] += sum(1.0 if vals[i] > vals[j] else 0.5 if vals[i] == vals[j] else 0.0
                                 for j in range(n) if j != i)
            best = max(vals)
            cats.append({"k": key, "label": label, "vals": vals, "best": [i for i, v in enumerate(vals) if v == best]})
        out["h2h"] = {"cats": cats, "points": points}
        out["by"] = "h2h"
    order = sorted(range(n), key=lambda i: (-points[i], -teams[i]["total"], -teams[i]["money_left"], i))
    out["ranking"] = order
    top = order[0]
    keyf = lambda i: (points[i], teams[i]["total"], teams[i]["money_left"])  # noqa: E731
    out["winner"] = None if len(order) > 1 and keyf(order[0]) == keyf(order[1]) else top
    out["verdict"] = _verdict(out, names)
    return out


def _verdict(res, names):
    order, teams = res["ranking"], res["teams"]
    name = lambda i: names[i] or f"Team {i + 1}"  # noqa: E731
    if res["winner"] is None:
        return f"{name(order[0])} and {name(order[1])} finish dead level at the top."
    w = order[0]
    if res.get("h2h"):
        pts = res["h2h"]["points"]
        text = f"{name(w)} wins the party with {pts[w]:g} category points"
        if len(order) > 1:
            text += f", ahead of {name(order[1])} on {pts[order[1]]:g}"
        return text + "."
    t = teams[w]
    text = f"{name(w)} wins the party with {t['total']:.1f}"
    if len(order) > 1:
        text += f", ahead of {name(order[1])} on {teams[order[1]]['total']:.1f}"
    star = max((x for x in t["lineup"] if not x.get("filler")), key=lambda x: x["ovr"], default=None)
    if star:
        text += f". {star['name']} for ${star['price']} was the buy of the night"
    return text + "."
