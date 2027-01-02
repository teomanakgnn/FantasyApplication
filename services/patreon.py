"""
Patreon uyeligi -> HoopLife Pro.

Akis: uye "Connect Patreon" der, Patreon'da izin verir (yalnizca "identity": bizim sayfamizdaki
uyeligi gorunur, e-postasi istenmez), Patreon kimligi hesaba yazilir ve odenmis donem kadar Pro
acilir. Sonraki aylar, iptaller ve sonradan katilmalar imzali webhook ile gelir.

Patreon suresi users.patreon_until'da, davet ve kod ile kazanilan Pro'dan (plan_expires_at) AYRI
tutulur: abonelik bitince davetle kazanilmis gunler silinmesin. Odeme ve kart bilgisi yalnizca
Patreon'da; erisim anahtari saklanmaz.
"""
import hashlib
import hmac
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import requests

import config

AUTHORIZE = "https://www.patreon.com/oauth2/authorize"
TOKEN = "https://www.patreon.com/api/oauth2/token"
IDENTITY = "https://www.patreon.com/api/oauth2/v2/identity"
AGENT = {"User-Agent": "HoopLife NBA - Website"}        # basliksiz istekleri Patreon 403 ile dusuruyor
MEMBER_FIELDS = "patron_status,currently_entitled_amount_cents,last_charge_date,next_charge_date,pledge_cadence"
GRACE = timedelta(days=3)          # yenileme bildirimi gecikirse Pro bir anda kapanmasin
EVENTS = ("members:create", "members:update", "members:delete",
          "members:pledge:create", "members:pledge:update", "members:pledge:delete")


def enabled():
    """Dort ayarin dordu de olmadan abonelik dugmesi hic gorunmez (webhook'suz yenileme ve iptal islenemez)."""
    return bool(config.PATREON_URL and config.PATREON_CLIENT_ID and config.PATREON_CLIENT_SECRET
                and config.PATREON_WEBHOOK_SECRET)


def redirect_uri():
    return config.SITE_URL.rstrip("/") + "/auth/patreon/callback"


def authorize_url(state):
    return AUTHORIZE + "?" + urlencode({"response_type": "code", "client_id": config.PATREON_CLIENT_ID,
                                        "redirect_uri": redirect_uri(), "scope": "identity", "state": state})


def _when(value):
    """Patreon tarihi -> saat dilimsiz UTC (veritabanindaki gibi)."""
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d.astimezone(timezone.utc).replace(tzinfo=None) if d.tzinfo else d


def paid_until(attrs, now=None):
    """Uyelik bilgisinden Pro'nun bitecegi an; odenmis bir hak yoksa None."""
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    if int(attrs.get("currently_entitled_amount_cents") or 0) <= 0:
        return None
    upcoming = _when(attrs.get("next_charge_date"))
    if upcoming and upcoming > now:
        return upcoming + GRACE
    months = max(1, min(int(attrs.get("pledge_cadence") or 1), 12))
    last = _when(attrs.get("last_charge_date"))
    # Iptal eden uye: odedigi donemin sonuna kadar hakki surer. Tarih hic yoksa bir donem.
    until = (last or now) + timedelta(days=31 * months) + GRACE
    return until if until > now else None


def fetch_member(code):
    """OAuth kodu -> (patreon kimligi, Pro bitisi ya da None). Ag ya da yetki hatasinda istisna."""
    tok = requests.post(TOKEN, timeout=12, headers=AGENT, data={
        "code": code, "grant_type": "authorization_code", "client_id": config.PATREON_CLIENT_ID,
        "client_secret": config.PATREON_CLIENT_SECRET, "redirect_uri": redirect_uri()})
    tok.raise_for_status()
    res = requests.get(IDENTITY, timeout=12, headers={**AGENT, "Authorization": f"Bearer {tok.json()['access_token']}"},
                       params={"include": "memberships", "fields[member]": MEMBER_FIELDS})
    res.raise_for_status()
    body = res.json()
    # "identity.memberships" istenmedigi icin yalnizca bizim sayfamizdaki uyelik doner
    ends = [paid_until(x.get("attributes") or {}) for x in body.get("included") or [] if x.get("type") == "member"]
    return str(body["data"]["id"]), max((e for e in ends if e), default=None)


def valid_signature(raw, signature):
    """X-Patreon-Signature: govdenin webhook sirriyla HMAC-MD5 ozeti."""
    if not config.PATREON_WEBHOOK_SECRET or not signature:
        return False
    good = hmac.new(config.PATREON_WEBHOOK_SECRET.encode(), raw, hashlib.md5).hexdigest()
    return hmac.compare_digest(good.encode(), signature.strip().lower().encode("utf-8", "ignore"))


def from_webhook(event, payload):
    """(patreon kimligi, Pro bitisi) ya da bizi ilgilendirmiyorsa None."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if event not in EVENTS or not isinstance(data, dict) or data.get("type") != "member":
        return None
    user = (((data.get("relationships") or {}).get("user") or {}).get("data") or {}).get("id")
    if not user:
        return None
    return str(user), None if event == "members:delete" else paid_until(data.get("attributes") or {})
