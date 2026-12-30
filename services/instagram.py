"""
Instagram: her gun iki otomatik gonderi (icerik ve gorseller services/ig_posts.py, Hardwood cizimi ig_art.py).

  early 16:00 UTC (11:00 ET) ve late 22:00 UTC (17:00 ET); format haftanin gunune gore (WEEK), her format
  haftada iki kez: recap (dun gece, 3 kare), night (gecenin sayilari), hotcold, odds, slate (bu gece),
  stat (gunun istatistigi), duel. Icerikler ig_posts.py ve ig_formats.py; Reels ig_reels.py.
  Oyun (Grid, Mystery Player) paylasilmaz.

Gorseller /ig/{gun}/{slot}.jpg (ve carousel icin {slot}-2, {slot}-3) adresinden herkese acik: Instagram
resmi bu adresten ceker.

Yayin Instagram API ile (Instagram Login; graph.instagram.com). Anahtar /admin/instagram'dan
yapistirilir (app_settings "ig_token") ya da IG_ACCESS_TOKEN secret'i. Uzun omurlu anahtar 60 gun
gecerli, 6 gunde bir kendiliginden yenilenir. Facebook sayfa anahtari (EAA...) da olur: o zaman
graph.facebook.com ve IG_USER_ID kullanilir.

Ayni gun ve slot iki kez gonderilmez: app_settings'te "ig_post:{gun}:{slot}" anahtari atomik
olarak alinir. Yayindan once dusen deneme (gorsel kabul edilmedi vb.) en fazla 3 kez tekrarlanir;
yayin cagrisi gittikten sonraki hata tekrarlanmaz (cift gonderi olmasin).
"""
import json
import os
import threading
import time
import zlib
from datetime import date, datetime, timedelta, timezone

import requests

import config
from services import ig_posts
from services.database import db

SLOTS = {"early": (16, 0), "late": (22, 0)}
# Haftalik donus: her format haftada iki kez (pazartesi = 0). early 16:00 UTC, late 22:00 UTC.
WEEK = {0: ("recap", "slate"), 1: ("night", "stat"), 2: ("recap", "duel"), 3: ("hotcold", "slate"),
        4: ("night", "stat"), 5: ("odds", "duel"), 6: ("hotcold", "odds")}
FALLBACK = ["stat", "duel", "odds", "hotcold"]
WINDOW_H = 3                       # slot saatinden sonra bu kadar saat icinde gonderilir (makine yeniden baslarsa)
STUDIO_WAIT_H = 1                  # Studio gorseli gelmediyse eski cizime dusmeden once slottan sonra beklenen sure
MAX_TRIES = 3
REFRESH_DAYS = 6

_BUILT = {}
_LOCK = threading.Lock()


def _site():
    return config.SITE_URL.rstrip("/")


def utc_today():
    return datetime.now(timezone.utc).date()


# ==================== GONDERI ====================

def kind_for(day, slot):
    return WEEK[day.weekday()][0 if slot == "early" else 1]


def _make(kind, day, shift=0):
    """Bir formatin gonderisi; recap gece bitmediyse "pending"."""
    from services import ig_formats
    if kind == "recap":
        data = ig_posts.recap_data(day - timedelta(days=1))
        if data.get("pending"):
            return "pending"
        if data["games"] and data["top"]:
            return {"kind": "recap", "title": "Last night in the NBA", "images": ig_posts.recap_images(data, day),
                    "caption": ig_posts.recap_caption(data, day)}
        return None
    if kind == "stat":
        return ig_posts.stat_post(day, shift=shift)
    if kind == "duel" and shift:
        d = ig_formats.duel_data(day, shift=shift)
        return d and {"kind": "duel", "title": "Player duel", "images": [ig_formats.duel_image(d, day)],
                      "caption": ig_formats.duel_caption(d, day)}
    return ig_formats.build(kind, day)


def stored(day, slot):
    """GitHub Actions'in Studio'da (HTML/CSS, Chromium) cizip yukledigi gonderi ya da None."""
    import base64
    if not db.available:
        return None
    raw = db.setting(f"ig_render:{day.isoformat()}:{slot}")
    if not raw:
        return None
    try:
        d = json.loads(raw)
        return {"kind": d["kind"], "title": d["title"], "caption": d["caption"], "studio": True,
                "images": [base64.b64decode(x) for x in d["images"]]}
    except (ValueError, KeyError, TypeError):
        return None


def waiting(day, slot, now=None):
    """Studio gorseli henuz yuklenmedi ama hala bekleniyor mu? GitHub zamanlanmis isi saatlerce geciktirince
    sayfa ve otomatik gonderi eski cizime dusuyordu; eski cizim artik yalnizca slottan STUDIO_WAIT_H sonra."""
    h, m = SLOTS[slot]
    at = datetime(day.year, day.month, day.day, h, m, tzinfo=timezone.utc)
    if (now or datetime.now(timezone.utc)) >= at + timedelta(hours=STUDIO_WAIT_H):
        return False
    return not has_render(day, slot)


def has_render(day, slot):
    return bool(db.available and db.setting(f"ig_render:{day.isoformat()}:{slot}"))


def store_render(day, slot, kind, title, caption, images):
    """Studio gonderisini kaydet (scripts/make_studio.py -> /api/ig/post); eski cizimin onune gecer."""
    import base64
    db.set_setting(f"ig_render:{day.isoformat()}:{slot}", json.dumps({
        "kind": kind, "title": title, "caption": caption,
        "images": [base64.b64encode(x).decode("ascii") for x in images]}))
    for row in db.settings_like("ig_render:", 40)[14:]:          # bir haftadan eskiler silinir
        db.set_setting(row["key"], "")
    with _LOCK:
        _BUILT.pop((day, slot), None)


def build(day, slot):
    """{kind, title, images [JPEG], caption} ya da None. Bellekte tutulur (dun gecenin verisi degismez).
    Once Studio tasarimi (Actions yukler); beklenen sure dolduysa eski Pillow cizimi."""
    key = (day, slot)
    with _LOCK:
        hit = _BUILT.get(key)
        if hit and time.time() - hit[0] < (6 * 3600 if hit[1] else 600):
            return hit[1]
    try:
        post = stored(day, slot)
    except Exception as exc:
        print(f"instagram stored {slot} failed: {exc}")
        post = None
    if post:
        with _LOCK:
            _BUILT[key] = (time.time(), post)
        return post
    if waiting(day, slot):
        return None                                       # onbellege yazma: yukleme gelince hemen gorunsun
    kind = kind_for(day, slot)
    try:
        post = _make(kind, day)
    except Exception as exc:
        print(f"instagram {kind} failed: {exc}")
        post = None
    if post == "pending":
        post = None                                       # gece bitmedi: ozet sonra hazirlanir
    elif not post:                                        # veri yok (mac yok, yaz): baska format
        other = kind_for(day, "late" if slot == "early" else "early")
        for k in FALLBACK:
            if k in (kind, other):
                continue
            try:
                post = _make(k, day, shift=1)
            except Exception as exc:
                print(f"instagram fallback {k} failed: {exc}")
                post = None
            if post and post != "pending":
                break
        post = post if post != "pending" else None
    with _LOCK:
        if len(_BUILT) > 40:
            _BUILT.pop(min(_BUILT, key=lambda k: _BUILT[k][0]), None)
        _BUILT[key] = (time.time(), post)
    return post


def image_name(slot, i):
    return slot if i == 0 else f"{slot}-{i + 1}"


def parse_name(name):
    """'recap' -> ('recap', 0), 'recap-3' -> ('recap', 2)."""
    slot, _, n = name.partition("-")
    try:
        return slot, (int(n) - 1 if n else 0)
    except ValueError:
        return slot, -1


def image_url(day, slot, post, i=0):
    v = zlib.crc32(post["images"][i]) % 100000
    return f"{_site()}/ig/{day.isoformat()}/{image_name(slot, i)}.jpg?v={v}"


# ==================== INSTAGRAM API ====================

def _token():
    return (db.setting("ig_token") if db.available else None) or os.environ.get("IG_ACCESS_TOKEN", "").strip() or None


def _host(tok):
    return "https://graph.facebook.com/v23.0" if tok.startswith("EAA") else "https://graph.instagram.com/v23.0"


def _err(resp):
    try:
        e = resp.json().get("error") or {}
        return f"{e.get('type', 'Error')}: {e.get('message', resp.text[:200])}"
    except Exception:
        return f"HTTP {resp.status_code}: {resp.text[:200]}"


_ACCOUNT = {"tok": None, "v": None}


def account(tok=None):
    """{user_id, username} ya da {error}. Anahtar degismedikce bellekte."""
    tok = tok or _token()
    if not tok:
        return None
    if _ACCOUNT["tok"] == tok and _ACCOUNT["v"]:
        return _ACCOUNT["v"]
    host = _host(tok)
    try:
        if tok.startswith("EAA"):
            uid = os.environ.get("IG_USER_ID", "").strip()
            if not uid:
                return {"error": "Facebook page tokens also need the IG_USER_ID secret."}
            r = requests.get(f"{host}/{uid}", params={"fields": "username", "access_token": tok}, timeout=15)
            out = {"user_id": uid, "username": r.json().get("username")} if r.ok else {"error": _err(r)}
        else:
            r = requests.get(f"{host}/me", params={"fields": "user_id,username", "access_token": tok}, timeout=15)
            j = r.json() if r.ok else {}
            out = {"user_id": os.environ.get("IG_USER_ID", "").strip() or str(j.get("user_id") or j.get("id")),
                   "username": j.get("username")} if r.ok else {"error": _err(r)}
    except requests.RequestException as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}
    if "error" not in out:
        _ACCOUNT.update(tok=tok, v=out)
    return out


def connect(tok):
    """Yonetici sayfasindan yapistirilan anahtari dogrula ve kaydet."""
    tok = (tok or "").strip()
    if not tok:
        return {"error": "Paste an access token."}
    acc = account(tok)
    if not acc or acc.get("error"):
        return acc or {"error": "Token not accepted."}
    db.set_setting("ig_token", tok)
    db.set_setting("ig_token_at", datetime.now(timezone.utc).isoformat())
    return acc


def refresh_token():
    """Instagram Login anahtari 60 gun gecerli; REFRESH_DAYS'te bir yenilenir."""
    tok = _token()
    if not tok or tok.startswith("EAA") or not db.available:
        return None
    at = db.setting("ig_token_at")
    try:
        if at and datetime.now(timezone.utc) - datetime.fromisoformat(at) < timedelta(days=REFRESH_DAYS):
            return None
    except ValueError:
        pass
    r = requests.get("https://graph.instagram.com/refresh_access_token",
                     params={"grant_type": "ig_refresh_token", "access_token": tok}, timeout=15)
    if not r.ok:
        print(f"instagram token refresh failed: {_err(r)}")
        return False
    new = r.json().get("access_token")
    if new:
        db.set_setting("ig_token", new)
        db.set_setting("ig_token_at", datetime.now(timezone.utc).isoformat())
        _ACCOUNT.update(tok=None, v=None)
    return True


class _NotSent(Exception):
    """Yayin cagrisindan once dustu: tekrar denenebilir."""


def _wait(host, cid, tok):
    for _ in range(20):
        s = requests.get(f"{host}/{cid}", params={"fields": "status_code", "access_token": tok}, timeout=15)
        code = (s.json() if s.ok else {}).get("status_code")
        if code == "FINISHED":
            return
        if code in ("ERROR", "EXPIRED"):
            raise _NotSent(f"Media container {code}")
        time.sleep(3)


def _container(host, uid, tok, **fields):
    r = requests.post(f"{host}/{uid}/media", data={**fields, "access_token": tok}, timeout=60)
    if not r.ok:
        raise _NotSent(_err(r))
    cid = r.json()["id"]
    _wait(host, cid, tok)
    return cid


def publish(day, slot):
    """Gonderiyi Instagram'a koyar (birden cok gorsel: carousel). {media_id, permalink} doner; hata firlatir."""
    tok = _token()
    acc = account(tok) if tok else None
    if not acc or acc.get("error"):
        raise _NotSent((acc or {}).get("error") or "Instagram is not connected.")
    post = build(day, slot)
    if not post:
        raise _NotSent("Nothing to post (no data).")
    host, uid = _host(tok), acc["user_id"]
    imgs = post["images"]
    if len(imgs) == 1:
        cid = _container(host, uid, tok, image_url=image_url(day, slot, post), caption=post["caption"])
    else:
        kids = [_container(host, uid, tok, image_url=image_url(day, slot, post, i), is_carousel_item="true")
                for i in range(len(imgs))]
        cid = _container(host, uid, tok, media_type="CAROUSEL", children=",".join(kids), caption=post["caption"])
    r = requests.post(f"{host}/{uid}/media_publish", data={"creation_id": cid, "access_token": tok}, timeout=60)
    if not r.ok:
        raise RuntimeError(_err(r))
    mid = r.json()["id"]
    link = None
    try:
        p = requests.get(f"{host}/{mid}", params={"fields": "permalink", "access_token": tok}, timeout=15)
        link = p.json().get("permalink") if p.ok else None
    except requests.RequestException:
        pass
    return {"media_id": mid, "permalink": link, "kind": post["kind"]}


# ==================== ZAMANLAYICI ====================

def _key(day, slot):
    return f"ig_post:{day.isoformat()}:{slot}"


def log(day, slot):
    raw = db.setting(_key(day, slot)) if db.available else None
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def _save(day, slot, **entry):
    db.set_setting(_key(day, slot), json.dumps(entry))


def recent_log(limit=20):
    rows = db.settings_like("ig_post:", limit) if db.available else []
    out = []
    for r in rows:
        try:
            _, day, slot = r["key"].split(":")
            out.append(dict(json.loads(r["value"] or "{}"), day=day, slot=slot))
        except ValueError:
            continue
    return out


def paused():
    return db.available and db.setting("ig_paused") == "1"


def run_slot(day, slot, manual=False):
    """Bir slotu bir kez gonder (ayni gun/slot zaten gittiyse dokunmaz). Kaydi doner."""
    cur = log(day, slot)
    tries = (cur or {}).get("tries", 0)
    status = (cur or {}).get("status")
    if status in ("posted", "shared"):          # shared: telefondan elle paylasildi
        return cur
    if not manual and (status in ("pending", "failed") or (status == "retry" and tries >= MAX_TRIES)):
        return cur
    if manual and status == "pending":
        try:
            if datetime.now(timezone.utc) - datetime.fromisoformat(cur["at"]) < timedelta(minutes=15):
                return cur
        except (KeyError, ValueError):
            pass
    now = datetime.now(timezone.utc).isoformat()
    pending = json.dumps({"status": "pending", "at": now, "tries": tries + 1})
    if cur:
        _save(day, slot, status="pending", at=now, tries=tries + 1)
    elif not db.claim_setting(_key(day, slot), pending):
        return log(day, slot)
    try:
        res = publish(day, slot)
        entry = dict(status="posted", at=now, tries=tries + 1, **res)
    except _NotSent as exc:
        entry = dict(status="retry", at=now, tries=tries + 1, error=str(exc)[:300])
    except Exception as exc:          # yayin cagrisi gitti ama yanit bozuk: tekrar deneme (cift gonderi riski)
        entry = dict(status="failed", at=now, tries=tries + 1, error=f"{type(exc).__name__}: {str(exc)[:300]}")
    _save(day, slot, **entry)
    print(f"instagram {day} {slot}: {entry['status']} {entry.get('error', entry.get('permalink', ''))}")
    return entry


def tick(now=None):
    now = now or datetime.now(timezone.utc)
    if not _token() or paused():
        return
    try:
        refresh_token()
    except Exception as exc:
        print(f"instagram refresh error: {exc}")
    for slot, (h, m) in SLOTS.items():
        at = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if at <= now < at + timedelta(hours=WINDOW_H) and not waiting(at.date(), slot, now):
            run_slot(at.date(), slot)


def warm(now=None):
    """Gunun gonderileri ve reel'i onceden hazirlansin (telefondaki paylasim sayfasi beklemesin)."""
    now = now or datetime.now(timezone.utc)
    if now.hour < 9:
        return
    for slot in SLOTS:
        build(now.date(), slot)
    from services import ig_reels
    ig_reels.get(now.date())


def _loop():
    time.sleep(90)                     # acilista isinma bitsin
    while True:
        for job in (warm, tick):
            try:
                job()
            except Exception as exc:
                print(f"instagram {job.__name__} failed: {exc}")
        time.sleep(300)


def start():
    if not db.available or not config.PRODUCTION:
        return
    threading.Thread(target=_loop, daemon=True, name="instagram").start()


def schedule_for(day):
    """Yonetici sayfasi: o gunun iki slotu, saatleri ve durumlari."""
    out = []
    for slot, (h, m) in SLOTS.items():
        out.append({"slot": slot, "time": f"{h:02d}:{m:02d} UTC", "at": datetime(day.year, day.month, day.day, h, m, tzinfo=timezone.utc),
                    "log": log(day, slot)})
    return out
