"""
Uygulama ayarlari.

Sunucuda (Fly.io) ayarlar ortam degiskenlerinden gelir. Yerel
gelistirmede ortam degiskeni tanimli degilse eski Streamlit dosyasi
(.streamlit/secrets.toml) okunur; boylece makinedeki mevcut sirlar
tasinmadan calisir. Bu dosya depoya girmez (.gitignore).
"""
import os
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    tomllib = None

ROOT = Path(__file__).resolve().parent
_SECRETS_FILE = ROOT / ".streamlit" / "secrets.toml"


def _load_file():
    if tomllib is None or not _SECRETS_FILE.exists():
        return {}
    try:
        with open(_SECRETS_FILE, "rb") as fh:
            return tomllib.load(fh)
    except Exception:
        return {}


_FILE = _load_file()


def get(name, default=None):
    """Ortam degiskeni, yoksa yerel sir dosyasi, yoksa varsayilan."""
    value = os.environ.get(name)
    # Panelden yapistirilan degerlerde gorunmez satir sonu (CR) kalabiliyor;
    # veritabani adresi bu yuzden cozulemiyordu. Her deger kirpiliyor.
    if value is not None:
        value = value.strip()
    if value not in (None, ""):
        return value
    for key in (name, name.lower()):
        if key in _FILE and _FILE[key] not in (None, ""):
            return _FILE[key]
    return default


def flag(name, default=False):
    value = get(name)
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on")


# Canli ortam mi? Cerezlerin Secure bayragi buna bagli.
PRODUCTION = flag("PRODUCTION", default=bool(os.environ.get("RAILWAY_ENVIRONMENT")))

SITE_URL = get("SITE_URL", "https://app.hooplifenba.com")
GOOGLE_ANALYTICS_ID = get("GOOGLE_ANALYTICS_ID")
# "Buy me a coffee" dugmesi (bos ise gizli): ornek https://buymeacoffee.com/kullanici
BUYMEACOFFEE_URL = get("BUYMEACOFFEE_URL") or ""
# Tutara ozel odeme baglantilari: "1=https://...,2=https://...,5=...,10=...". Bos ise tek destek dugmesi cikar
# (Buy Me a Coffee ana baglantisi tutari hazir sectiremiyor; her tutar icin ayri "Extra" acilirsa buraya yazilir).
SUPPORT_LINKS = [tuple(x.strip().split("=", 1)) for x in (get("SUPPORT_LINKS") or "").split(",") if "=" in x]
# NBA Auction yapay zeka hakemi: anahtar yoksa oyun kendi puanlama motorunu kullanir
ANTHROPIC_API_KEY = get("ANTHROPIC_API_KEY") or ""
AUCTION_AI_MODEL = get("AUCTION_AI_MODEL") or "claude-opus-5-5"
AUCTION_AI_DAILY = int(get("AUCTION_AI_DAILY") or 200)
# Google Ads: etiket (AW-...) ve istege bagli kayit donusumu etiketi
# (Ads > Donusumler > etiket kurulumu > "send_to" degerinin / sonrasi).
GOOGLE_ADS_ID = get("GOOGLE_ADS_ID")
# Search Console / Bing Webmaster site dogrulama etiketleri (HTML tag yontemi; content degeri)
GOOGLE_SITE_VERIFICATION = get("GOOGLE_SITE_VERIFICATION") or ""
BING_SITE_VERIFICATION = get("BING_SITE_VERIFICATION") or ""
# AdSense: yayinci kimligi (ca-pub-...) ve duyarli reklam birimi. Bos ise sitede hic reklam yok.
ADSENSE_CLIENT = get("ADSENSE_CLIENT") or ""
ADSENSE_SLOT = get("ADSENSE_SLOT") or ""
GOOGLE_ADS_SIGNUP_LABEL = get("GOOGLE_ADS_SIGNUP_LABEL")

YAHOO_CLIENT_ID = get("YAHOO_CLIENT_ID")
YAHOO_CLIENT_SECRET = get("YAHOO_CLIENT_SECRET")

ESPN_S2 = get("ESPN_S2") or get("espn_s2")
ESPN_SWID = get("ESPN_SWID") or get("swid")
# Yalnizca yoneticinin kadrosunu ESPN'de dizmek icin (okuma cerezlerinden ayri:
# boylece yoneticinin ozel ligleri baskalarinin sorgularinda acilmaz)
ESPN_WRITE_S2 = get("ESPN_WRITE_S2")
ESPN_WRITE_SWID = get("ESPN_WRITE_SWID")

# E-posta (Resend). Anahtar yoksa sifre sifirlama ve hata bildirimi kapali.
RESEND_API_KEY = get("RESEND_API_KEY")
MAIL_FROM = get("MAIL_FROM", "HoopLife NBA <no-reply@hooplifenba.com>")
# Kullanicilara (sifre sifirlama) e-posta ancak alan adi Resend'de
# dogrulaninca gidebilir; o zamana kadar bu kapali.
PASSWORD_RESET_EMAIL = flag("PASSWORD_RESET_EMAIL")
# Hata bildirimleri yalnizca yoneticiye gider; Resend'in test gondericisi
# hesap sahibine alan adi dogrulamasi olmadan da teslim eder.
ALERT_EMAIL = get("ALERT_EMAIL")
ALERT_FROM = get("ALERT_FROM", "HoopLife alerts <onboarding@resend.dev>")

# Davet e-postalari (yonetici paneli /admin/outreach). Gonderen adres Resend'de
# dogrulanmis alan adinda olmali; cevaplar REPLY_TO'ya gider.
OUTREACH_FROM = get("OUTREACH_FROM", "Teoman from HoopLife <hello@hooplifenba.com>")
OUTREACH_REPLY_TO = get("OUTREACH_REPLY_TO", "hello@hooplifenba.com")
OUTREACH_DAILY_LIMIT = int(get("OUTREACH_DAILY_LIMIT", "90") or 90)   # Resend ucretsiz: 100/gun
# Abonelikten cikma linklerini imzalamak icin (tanimli degilse DB parolasindan turetilir)
SECRET_KEY = get("SECRET_KEY") or ("hl-" + (get("DB_PASSWORD") or "dev"))

# Kayit formunda bot korumasi (Cloudflare Turnstile). Anahtarlar yoksa kapali.
TURNSTILE_SITE_KEY = get("TURNSTILE_SITE_KEY")
TURNSTILE_SECRET_KEY = get("TURNSTILE_SECRET_KEY")
# Google ile giris (Google Cloud Console > OAuth client, Web application)
GOOGLE_CLIENT_ID = get("GOOGLE_CLIENT_ID")
GOOGLE_CLIENT_SECRET = get("GOOGLE_CLIENT_SECRET")

# Patreon uyeligi (HoopLife Pro, services/patreon.py). Dordu de dolu degilse abonelik dugmesi gorunmez.
PATREON_URL = get("PATREON_URL") or ""
PATREON_CLIENT_ID = get("PATREON_CLIENT_ID") or ""
PATREON_CLIENT_SECRET = get("PATREON_CLIENT_SECRET") or ""
PATREON_WEBHOOK_SECRET = get("PATREON_WEBHOOK_SECRET") or ""

# Hesap panelinde "Grant Pro" formunu gorebilen kullanici adlari.
ADMIN_USERNAMES = {u.strip() for u in (get("ADMIN_USERNAMES", "admin") or "").split(",")
                   if u.strip()}
