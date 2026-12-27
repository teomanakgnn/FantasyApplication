"""
NBA Career liderlik tablosu. Oyun tarayicida oynandigi icin gelen kariyer
sunucuda tutarlilik kontrolunden gecer ve puani burada yeniden hesaplanir
(career.js'teki Hall of Fame puaniyla ayni formul):

  - sezon sayisi, yas, mac, sayi ortalamasi gercekci sinirlar icinde
  - oduller sezon satirlarindan sayilir (ozetteki sayilarla tutmali)
  - bir sezonda en fazla bir MVP / sampiyonluk ...; Finals MVP sampiyonluk ister

Surum 2 (28.12.2026, "miras puani"): her karar puana yansir. Yuzugun degeri o sezondaki role
gore (yildiz 6, ilk bes 4, rotasyon 2,5, yedek 1,5), playoff'ta son saniye basketleri, ayni
takimda uzun kariyer (8+ sezon 4, 12+ sezon 8), zirve sohret (/10), kazanc ($150M basina 1,
en fazla 6) ve secilen kariyer hedefi (tutarsa). Surum 2'nin tum zamanlar tablosu ayri.
"""
import math
import re
from datetime import date

DAILY_START = date(2026, 12, 21)          # Daily Career Challenge #1


def daily_number(day=None):
    """Gunluk kariyer meydan okumasi numarasi (Londra gunu, diger gunluk oyunlarla ayni sinir)."""
    from services.daily_player import today
    return ((day or today()) - DAILY_START).days + 1

AWARDS = ("roy", "mip", "smoy", "as", "allnba", "mvp", "dpoy", "scoring", "ring", "fmvp")
ARCHS = {"scorer", "playmaker", "threeD", "rim", "twoway"}
POSS = {"PG", "SG", "SF", "PF", "C"}


def score_of(awards, pts):
    a = awards
    return (15 * a.get("mvp", 0) + 8 * a.get("fmvp", 0) + 6 * a.get("ring", 0) + 5 * a.get("allnba", 0)
            + 3 * a.get("as", 0) + 4 * a.get("dpoy", 0) + 2 * a.get("roy", 0) + 2 * a.get("scoring", 0)
            + 2 * a.get("gold", 0) + pts / 2000)


def hof_pct(score):
    return round(100 / (1 + math.exp(-(score - 36) / 6.5)))


# ---------------- surum 2: miras puani (career.js legacy() ile ayni) ----------------
VERSION = 2
ROLES = ("star", "starter", "rotation", "bench")
RING_BY_ROLE = {"star": 6.0, "starter": 4.0, "rotation": 2.5, "bench": 1.5}
GOALS = {"ring_star": 8, "mvp": 10, "as5": 5, "pts25k": 7, "icon": 6, "dpoy": 7, "rings3": 8, "allnba3": 7}


def loyalty_pts(longest):
    return 8 if longest >= 12 else 4 if longest >= 8 else 0


def longest_stint(teams):
    best = run = 0
    prev = None
    for t in teams:
        run = run + 1 if t == prev else 1
        prev = t
        best = max(best, run)
    return best


def goal_done(goal, counts, pts, star_rings, longest):
    return {"ring_star": star_rings >= 1, "mvp": counts.get("mvp", 0) >= 1, "as5": counts.get("as", 0) >= 5,
            "pts25k": pts >= 25000, "icon": longest >= 12, "dpoy": counts.get("dpoy", 0) >= 1,
            "rings3": counts.get("ring", 0) >= 3, "allnba3": counts.get("allnba", 0) >= 3}.get(goal, False)


def legacy_of(counts, pts, ring_pts, clutch, longest, fame_peak, earnings, goal, goal_ok):
    """Surum 2 puani ve kalemleri."""
    parts = {
        "awards": (15 * counts.get("mvp", 0) + 8 * counts.get("fmvp", 0) + 5 * counts.get("allnba", 0) + 3 * counts.get("as", 0)
                   + 4 * counts.get("dpoy", 0) + 2 * counts.get("roy", 0) + 2 * counts.get("scoring", 0) + 2 * counts.get("gold", 0)),
        "rings": ring_pts, "points": pts / 2000, "clutch": 2.0 * clutch, "loyalty": float(loyalty_pts(longest)),
        "fame": fame_peak / 10.0, "money": min(earnings / 150.0, 6.0),
        "goal": float(GOALS.get(goal, 0)) if goal_ok else 0.0,
    }
    return sum(parts.values()), parts


def hof_pct2(score):
    return round(100 / (1 + math.exp(-(score - 42) / 7.0)))


# Herkese acik tabloda kufur / nefret soylemi olmasin. Kayit silinmez, ad gizlenir.
ANON_NAME = "Anonymous Player"
_FOLD = str.maketrans({"ı": "i", "İ": "i", "ş": "s", "Ş": "s", "ğ": "g", "Ğ": "g", "ü": "u", "Ü": "u", "ö": "o", "Ö": "o",
                       "ç": "c", "Ç": "c", "â": "a", "î": "i", "û": "u", "0": "o", "1": "i", "3": "e", "4": "a", "5": "s",
                       "7": "t", "$": "s", "@": "a"})
# Bitisik yazilsa da yakalanir (f.u.c.k, fuckyou)
_BAD_ANYWHERE = ("fuck", "bitch", "nigger", "nigga", "faggot", "dickhead", "asshole", "pussy", "pusy", "orospu", "orosbu",
                 "pezevenk", "amcik", "yarrak", "yarak", "siktir", "sikerim", "sikeyim", "kahpe", "gavat", "gotveren")
# Yalnizca tam kelime: baska adlarin icinde gecebilir (Sikma, Niger, Scunthorpe)
_BAD_WORDS = {"sik", "siki", "soktu", "amk", "aq", "pic", "ibne", "fuk", "shit", "shity", "bulshit", "whore", "slut", "cunt",
              "cock", "fag", "rape", "rapist", "nazi", "hitler", "retard", "anani", "ananin", "ananizi"}
_BAD_PREFIXES = ("sikt", "sikis", "siker", "sikim", "sikey", "sokt", "sokar", "sokay", "sokuy", "ibnel")


def is_offensive(raw):
    text = str(raw or "").translate(_FOLD).lower()
    joined = re.sub(r"[\W_]", "", text)
    squeezed = re.sub(r"(.)\1+", r"\1", joined)
    if any(w in joined or w in squeezed for w in _BAD_ANYWHERE):
        return True
    for token in re.findall(r"[^\W\d_]+", text):
        token = re.sub(r"(.)\1+", r"\1", token)
        if token in _BAD_WORDS or token.startswith(_BAD_PREFIXES):
            return True
    return False


def public_name(raw):
    """Tabloda gosterilecek ad; eski kayitlar da burada elenir."""
    return ANON_NAME if is_offensive(raw) else raw


def clean_ids(raw):
    """Istemciden gelen kariyer kimlikleri (sahiplenme icin)."""
    ids = raw if isinstance(raw, list) else []
    return [str(x) for x in ids[:30] if re.fullmatch(r"[a-z0-9]{10,40}", str(x))]


def clean_name(raw):
    name = re.sub(r"[^\w .'\-]", "", str(raw or ""), flags=re.UNICODE)
    name = re.sub(r"\s+", " ", name).strip()[:24]
    if len(name) < 3:
        return None
    return public_name(name)


def _num(x, lo, hi):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if lo <= v <= hi and v == v else None


def validate(body):
    """Gelen kariyeri dogrula; (satir, hata)."""
    name = clean_name(body.get("name"))
    if not name:
        return None, "Bad name."
    pos, arch = body.get("pos"), body.get("arch")
    if pos not in POSS or arch not in ARCHS:
        return None, "Bad player."
    cid = str(body.get("id") or "")
    if not re.fullmatch(r"[a-z0-9]{10,40}", cid):
        return None, "Bad career id."
    seasons = body.get("seasons") or []
    if not 1 <= len(seasons) <= 23:
        return None, "Bad career length."
    counts = {k: 0 for k in AWARDS}
    pts_total, gp_total, ages = 0.0, 0, []
    v2 = body.get("v") == VERSION
    roles, teams, deep, ring_pts, star_rings = [], [], 0, 0.0, 0
    for s in seasons:
        gp = _num(s.get("gp"), 0, 82)
        ppg = _num(s.get("pts"), 0, 42)
        age = _num(s.get("age"), 18, 42)
        if gp is None or ppg is None or age is None:
            return None, "Bad season."
        aw = [str(x) for x in s.get("aw") or []]
        if v2:
            role = s.get("role")
            team = str(s.get("team") or "")
            po = s.get("po")
            if role not in ROLES or not re.fullmatch(r"[A-Z]{2,4}", team) or po not in (0, 1, 2, 3, 4, 5):
                return None, "Bad season."
            roles.append(role)
            teams.append(team)
            deep += po >= 2
            if "ring" in aw:
                if po != 5:
                    return None, "Bad awards."
                ring_pts += RING_BY_ROLE[role]
                star_rings += role == "star"
        if len(aw) != len(set(aw)) or any(x not in AWARDS for x in aw):
            return None, "Bad awards."
        if "fmvp" in aw and "ring" not in aw:
            return None, "Bad awards."
        if aw and gp == 0:
            return None, "Bad awards."
        for x in aw:
            counts[x] += 1
        pts_total += ppg * gp
        gp_total += int(gp)
        ages.append(int(age))
    if ages != sorted(ages) or len(set(ages)) != len(ages):
        return None, "Bad ages."
    if counts["roy"] > 1:
        return None, "Bad awards."
    gold = int(_num(body.get("gold") or 0, 0, 6) or 0)
    counts["gold"] = gold
    earnings = _num(body.get("earnings"), 0, 6000)
    if earnings is None:
        return None, "Bad earnings."
    if v2:
        if earnings > 250 * len(seasons):
            return None, "Bad earnings."
        clutch = _num(body.get("clutch") or 0, 0, 40)
        fame = _num(body.get("fame_peak") or 0, 0, 100)
        if clutch is None or fame is None or clutch != int(clutch) or clutch > deep:
            return None, "Bad career."
        goal = body.get("goal") if body.get("goal") in GOALS else None
        longest = longest_stint(teams)
        ok = bool(goal) and goal_done(goal, counts, pts_total, star_rings, longest)
        sc, parts = legacy_of(counts, pts_total, ring_pts, int(clutch), longest, fame, earnings, goal, ok)
        hof = hof_pct2(sc)
    else:
        sc, parts, hof = score_of(counts, pts_total), None, None
        hof = hof_pct(sc)
    row = {"career_id": cid, "name": name, "pos": pos, "arch": arch, "seasons": len(seasons),
           "ppg": round(pts_total / max(gp_total, 1), 1), "pts": int(round(pts_total)),
           "rings": counts["ring"], "mvps": counts["mvp"], "allstars": counts["as"],
           "earnings": round(earnings, 1), "hof": hof, "score": round(sc, 3), "ver": VERSION if v2 else 1}
    if parts:
        row["parts"] = {k: round(v, 2) for k, v in parts.items()}
    return row, None
