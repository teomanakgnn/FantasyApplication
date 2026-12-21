"""
Google Search Console: hangi aramalarla geliyoruz, kac gosterim, tiklama, sira.

Kurulum (bir kez, Search Console sahibi yapar):
  1. Google Cloud'da bir servis hesabi olustur, "Google Search Console API"yi ac, JSON anahtar indir.
  2. Search Console > Ayarlar > Kullanicilar ve izinler: servis hesabinin e-postasini "Kisitli" kullanici olarak ekle.
  3. JSON'u GSC_SERVICE_ACCOUNT gizli degiskenine koy (duz JSON ya da base64). Istege bagli: GSC_SITE
     (ornek "sc-domain:hooplifenba.com" ya da "https://app.hooplifenba.com/"); bos ise hesabin gordugu
     mulklerden bu siteyi kapsayan secilir.
Veri 2-3 gun geriden gelir (Search Console boyle). Sonuclar 6 saat bellekte tutulur.
"""
import base64
import json
import os
import time
from datetime import date, timedelta
from urllib.parse import quote

import requests

API = "https://www.googleapis.com/webmasters/v3"
SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
_CACHE = {}
_TOKEN = {"v": None, "exp": 0}


def _info():
    raw = (os.environ.get("GSC_SERVICE_ACCOUNT") or "").strip()
    if not raw:
        return None
    try:
        if not raw.startswith("{"):
            raw = base64.b64decode(raw).decode("utf-8")
        return json.loads(raw)
    except Exception:
        return None


def configured():
    return _info() is not None


def service_email():
    i = _info()
    return (i or {}).get("client_email", "")


def _token():
    if _TOKEN["v"] and time.time() < _TOKEN["exp"] - 60:
        return _TOKEN["v"]
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account
    creds = service_account.Credentials.from_service_account_info(_info(), scopes=[SCOPE])
    creds.refresh(Request())
    _TOKEN["v"], _TOKEN["exp"] = creds.token, time.time() + 3000
    return creds.token


def _get(path):
    r = requests.get(f"{API}{path}", headers={"Authorization": f"Bearer {_token()}"}, timeout=20)
    r.raise_for_status()
    return r.json()


def _post(path, body):
    r = requests.post(f"{API}{path}", headers={"Authorization": f"Bearer {_token()}"}, json=body, timeout=30)
    r.raise_for_status()
    return r.json()


def site():
    """Kullanilacak mulk: GSC_SITE ya da hesabin gordugu, bu siteyi kapsayan mulk."""
    want = (os.environ.get("GSC_SITE") or "").strip()
    if want:
        return want
    entries = _get("/sites").get("siteEntry") or []
    usable = [e["siteUrl"] for e in entries if e.get("permissionLevel") != "siteUnverifiedUser"]
    for pref in ("sc-domain:hooplifenba.com", "https://app.hooplifenba.com/", "https://hooplifenba.com/"):
        if pref in usable:
            return pref
    return usable[0] if usable else None


def report(days=28):
    """Son N gun (Search Console 2-3 gun geriden gelir): toplamlar, sorgular, sayfalar, ulkeler, gunluk seri."""
    key = ("r", days)
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < 6 * 3600:
        return hit[1]
    if not configured():
        return {"ready": False, "email": ""}
    try:
        prop = site()
        if not prop:
            return {"ready": False, "email": service_email(), "error": "The service account cannot see any Search Console property yet."}
        end = date.today() - timedelta(days=2)
        start = end - timedelta(days=days - 1)
        base = {"startDate": start.isoformat(), "endDate": end.isoformat(), "dataState": "all"}
        path = f"/sites/{quote(prop, safe='')}/searchAnalytics/query"

        def rows(dims, limit):
            return _post(path, {**base, "dimensions": dims, "rowLimit": limit}).get("rows") or []

        tot = (_post(path, base).get("rows") or [{}])[0]
        out = {"ready": True, "site": prop, "start": start.isoformat(), "end": end.isoformat(), "days": days,
               "totals": {k: tot.get(k, 0) for k in ("clicks", "impressions", "ctr", "position")},
               "queries": rows(["query"], 50), "pages": rows(["page"], 30), "countries": rows(["country"], 12),
               "daily": sorted(rows(["date"], days + 5), key=lambda r: r["keys"][0]),
               "devices": rows(["device"], 5)}
        # Firsatlar: cok gosterim, ilk sayfanin altinda (8-20. sira) - biraz ilerlerse tiklama getirecek sorgular
        out["chances"] = sorted((r for r in out["queries"] if 8 <= r.get("position", 99) <= 20 and r.get("impressions", 0) >= 20),
                                key=lambda r: -r["impressions"])[:12]
    except Exception as exc:
        out = {"ready": False, "email": service_email(), "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
        _CACHE[key] = (time.time() - 6 * 3600 + 300, out)          # hata 5 dakika tutulur
        return out
    _CACHE[key] = (time.time(), out)
    return out
