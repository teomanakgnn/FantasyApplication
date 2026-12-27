"""
Oyun skor tablolari: GOAT Quiz ve Six Degrees gunluk bulmacalari, Virtual GM
haftanin hamleleri, Time Machine en cok oynanan eslesmeler.

Gunluk oyunlarda kisi basina gunde tek kayit: uye kimligi ya da IP'nin tuzlu
ozeti (IP kendisi saklanmaz). Cevaplar ve zincirler sunucuda yeniden
dogrulanir; istemcinin soyledigi puan kullanilmaz.
"""
import hashlib
import time
from datetime import date

import config
from services.nba_pages import today_et

QUIZ = "goat"
DEGREES = "sixdeg"
VGM = "vgm"

_recent = {}


def day():
    return today_et()


def daily_seed(d=None, salt=0):
    d = d or day()
    return int(d.strftime("%Y%m%d")) * 7919 + salt


def daily_number(d=None):
    """Bulmaca numarasi: ilk gun 1."""
    return ((d or day()) - date(2026, 12, 18)).days + 1


def player_key(request, user):
    if user:
        return f"u{user['id']}"
    from web.core import client_ip
    ip = client_ip(request) or ""
    return "ip:" + hashlib.sha256((config.SECRET_KEY + ip).encode()).hexdigest()[:20]


def owner(user):
    return user["username"] if user else "Guest"


def throttle(key, seconds):
    """Ayni anahtar icin en fazla `seconds` saniyede bir (bellekte)."""
    now = time.time()
    if now - _recent.get(key, 0) < seconds:
        return False
    _recent[key] = now
    if len(_recent) > 20000:
        for k in [k for k, t in _recent.items() if now - t > 600]:
            _recent.pop(k, None)
    return True


def board(game, d=None, limit=5):
    """Gunun ilk N'i ve ozet."""
    from services.database import db
    if not db.available:
        return None
    d = d or day()
    top = []
    for r in db.game_top(game, d, limit):
        det = r["detail"] or {}
        top.append({"owner": r["owner"], "score": r["score"], **{k: det.get(k) for k in ("correct", "secs", "steps", "chain")}})
    st = db.game_stats(game, d) or {}
    return {"top": top, "n": int(st.get("n") or 0), "day": d.isoformat(), "number": daily_number(d), "alltime": alltime(game)}


def alltime(game, limit=5):
    """Tum zamanlar rekorlari: en iyi N (hangi gunun bulmacasi), toplam oynanma, oyuncu, gun."""
    from services.database import db
    if not db.available:
        return None
    top = []
    for r in db.game_top(game, None, limit):
        det = r["detail"] or {}
        top.append({"owner": r["owner"], "score": r["score"], "number": daily_number(r["day"]) if r.get("day") else None,
                    **{k: det.get(k) for k in ("correct", "secs", "steps")}})
    st = db.game_alltime(game)
    out = {"top": top, "n": int(st.get("n") or 0), "players": int(st.get("players") or 0), "days": int(st.get("days") or 0)}
    if game == QUIZ:
        out["perfect"] = db.game_count_where(game, "correct", 15)
    return out


# ==================== GOAT QUIZ ====================

def quiz_score(correct, secs):
    return correct * 1000 + max(0, 600 - int(secs))


# ==================== SIX DEGREES ====================

def check_chain(chain, a, b):
    """Zincir gecerli mi: a ile baslar, b ile biter, her halka takim arkadasi. Adim sayisi ya da None."""
    from services import history_games as hg
    if not isinstance(chain, list) or len(chain) < 2 or len(chain) > 12:
        return None
    chain = [str(x)[:20] for x in chain]
    if chain[0] != a or chain[-1] != b or len(set(chain)) != len(chain):
        return None
    for x, y in zip(chain, chain[1:]):
        if not hg.shared(x, y):
            return None
    return len(chain) - 1


def degrees_score(steps, secs):
    return (20 - steps) * 1000 + max(0, 999 - int(secs))
