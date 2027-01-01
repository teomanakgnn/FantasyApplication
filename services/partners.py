"""
Ortak baglantilari (web/templates/partials/partner.html): hangi sayfadan kac kisi gitti.

Baglanti dogrudan ortaga gider (adres ve ?partner=hooplife kodu gorunur kalir); tiklama ayrica
/api/out'a bildirilir. Sayfa gorunumlerindeki gibi IP saklanmaz, bot ve yonetici sayilmaz.
Para tiklamadan degil, yeni musterinin odemesinden gelir: kazanc FantasyPros panelinde gorunur.
"""
from datetime import datetime

from services import visits

# Tiklama sayimi bu andan beri var: oran hesabi daha eski sayfa gorunumleriyle seyrelmesin (UTC)
SINCE = datetime(2027, 1, 1, 18, 45)

# Siralama ve sakatlik sayfalarindan kaldirildi: kart listenin onune giriyordu, oralari goren de az (14 gunde 110 kisi).
# yer -> (panelde gorunen ad, sayfa yolu kalibi, ortak)
PLACES = {
    "career":   ("NBA Career, end screen", "^/career$", "fantasypros"),
    "trade":    ("Trade analyzer", "^/trade-analyzer$", "fantasypros"),
    "waiver":   ("Waiver wire", "^/waiver-wire$", "fantasypros"),
    "player":   ("Player pages", "^/players/", "fantasypros"),
    "game":     ("NBA game pages", "^/nba/game/", "fantasypros"),
    "support":  ("Support buttons (home and /support)", "^/(support)?$", "support"),
    "82-0":     ("82-0", "^/82-0$", "basketballfans"),
    "grid":     ("3x3 Grid", "^/grid$", "basketballfans"),
}


# Career kalabaligi fantezi icin gelmiyor: kart orada yalnizca FantasyPros'un pazarinda, kariyer bitince cikar
CAREER_COUNTRIES = ("US", "CA")


def career_ok(ip):
    return visits.country(ip)[0] in CAREER_COUNTRIES


def record(place, ip, user_agent):
    from services.database import db
    from services.game_boards import throttle
    if place not in PLACES or visits.is_bot(user_agent) or not db.available:
        return False
    who = visits._visitor(ip, user_agent)
    if not throttle(f"out:{who}", 2):       # cift tiklama tek sayilir
        return False
    iso, name = visits.country(ip)
    db.add_partner_click(who, iso, name, "mobile" if visits.MOBILE_RE.search(user_agent) else "desktop", PLACES[place][2], place)
    return True


def report(days):
    """Yonetici sayfasi: yer yer ve gun gun tiklama; oran = tiklayan / o sayfayi goren gercek ziyaretci."""
    from services.database import db
    raw = db.partner_report(days, SINCE, {k: v[1] for k, v in PLACES.items()})
    clicks = {r["place"]: r for r in raw["places"]}
    rows = []
    for key, (label, _, partner) in PLACES.items():
        people, seen = int((clicks.get(key) or {}).get("people") or 0), int(raw["seen"].get(key) or 0)
        rows.append({"label": label, "partner": partner, "seen": seen, "people": people,
                     "clicks": int((clicks.get(key) or {}).get("clicks") or 0),
                     "rate": round(100 * people / seen, 1) if seen else 0})
    groups = []
    for partner, name in (("fantasypros", "FantasyPros"), ("support", "Support HoopLife"), ("basketballfans", "The Basketball Fans")):
        g = sorted((r for r in rows if r["partner"] == partner), key=lambda r: (-r["people"], -r["seen"]))
        groups.append({"key": partner, "name": name, "rows": g, "people": raw["totals"].get(partner, 0),
                       "clicks": sum(r["clicks"] for r in g)})
    return {"groups": groups, "daily": raw["daily"], "countries": raw["countries"]}
