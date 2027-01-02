"""
Veritabani katmani (Neon/Postgres).

Onceki surumdeki sorunlar ve cozumleri:

* ``is_pro`` dort ayri sorguda ``username = 'admin'`` diye sabit kodluydu.
  Artik ``users.plan`` sutunu var; Pro uyelik verinin kendisinde tutuluyor
  ve suresi dolabiliyor.
* Tek bir baglanti acik tutuluyordu. Neon bosta kalan baglantilari kapatir,
  bu da rastgele "connection already closed" hatalari demekti. Artik her
  sorgu kopmus baglantiyi bir kez yeniden kuruyor.
* Oturum anahtarlari veritabaninda duz metindi; veritabanini goren biri
  dogrudan oturum caliyordu. Artik yalnizca SHA-256 ozeti saklaniyor.
* ``verify_user`` kullanicinin parola ozetini de dondurup ``session_state``
  icine tasiyordu. Artik disariya yalnizca guvenli alanlar cikiyor.
* Izleme listesi islemleri yalniz satir kimligi aliyordu; baska bir
  kullanicinin satirini silmek mumkundu. Artik sahiplik sart.
* Giris denemelerinde hiz siniri yoktu.
* Sirlar tanimli degilse Streamlit ekrana yerel dosya yollarini basan
  kirmizi bir kutu koyuyordu. Artik katman sessizce devre disi kaliyor.
"""
import hashlib
import json
import re
import secrets
import uuid
from datetime import datetime, timedelta

import threading
import time

import bcrypt
import psycopg2
from psycopg2 import errors as pg_errors
from psycopg2.extras import RealDictCursor
from psycopg2.pool import ThreadedConnectionPool

import config

# ==================== PLANLAR ====================

PLAN_FREE = "free"
PLAN_PRO = "pro"
VALID_PLANS = (PLAN_FREE, PLAN_PRO)

# Ucretsiz planin sinirlari. Pro'da sinirsiz.
FREE_WATCHLIST_LIMIT = 10
FREE_SAVED_DRAFT_LIMIT = 2

# Giris denemesi hiz siniri
LOGIN_WINDOW_MINUTES = 15
LOGIN_MAX_FAILURES = 8

SESSION_DAYS = 30

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
MIN_PASSWORD_LENGTH = 8

# Kullanicidan gizlenecek alanlar (parola ozeti disariya cikmamali)
_PRIVATE_USER_FIELDS = {"password_hash", "reset_token", "reset_token_expires",
                        "reset_token_hash"}


def _hash_token(raw):
    """Oturum anahtarinin veritabaninda saklanan ozeti."""
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _public_user(row):
    """Veritabani satirini disariya verilebilir bir sozluge cevirir."""
    if not row:
        return None
    user = {k: v for k, v in dict(row).items() if k not in _PRIVATE_USER_FIELDS}
    plan = (user.get("plan") or PLAN_FREE).lower()
    expires = user.get("plan_expires_at")
    patreon_until = user.get("patreon_until")
    user["patreon_pro"] = bool(patreon_until and patreon_until > datetime.now())
    active = user["patreon_pro"] or (plan == PLAN_PRO and (expires is None or expires > datetime.now()))
    user["plan"] = plan
    user["is_pro"] = bool(active)
    return user


# Site ici baglanti etiketleri (?ref=...): tiklama sayilir, ziyaretcinin geldigi kaynak sayilmaz
INTERNAL_REF = r'^(rel-.*|career-(next|daily|end))$'


class Database:
    """Uygulamanin tek veritabani giris noktasi."""

    def __init__(self):
        self._pool = None
        self._pool_lock = threading.Lock()
        self._schema_ready = False
        self._win_tables_ready = False
        self._unavailable_reason = None
        self._last_failure = 0.0

    # ==================== BAGLANTI ====================

    def _credentials(self):
        """Sirlari okur. Tanimli degilse None doner (ekrana hata basmaz)."""
        host = config.get("DB_HOST")
        if not host:
            self._unavailable_reason = "missing_secrets"
            print("DB connection skipped: DB_HOST is not set")
            return None
        return {
            "host": host,
            "dbname": config.get("DB_NAME"),
            "user": config.get("DB_USER"),
            "password": config.get("DB_PASSWORD"),
            "port": int(config.get("DB_PORT", 5432) or 5432),
        }

    def _ensure_pool(self):
        """
        Baglanti havuzu. Web sunucusu istekleri paralel isliyor; tek bir
        paylasilan baglanti istekleri birbirinin transaction'ina
        karistirirdi. Havuz her istege kendi baglantisini verir.
        """
        if self._pool is not None:
            return self._pool
        # Veritabani ulasilamazken her istekte 10 saniyelik baglanti
        # denemesi yapmayalim: basarisiz denemeden sonra 30 saniye bekle.
        if time.time() - self._last_failure < 30:
            return None
        with self._pool_lock:
            if self._pool is not None:
                return self._pool
            creds = self._credentials()
            if not creds:
                return None
            try:
                self._pool = ThreadedConnectionPool(
                    1, 10, sslmode="require", connect_timeout=10,
                    keepalives=1, keepalives_idle=30, keepalives_interval=10,
                    keepalives_count=3, **creds)
            except Exception as exc:
                self._unavailable_reason = str(exc)
                self._last_failure = time.time()
                print(f"DB connection failed: {exc.__class__.__name__}: {exc}")
                return None
        self._ensure_schema()
        return self._pool

    def get_connection(self):
        """Geriye donuk uyumluluk: havuz kurulabiliyor mu."""
        return self._ensure_pool()

    @property
    def available(self):
        """Veritabani kullanilabilir mi? Ekrana hata basmadan kontrol eder."""
        return self._ensure_pool() is not None

    @property
    def unavailable_reason(self):
        return self._unavailable_reason

    def _run(self, sql, params=None, fetch=None, _retry=True):
        """
        Tek sorgu calistirir.

        fetch: None (sadece calistir), "one", "all", "value",
        "rowcount" (etkilenen satir sayisi -- sahiplik kontrollu
        silme/guncellemelerde "hicbir sey eslesmedi"yi ayirt etmek icin).
        Baglanti kopmussa bir kez yeni baglantiyla tekrar dener; Neon
        bosta kalan baglantilari kapattigi icin bu sart.
        """
        pool = self._ensure_pool()
        if pool is None:
            return None
        try:
            conn = pool.getconn()
        except Exception as exc:
            self._unavailable_reason = str(exc)
            return None
        broken = False
        try:
            factory = RealDictCursor if fetch in ("one", "all") else None
            with conn.cursor(cursor_factory=factory) as cur:
                # params bos tuple ise psycopg2 yine bicimlendirme
                # yapiyor ve SQL icindeki duz '%' (LIKE kaliplari)
                # patliyor. Parametresiz sorguda None gecilmeli.
                cur.execute(sql, params if params else None)
                if fetch == "one":
                    row = cur.fetchone()
                    result = dict(row) if row else None
                elif fetch == "all":
                    result = [dict(r) for r in cur.fetchall()]
                elif fetch == "value":
                    row = cur.fetchone()
                    result = row[0] if row else None
                elif fetch == "rowcount":
                    result = cur.rowcount
                else:
                    result = True
            conn.commit()
            return result
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            # Baglanti dusmus: havuzdan at, bir kez yenisiyle dene
            broken = True
            if _retry:
                pool.putconn(conn, close=True)
                conn = None
                return self._run(sql, params, fetch, _retry=False)
            return None
        except pg_errors.UniqueViolation:
            conn.rollback()
            raise
        except Exception as exc:
            print(f"DB error: {exc.__class__.__name__}: {exc}")
            try:
                conn.rollback()
            except Exception:
                broken = True
            return None
        finally:
            if conn is not None:
                try:
                    pool.putconn(conn, close=broken or conn.closed)
                except Exception:
                    pass

    def close(self):
        if self._pool is not None:
            self._pool.closeall()
        self._pool = None

    # ==================== SEMA ====================

    def _ensure_schema(self):
        """
        Eksik sutun/tablolari tamamlar. Her adim tekrar calistirilabilir,
        yani uygulama her acildiginda guvenle cagrilabilir.
        """
        if self._schema_ready:
            return
        steps = [
            # Plan sistemi: Pro uyelik artik veride
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS plan TEXT NOT NULL DEFAULT 'free'",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS plan_expires_at TIMESTAMP",
            # Patreon uyeligi (services/patreon.py): davetle kazanilan Pro'dan ayri sure
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS patreon_id TEXT",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS patreon_until TIMESTAMP",
            "CREATE UNIQUE INDEX IF NOT EXISTS users_patreon_id ON users (patreon_id) WHERE patreon_id IS NOT NULL",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP",
            # Oturum anahtarlari artik ozetleniyor
            "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS token_hash TEXT",
            "CREATE INDEX IF NOT EXISTS idx_sessions_token_hash ON sessions (token_hash)",
            "CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions (user_id)",
            "CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions (expires_at)",
            "CREATE INDEX IF NOT EXISTS idx_watchlists_user ON watchlists (user_id)",
            # Sifre sifirlama: yalnizca anahtarin ozeti ve son gecerlilik saklanir.
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS reset_token_hash TEXT",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS reset_token_expires TIMESTAMP",
            # Tercih yazimi ON CONFLICT (user_id) kullaniyor; bu kural olmadan
            # her kayit hata veriyordu ve spoiler ayari hic saklanamiyordu.
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_user_preferences_user ON user_preferences (user_id)",
            # Giris denemesi hiz siniri
            """CREATE TABLE IF NOT EXISTS login_attempts (
                   id SERIAL PRIMARY KEY,
                   username TEXT NOT NULL,
                   ip_address TEXT,
                   success BOOLEAN NOT NULL DEFAULT FALSE,
                   attempted_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
               )""",
            "CREATE INDEX IF NOT EXISTS idx_login_attempts ON login_attempts (username, attempted_at)",
            # Trivia gecmisi ve serisi. Bu iki tablo hic olusturulmamisti;
            # yazma sessizce basarisiz oluyor, seri hep 0 kaliyordu.
            """CREATE TABLE IF NOT EXISTS user_trivia_history (
                   user_id INTEGER NOT NULL,
                   played_date DATE NOT NULL,
                   correct BOOLEAN,
                   PRIMARY KEY (user_id, played_date)
               )""",
            """CREATE TABLE IF NOT EXISTS user_trivia_streak (
                   user_id INTEGER PRIMARY KEY,
                   streak INTEGER NOT NULL DEFAULT 0,
                   last_played DATE
               )""",
            "ALTER TABLE user_trivia_streak ADD COLUMN IF NOT EXISTS last_played DATE",
            # Suren mock draftlar: sunucu yeniden baslayinca (her yayinda)
            # kullanicinin yarim draft'i kaybolmasin diye her hamlede yaziliyor.
            """CREATE TABLE IF NOT EXISTS live_drafts (
                   id TEXT PRIMARY KEY,
                   owner TEXT NOT NULL,
                   state JSONB NOT NULL,
                   saved_id INTEGER,
                   updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
               )""",
            "CREATE INDEX IF NOT EXISTS idx_live_drafts_updated ON live_drafts (updated_at)",
            # Gunluk gizemli oyuncu: gunun cevabi ilk istekte secilip yaziliyor;
            # kadro gun icinde degisse de herkes ayni oyuncuyu tahmin eder.
            """CREATE TABLE IF NOT EXISTS daily_player (
                   game_date DATE PRIMARY KEY,
                   player_id TEXT NOT NULL,
                   data JSONB NOT NULL
               )""",
            # Ziyaretci sayaci (services/visits.py): IP yok, gunluk ozet var
            """CREATE TABLE IF NOT EXISTS page_views (
                   id BIGSERIAL PRIMARY KEY,
                   ts TIMESTAMP NOT NULL DEFAULT NOW(),
                   visitor TEXT NOT NULL,
                   country TEXT,
                   country_name TEXT,
                   path TEXT,
                   source TEXT,
                   device TEXT
               )""",
            "CREATE INDEX IF NOT EXISTS idx_page_views_ts ON page_views (ts)",
            # Site temasi: hangi tema ne kadar kullaniliyor (yonetici paneli)
            "ALTER TABLE page_views ADD COLUMN IF NOT EXISTS theme TEXT",
            # Site sohbeti (web/routes/chat.py): son mesajlar yeniden baslatmada geri gelsin
            """CREATE TABLE IF NOT EXISTS chat_messages (
                   id TEXT PRIMARY KEY,
                   ts TIMESTAMP NOT NULL DEFAULT NOW(),
                   item JSONB NOT NULL
               )""",
            "CREATE INDEX IF NOT EXISTS idx_chat_messages_ts ON chat_messages (ts)",
            # Ortak baglantisi tiklamalari (services/partners.py): IP yok, gunluk ozet var
            """CREATE TABLE IF NOT EXISTS partner_clicks (
                   id BIGSERIAL PRIMARY KEY,
                   ts TIMESTAMP NOT NULL DEFAULT NOW(),
                   visitor TEXT NOT NULL,
                   country TEXT,
                   country_name TEXT,
                   device TEXT,
                   partner TEXT NOT NULL,
                   place TEXT NOT NULL
               )""",
            "CREATE INDEX IF NOT EXISTS idx_partner_clicks_ts ON partner_clicks (ts)",
            """CREATE TABLE IF NOT EXISTS theme_picks (
                   id BIGSERIAL PRIMARY KEY,
                   ts TIMESTAMP NOT NULL DEFAULT NOW(),
                   theme TEXT NOT NULL,
                   prev TEXT
               )""",
            # Mystery Player istatistikleri: giris yapan kullanicinin serisi her cihazda
            """CREATE TABLE IF NOT EXISTS daily_stats (
                   user_id INTEGER PRIMARY KEY,
                   stats JSONB NOT NULL,
                   updated_at TIMESTAMP NOT NULL DEFAULT NOW()
               )""",
            # Kayitli fantasy ligleri ve gonderilen uyarilar
            """CREATE TABLE IF NOT EXISTS user_leagues (
                   id SERIAL PRIMARY KEY,
                   user_id INTEGER NOT NULL,
                   platform TEXT NOT NULL,
                   league_ref TEXT NOT NULL,
                   team_id TEXT,
                   name TEXT,
                   email_alerts BOOLEAN NOT NULL DEFAULT TRUE,
                   added_at TIMESTAMP NOT NULL DEFAULT NOW(),
                   UNIQUE (user_id, platform, league_ref)
               )""",
            """CREATE TABLE IF NOT EXISTS league_alert_log (
                   user_id INTEGER NOT NULL,
                   alert_key TEXT NOT NULL,
                   sent_at TIMESTAMP NOT NULL DEFAULT NOW(),
                   PRIMARY KEY (user_id, alert_key)
               )""",
            # Davet e-postalari: kime ne zaman gitti, kim abonelikten cikti
            """CREATE TABLE IF NOT EXISTS outreach_contacts (
                   email TEXT PRIMARY KEY,
                   name TEXT,
                   status TEXT NOT NULL DEFAULT 'pending',
                   send_count INTEGER NOT NULL DEFAULT 0,
                   last_error TEXT,
                   added_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                   sent_at TIMESTAMP,
                   unsubscribed_at TIMESTAMP
               )""",
            # Lig eslesme skor tahminleri (haftalik, Pazartesi 23:59 Londra'da kapanir)
            """CREATE TABLE IF NOT EXISTS league_predictions (
                   user_id INTEGER NOT NULL,
                   league_ref TEXT NOT NULL,
                   season INTEGER NOT NULL,
                   period INTEGER NOT NULL,
                   matchup_id INTEGER NOT NULL,
                   home INTEGER NOT NULL,
                   away INTEGER NOT NULL,
                   saved_at TIMESTAMP NOT NULL DEFAULT NOW(),
                   PRIMARY KEY (user_id, league_ref, season, period, matchup_id)
               )""",
            # Google ile giris: hesabin Google kimligi (sub)
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS google_sub TEXT",
            "CREATE UNIQUE INDEX IF NOT EXISTS users_google_sub ON users (google_sub)",
            # Mac simulasyonlari (gunde 2 mac, 5.000 senaryo; JSON)
            """CREATE TABLE IF NOT EXISTS game_sims (
                   game_id TEXT PRIMARY KEY,
                   day DATE NOT NULL,
                   payload TEXT NOT NULL,
                   created_at TIMESTAMP NOT NULL DEFAULT NOW()
               )""",
            # Watch party sohbeti ve tepkileri (mac basina oda)
            """CREATE TABLE IF NOT EXISTS watch_messages (
                   id SERIAL PRIMARY KEY,
                   game_id TEXT NOT NULL,
                   user_id INTEGER NOT NULL,
                   username TEXT NOT NULL,
                   kind TEXT NOT NULL DEFAULT 'msg',
                   body TEXT NOT NULL,
                   created_at TIMESTAMP NOT NULL DEFAULT NOW()
               )""",
            "CREATE INDEX IF NOT EXISTS watch_messages_game ON watch_messages (game_id, id)",
            # Gunluk oyun serileri (giris yapan kullanici: her cihazda ayni)
            """CREATE TABLE IF NOT EXISTS game_streaks (
                   user_id INTEGER NOT NULL,
                   game TEXT NOT NULL,
                   last INTEGER NOT NULL DEFAULT 0,
                   streak INTEGER NOT NULL DEFAULT 0,
                   PRIMARY KEY (user_id, game)
               )""",
            # Davet sistemi: her uyenin kisisel kodu, kimin davetiyle geldigi
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS invite_code TEXT",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS referred_by INTEGER",
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_users_invite_code ON users (invite_code)",
            # Kayit kaynagi (utm/ref) ve Pro kodlari
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS signup_source TEXT",
            # Oturum acik kalsa da uyenin geri donup donmedigi buradan olculur
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_seen TIMESTAMP",
            """CREATE TABLE IF NOT EXISTS promo_codes (
                   code TEXT PRIMARY KEY,
                   pro_days INTEGER NOT NULL DEFAULT 30,
                   max_uses INTEGER NOT NULL DEFAULT 100,
                   uses INTEGER NOT NULL DEFAULT 0,
                   note TEXT,
                   created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
               )""",
            """CREATE TABLE IF NOT EXISTS promo_redemptions (
                   code TEXT NOT NULL,
                   user_id INTEGER NOT NULL,
                   redeemed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                   PRIMARY KEY (code, user_id)
               )""",
            # Gunluk kazi kazan: hangi oyunlarda ipucu var (tarayiciya gitmez), kazindi mi, bulunanlar
            """CREATE TABLE IF NOT EXISTS scratch_cards (
                   user_id INTEGER NOT NULL,
                   day DATE NOT NULL,
                   games TEXT NOT NULL,
                   found TEXT NOT NULL DEFAULT '[]',
                   scratched BOOLEAN NOT NULL DEFAULT FALSE,
                   created_at TIMESTAMP NOT NULL DEFAULT NOW(),
                   PRIMARY KEY (user_id, day)
               )""",
            # NBA Career liderlik tablosu (biten kariyerler; sunucu dogrulayip puanlar)
            """CREATE TABLE IF NOT EXISTS career_scores (
                   id SERIAL PRIMARY KEY,
                   career_id TEXT UNIQUE NOT NULL,
                   user_id INTEGER,
                   owner TEXT NOT NULL,
                   name TEXT NOT NULL,
                   pos TEXT, arch TEXT,
                   seasons INTEGER, ppg REAL, pts INTEGER,
                   rings INTEGER, mvps INTEGER, allstars INTEGER,
                   earnings REAL, hof INTEGER, score REAL NOT NULL,
                   ip TEXT,
                   created_at TIMESTAMP NOT NULL DEFAULT NOW()
               )""",
            "CREATE INDEX IF NOT EXISTS career_scores_score ON career_scores (score DESC)",
            "CREATE INDEX IF NOT EXISTS career_scores_user ON career_scores (user_id) WHERE user_id IS NOT NULL",
            # Daily Career Challenge: gunun numarasi (bos: serbest kariyer)
            "ALTER TABLE career_scores ADD COLUMN IF NOT EXISTS daily INTEGER",
            "CREATE INDEX IF NOT EXISTS career_scores_daily ON career_scores (daily, score DESC) WHERE daily IS NOT NULL",
            # Gunluk 3x3 Grid: her karede hangi oyuncu kac kez secildi (nadirlik puani)
            """CREATE TABLE IF NOT EXISTS grid_picks (
                   puzzle INTEGER NOT NULL, cell SMALLINT NOT NULL, pid TEXT NOT NULL, n INTEGER NOT NULL DEFAULT 0,
                   PRIMARY KEY (puzzle, cell, pid)
               )""",
            # Career surum 2 (miras puani): tum zamanlar tablosu yalnizca ayni surumden
            "ALTER TABLE career_scores ADD COLUMN IF NOT EXISTS ver SMALLINT NOT NULL DEFAULT 1",
            "CREATE INDEX IF NOT EXISTS career_scores_ver ON career_scores (ver, score DESC)",
            # Oyun skor tablolari (GOAT Quiz, Six Degrees, Virtual GM): gunluk ve genel
            """CREATE TABLE IF NOT EXISTS game_scores (
                   id SERIAL PRIMARY KEY,
                   game TEXT NOT NULL,
                   day DATE NOT NULL,
                   user_id INTEGER,
                   owner TEXT NOT NULL,
                   score REAL NOT NULL,
                   detail JSONB,
                   player TEXT,
                   created_at TIMESTAMP NOT NULL DEFAULT NOW()
               )""",
            "CREATE INDEX IF NOT EXISTS game_scores_board ON game_scores (game, day, score DESC)",
            "CREATE UNIQUE INDEX IF NOT EXISTS game_scores_once ON game_scores (game, day, player) WHERE player IS NOT NULL",
            # Time Machine: hangi eslesme kac kez oynandi, kim kac kez kazandi
            """CREATE TABLE IF NOT EXISTS tm_matchups (
                   key TEXT PRIMARY KEY,
                   a TEXT NOT NULL,
                   b TEXT NOT NULL,
                   runs INTEGER NOT NULL DEFAULT 0,
                   a_wins INTEGER NOT NULL DEFAULT 0,
                   updated_at TIMESTAMP NOT NULL DEFAULT NOW()
               )""",
            "CREATE INDEX IF NOT EXISTS tm_matchups_runs ON tm_matchups (runs DESC)",
            # Kayitli mock draftlar (eskiden ilk kayitta tembel olusturuluyordu)
            """CREATE TABLE IF NOT EXISTS mock_drafts (
                   id SERIAL PRIMARY KEY,
                   user_id INTEGER NOT NULL,
                   name TEXT NOT NULL,
                   state JSONB NOT NULL,
                   grade TEXT,
                   complete BOOLEAN DEFAULT FALSE,
                   format TEXT,
                   team_count INTEGER,
                   rounds INTEGER,
                   created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                   updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
               )""",
            # Uyenin dili (son giriste tarayicinin dili) ve memnuniyet anketi
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS lang TEXT",
            """CREATE TABLE IF NOT EXISTS app_settings (
                   key TEXT PRIMARY KEY,
                   value TEXT,
                   updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
               )""",
            """CREATE TABLE IF NOT EXISTS survey_sends (
                   user_id INTEGER PRIMARY KEY,
                   email TEXT NOT NULL,
                   lang TEXT,
                   status TEXT NOT NULL,
                   error TEXT,
                   sent_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
               )""",
            """CREATE TABLE IF NOT EXISTS survey_responses (
                   user_id INTEGER PRIMARY KEY,
                   lang TEXT,
                   freq TEXT,
                   sat INTEGER,
                   nps INTEGER,
                   features TEXT,
                   speed TEXT,
                   errors TEXT,
                   likes TEXT,
                   suggest TEXT,
                   created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                   updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
               )""",
            "ALTER TABLE survey_responses ADD COLUMN IF NOT EXISTS want TEXT",
            "ALTER TABLE survey_sends ADD COLUMN IF NOT EXISTS reminded_at TIMESTAMP",
        ]
        pool = self._pool
        if pool is None:
            return
        conn = pool.getconn()
        try:
            for sql in steps:
                try:
                    with conn.cursor() as cur:
                        cur.execute(sql)
                    conn.commit()
                except Exception:
                    # Tablo henuz yoksa veya yetki yoksa sessizce gec;
                    # uygulamanin acilisini engellememeli.
                    try:
                        conn.rollback()
                    except Exception:
                        pass
        finally:
            pool.putconn(conn)
        self._schema_ready = True

    # ==================== KAYIT / GIRIS ====================

    @staticmethod
    def validate_registration(username, email, password):
        """Kayit alanlarini dogrular. (ok, mesaj) doner."""
        username = (username or "").strip()
        email = (email or "").strip().lower()
        if not USERNAME_RE.match(username):
            return False, ("Username must be 3-32 characters and can contain "
                           "letters, numbers, dot, underscore or hyphen.")
        if not EMAIL_RE.match(email):
            return False, "Enter a valid email address."
        if len(password or "") < MIN_PASSWORD_LENGTH:
            return False, f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
        return True, ""

    def create_user(self, username, email, password):
        ok, message = self.validate_registration(username, email, password)
        if not ok:
            return False, message

        username = username.strip()
        email = email.strip().lower()
        pool = self._ensure_pool()
        if pool is None:
            return False, "Service is temporarily unavailable. Try again shortly."
        try:
            conn = pool.getconn()
        except Exception:
            return False, "Service is temporarily unavailable. Try again shortly."

        password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        try:
            # Kullanici ve tercihleri TEK islemde olusuyor; eskiden iki ayri
            # commit vardi ve ikincisi patlayinca tercihsiz kullanici kaliyordu.
            with conn.cursor() as cur:
                cur.execute("SELECT 1 FROM users WHERE LOWER(username) = LOWER(%s)", (username,))
                if cur.fetchone():
                    conn.rollback()
                    return False, "That username is taken."
                cur.execute("SELECT 1 FROM users WHERE LOWER(email) = LOWER(%s)", (email,))
                if cur.fetchone():
                    conn.rollback()
                    return False, "That email is already registered."
                cur.execute(
                    "INSERT INTO users (username, email, password_hash, plan) "
                    "VALUES (%s, %s, %s, %s) RETURNING id",
                    (username, email, password_hash, PLAN_FREE),
                )
                user_id = cur.fetchone()[0]
                cur.execute(
                    "INSERT INTO user_preferences (user_id, default_weights) VALUES (%s, %s)",
                    (user_id, json.dumps({"pts": 1, "reb": 1.2, "ast": 1.5,
                                          "stl": 3, "blk": 3, "to": -1})),
                )
            conn.commit()
            return True, "Account created."
        except pg_errors.UniqueViolation:
            conn.rollback()
            return False, "That username or email is already registered."
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            return False, "Could not create the account. Try again."
        finally:
            pool.putconn(conn)

    def _recent_failures(self, username):
        count = self._run(
            "SELECT COUNT(*) FROM login_attempts "
            "WHERE LOWER(username) = LOWER(%s) AND success = FALSE "
            "AND attempted_at > CURRENT_TIMESTAMP - INTERVAL '%s minutes'",
            (username, LOGIN_WINDOW_MINUTES),
            fetch="value",
        )
        return int(count or 0)

    def _record_attempt(self, username, success, ip_address=None):
        self._run(
            "INSERT INTO login_attempts (username, ip_address, success) VALUES (%s, %s, %s)",
            (username, ip_address, success),
        )

    def verify_user(self, username, password, ip_address=None):
        """
        Kullaniciyi dogrular.

        Basarisiz denemeler sayilir; kisa surede cok deneme olursa hesap
        gecici olarak kilitlenir. Donen sozlukte parola ozeti YOKTUR.
        """
        username = (username or "").strip()
        if not username or not password:
            return None
        if self.get_connection() is None:
            return None

        if self._recent_failures(username) >= LOGIN_MAX_FAILURES:
            return "locked"

        row = self._run(
            "SELECT * FROM users WHERE LOWER(username) = LOWER(%s) OR LOWER(email) = LOWER(%s)",
            (username, username),
            fetch="one",
        )
        stored = (row or {}).get("password_hash")
        ok = False
        if stored:
            try:
                ok = bcrypt.checkpw(password.encode("utf-8"), stored.encode("utf-8"))
            except ValueError:
                ok = False

        self._record_attempt(username, ok, ip_address)
        if not ok:
            return None

        self._run("UPDATE users SET last_login = CURRENT_TIMESTAMP WHERE id = %s", (row["id"],))
        return _public_user(row)

    def change_password(self, user_id, current_password, new_password):
        if len(new_password or "") < MIN_PASSWORD_LENGTH:
            return False, f"New password must be at least {MIN_PASSWORD_LENGTH} characters."
        row = self._run("SELECT password_hash FROM users WHERE id = %s", (user_id,), fetch="one")
        if not row:
            return False, "Account not found."
        try:
            if not bcrypt.checkpw(current_password.encode("utf-8"),
                                  row["password_hash"].encode("utf-8")):
                return False, "Current password is incorrect."
        except ValueError:
            return False, "Current password is incorrect."

        new_hash = bcrypt.hashpw(new_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        if self._run("UPDATE users SET password_hash = %s WHERE id = %s", (new_hash, user_id)):
            # Parola degisince diger cihazlardaki oturumlar dusmeli
            self._run("DELETE FROM sessions WHERE user_id = %s", (user_id,))
            return True, "Password updated. Other devices have been signed out."
        return False, "Could not update the password."

    # ==================== SIFRE SIFIRLAMA ====================

    RESET_MINUTES = 60

    def create_password_reset(self, email):
        """
        E-postaya ait hesap varsa tek kullanimlik sifirlama anahtari uretir.

        Returns:
            (kullanici, ham anahtar) ya da (None, None). Anahtarin yalnizca
            ozeti saklanir; veritabanini goren biri linki uretemez.
        """
        email = (email or "").strip().lower()
        if not EMAIL_RE.match(email):
            return None, None
        row = self._run("SELECT * FROM users WHERE LOWER(email) = %s", (email,), fetch="one")
        if not row:
            return None, None
        raw = secrets.token_urlsafe(32)
        self._run("UPDATE users SET reset_token_hash = %s, reset_token_expires = "
                  "CURRENT_TIMESTAMP + %s * INTERVAL '1 minute' WHERE id = %s",
                  (_hash_token(raw), self.RESET_MINUTES, row["id"]))
        return _public_user(row), raw

    def reset_token_valid(self, raw):
        if not raw:
            return False
        return bool(self._run(
            "SELECT 1 FROM users WHERE reset_token_hash = %s AND reset_token_expires > CURRENT_TIMESTAMP",
            (_hash_token(raw),), fetch="value"))

    def reset_password(self, raw, new_password):
        if len(new_password or "") < MIN_PASSWORD_LENGTH:
            return False, f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
        row = self._run(
            "SELECT id FROM users WHERE reset_token_hash = %s AND reset_token_expires > CURRENT_TIMESTAMP",
            (_hash_token(raw or ""),), fetch="one")
        if not row:
            return False, "This reset link has expired or was already used. Ask for a new one."
        new_hash = bcrypt.hashpw(new_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        done = self._run("UPDATE users SET password_hash = %s, reset_token_hash = NULL, "
                         "reset_token_expires = NULL WHERE id = %s", (new_hash, row["id"]))
        if not done:
            return False, "Could not update the password. Try again."
        # Eski oturumlar duser: sifreyi baskasi biliyorsa artik giremez.
        self._run("DELETE FROM sessions WHERE user_id = %s", (row["id"],))
        return True, "Password updated. Sign in with your new password."

    def update_email(self, user_id, email):
        email = (email or "").strip().lower()
        if not EMAIL_RE.match(email):
            return False, "Enter a valid email address."
        taken = self._run(
            "SELECT 1 FROM users WHERE LOWER(email) = LOWER(%s) AND id <> %s",
            (email, user_id), fetch="value")
        if taken:
            return False, "That email is already registered."
        if self._run("UPDATE users SET email = %s WHERE id = %s", (email, user_id)):
            return True, "Email updated."
        return False, "Could not update the email."

    def delete_account(self, user_id):
        """
        Hesabi ve bagli tum kayitlari siler.

        Bagli tablolar tek tek siliniyor: hepsi tek islemde yapilinca
        henuz olusturulmamis bir tablo (ornegin mock_drafts) butun
        islemi dusuruyor ve hesap silinemiyordu.
        """
        if self.get_connection() is None:
            return False
        for table in ("sessions", "watchlists", "user_preferences",
                      "mock_drafts", "user_trivia_history", "user_trivia_streak",
                      "season_win_picks", "promo_redemptions", "daily_stats", "game_streaks", "league_predictions", "watch_messages",
                      "game_scores",
                      "user_leagues", "league_alert_log"):
            if self._run("SELECT to_regclass(%s)", ("public." + table,), fetch="value"):
                self._run("DELETE FROM %s WHERE user_id = %%s" % table, (user_id,))
        # Suren mock draftlar kullanici kimligine degil sahip anahtarina bagli
        self._run("DELETE FROM live_drafts WHERE owner = %s", (f"u{user_id}",))
        affected = self._run("DELETE FROM users WHERE id = %s", (user_id,), fetch="rowcount")
        return bool(affected)

    # ==================== PLAN ====================

    def set_plan(self, user_id, plan, days=None):
        """Kullanicinin planini ayarlar. days=None ise suresiz."""
        plan = (plan or PLAN_FREE).lower()
        if plan not in VALID_PLANS:
            return False
        expires = datetime.now() + timedelta(days=days) if days else None
        return bool(self._run(
            "UPDATE users SET plan = %s, plan_expires_at = %s WHERE id = %s",
            (plan, expires, user_id)))

    def get_plan(self, user_id):
        row = self._run("SELECT plan, plan_expires_at FROM users WHERE id = %s",
                        (user_id,), fetch="one")
        if not row:
            return PLAN_FREE, None
        return (row.get("plan") or PLAN_FREE).lower(), row.get("plan_expires_at")

    # ==================== OTURUMLAR ====================

    def create_session(self, user_id, browser_id=None, ip_address=None, user_agent=None):
        raw_token = secrets.token_urlsafe(32)
        session_id = str(uuid.uuid4())
        expires_at = datetime.now() + timedelta(days=SESSION_DAYS)
        ok = self._run(
            """INSERT INTO sessions
               (user_id, session_token, token_hash, session_id, browser_id,
                ip_address, user_agent, expires_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
            # session_token sutunu NOT NULL olabilir; ozetini yaziyoruz ki
            # duz anahtar hicbir yerde saklanmasin.
            (user_id, _hash_token(raw_token), _hash_token(raw_token), session_id,
             browser_id, ip_address, user_agent, expires_at),
        )
        if not ok:
            return None
        self._run("UPDATE users SET last_login = CURRENT_TIMESTAMP WHERE id = %s", (user_id,))
        return {"token": raw_token, "session_id": session_id}

    def _user_for_session(self, where_sql, params):
        row = self._run(
            "SELECT u.* FROM users u JOIN sessions s ON u.id = s.user_id "
            "WHERE %s AND s.expires_at > CURRENT_TIMESTAMP "
            "ORDER BY s.created_at DESC LIMIT 1" % where_sql,
            params, fetch="one")
        return _public_user(row)

    def validate_session_by_token(self, token):
        if not token:
            return None
        user = self._user_for_session("s.token_hash = %s", (_hash_token(token),))
        if user:
            return user
        # Gecis donemi: ozetleme oncesi acilmis oturumlar duz anahtarla
        # duruyor. Bulursak ozete yukseltip kullaniciyi disari atmiyoruz.
        legacy = self._user_for_session("s.session_token = %s", (token,))
        if legacy:
            self._run("UPDATE sessions SET token_hash = %s, session_token = %s "
                      "WHERE session_token = %s",
                      (_hash_token(token), _hash_token(token), token))
        return legacy

    def validate_session(self, session_token, browser_id=None):
        return self.validate_session_by_token(session_token)

    def validate_session_by_id(self, session_id, browser_id=None):
        if not session_id:
            return None
        return self._user_for_session("s.session_id = %s", (session_id,))

    def validate_session_by_fingerprint(self, fingerprint):
        if not fingerprint:
            return None
        return self._user_for_session("s.device_fingerprint = %s", (fingerprint,))

    def update_session_fingerprint(self, session_token, fingerprint_hash):
        if not session_token:
            return False
        return bool(self._run(
            "UPDATE sessions SET device_fingerprint = %s WHERE token_hash = %s",
            (fingerprint_hash, _hash_token(session_token))))

    def logout_session(self, session_token, browser_id=None):
        if not session_token:
            return False
        return bool(self._run(
            "DELETE FROM sessions WHERE token_hash = %s OR session_token = %s",
            (_hash_token(session_token), session_token)))

    def logout_session_by_id(self, session_id, browser_id=None):
        if not session_id:
            return False
        return bool(self._run("DELETE FROM sessions WHERE session_id = %s", (session_id,)))

    def list_sessions(self, user_id):
        """Hesap ayarlarinda gosterilen aktif cihazlar."""
        return self._run(
            "SELECT session_id, ip_address, user_agent, created_at, expires_at "
            "FROM sessions WHERE user_id = %s AND expires_at > CURRENT_TIMESTAMP "
            "ORDER BY created_at DESC",
            (user_id,), fetch="all") or []

    def logout_other_sessions(self, user_id, keep_token):
        return bool(self._run(
            "DELETE FROM sessions WHERE user_id = %s AND token_hash <> %s",
            (user_id, _hash_token(keep_token or ""))))

    def purge_expired_sessions(self):
        return bool(self._run("DELETE FROM sessions WHERE expires_at <= CURRENT_TIMESTAMP"))

    def get_user_by_id(self, user_id):
        return _public_user(self._run("SELECT * FROM users WHERE id = %s",
                                      (user_id,), fetch="one"))

    # ==================== TERCIHLER ====================

    def get_user_preferences(self, user_id):
        return self._run("SELECT * FROM user_preferences WHERE user_id = %s",
                         (user_id,), fetch="one")

    def update_preferences(self, user_id, favorite_teams=None, favorite_players=None, weights=None):
        sets, params = [], []
        for column, value in (("favorite_teams", favorite_teams),
                              ("favorite_players", favorite_players),
                              ("default_weights", weights)):
            if value is not None:
                sets.append("%s = %%s" % column)
                params.append(value)
        if not sets:
            return True
        sets.append("updated_at = CURRENT_TIMESTAMP")
        params.append(user_id)
        return bool(self._run(
            "UPDATE user_preferences SET %s WHERE user_id = %%s" % ", ".join(sets), params))

    def get_score_display_preference(self, user_id):
        value = self._run("SELECT score_display_mode FROM user_preferences WHERE user_id = %s",
                          (user_id,), fetch="value")
        return value or "full"

    def update_score_display_preference(self, user_id, mode):
        return bool(self._run(
            "INSERT INTO user_preferences (user_id, score_display_mode) VALUES (%s, %s) "
            "ON CONFLICT (user_id) DO UPDATE SET score_display_mode = EXCLUDED.score_display_mode, "
            "updated_at = CURRENT_TIMESTAMP",
            (user_id, mode)))

    # ==================== IZLEME LISTESI ====================

    def watchlist_count(self, user_id):
        return int(self._run("SELECT COUNT(*) FROM watchlists WHERE user_id = %s",
                             (user_id,), fetch="value") or 0)

    def add_to_watchlist(self, user_id, player_name, notes=""):
        return bool(self._run(
            "INSERT INTO watchlists (user_id, player_name, notes) VALUES (%s, %s, %s)",
            (user_id, player_name, notes)))

    def get_watchlist(self, user_id):
        return self._run(
            "SELECT * FROM watchlists WHERE user_id = %s ORDER BY created_at DESC",
            (user_id,), fetch="all") or []

    def remove_from_watchlist(self, watchlist_id, user_id=None):
        """
        Sahiplik sart: eskiden yalnizca satir kimligi isteniyordu ve
        baska bir kullanicinin satiri silinebiliyordu.
        """
        if user_id is None:
            return False
        affected = self._run("DELETE FROM watchlists WHERE id = %s AND user_id = %s",
                             (watchlist_id, user_id), fetch="rowcount")
        return bool(affected)

    def update_watchlist_notes(self, watchlist_id, notes, user_id=None):
        if user_id is None:
            return False
        affected = self._run(
            "UPDATE watchlists SET notes = %s WHERE id = %s AND user_id = %s",
            (notes, watchlist_id, user_id), fetch="rowcount")
        return bool(affected)

    def clear_watchlist(self, user_id):
        return bool(self._run("DELETE FROM watchlists WHERE user_id = %s", (user_id,)))

    # ==================== GUNLUK TRIVIA ====================

    def get_daily_trivia(self):
        """
        Bugunun sorusu.

        Once bugune yazilmis soru aranir. Yoksa (yeni soru girilmediyse)
        butun sorular arasindan gunun sirasina gore biri secilir: herkes
        ayni gun ayni soruyu gorur ve sorular hic tukenmez.
        """
        columns = ("id, question, option_a, option_b, option_c, option_d, "
                   "correct_option, explanation")
        today = self._run(f"SELECT {columns} FROM trivia_questions "
                          "WHERE game_date = CURRENT_DATE LIMIT 1", fetch="one")
        if today:
            return today
        return self._run(
            f"SELECT {columns} FROM trivia_questions ORDER BY id "
            "OFFSET (CURRENT_DATE - DATE '2026-01-01') % "
            "GREATEST((SELECT COUNT(*) FROM trivia_questions), 1) LIMIT 1",
            fetch="one")

    def get_user_streak(self, user_id):
        """Kac gundur ust uste oynandigi. Cagiranlar tam sayi bekliyor."""
        value = self._run("SELECT streak FROM user_trivia_streak WHERE user_id = %s",
                          (user_id,), fetch="value")
        return int(value or 0)

    def check_user_played_trivia_today(self, user_id):
        return bool(self._run(
            "SELECT 1 FROM user_trivia_history "
            "WHERE user_id = %s AND played_date = CURRENT_DATE",
            (user_id,), fetch="value"))

    def mark_user_trivia_played(self, user_id, correct=True):
        """
        Gunu isaretler ve seriyi gunceller.

        Dogru cevap seriyi bir artirir (dun de oynandiysa), yanlis cevap
        sifirlar. Eski surum ekranda "seriniz sifirlandi" yazip seriyi
        yine de artiriyordu.
        """
        played = self._run(
            "INSERT INTO user_trivia_history (user_id, played_date, correct) "
            "VALUES (%s, CURRENT_DATE, %s) ON CONFLICT (user_id, played_date) DO NOTHING",
            (user_id, bool(correct)), fetch="rowcount")
        if not played:
            return False
        if correct:
            self._run(
                "INSERT INTO user_trivia_streak (user_id, streak, last_played) "
                "VALUES (%s, 1, CURRENT_DATE) "
                "ON CONFLICT (user_id) DO UPDATE SET "
                "streak = CASE "
                "  WHEN user_trivia_streak.last_played = CURRENT_DATE THEN user_trivia_streak.streak "
                "  WHEN user_trivia_streak.last_played = CURRENT_DATE - 1 THEN user_trivia_streak.streak + 1 "
                "  ELSE 1 END, "
                "last_played = CURRENT_DATE",
                (user_id,))
        else:
            self._run(
                "INSERT INTO user_trivia_streak (user_id, streak, last_played) "
                "VALUES (%s, 0, CURRENT_DATE) "
                "ON CONFLICT (user_id) DO UPDATE SET streak = 0, last_played = CURRENT_DATE",
                (user_id,))
        return True

    # ==================== GUNLUK GIZEMLI OYUNCU ====================

    def get_daily_player(self, day):
        row = self._run("SELECT player_id, data FROM daily_player WHERE game_date = %s",
                        (day,), fetch="one")
        return row

    def set_daily_player(self, day, player_id, data):
        """Ilk yazan kazanir; ayni gun icin ikinci secim yok sayilir."""
        self._run("INSERT INTO daily_player (game_date, player_id, data) VALUES (%s, %s, %s) "
                  "ON CONFLICT (game_date) DO NOTHING",
                  (day, str(player_id), json.dumps(data)))
        return self.get_daily_player(day)

    def recent_daily_player_ids(self, day, days=120):
        rows = self._run("SELECT player_id FROM daily_player "
                         "WHERE game_date < %s AND game_date >= %s - %s::int",
                         (day, day, days), fetch="all")
        return {r["player_id"] for r in rows or []}

    # ==================== KAYITLI LIGLER ====================

    def list_leagues(self, user_id):
        return self._run("SELECT id, platform, league_ref, team_id, name, email_alerts, added_at "
                         "FROM user_leagues WHERE user_id = %s ORDER BY added_at", (user_id,), fetch="all") or []

    def get_league(self, user_id, league_id):
        return self._run("SELECT id, platform, league_ref, team_id, name, email_alerts FROM user_leagues "
                         "WHERE id = %s AND user_id = %s", (league_id, user_id), fetch="one")

    def save_league(self, user_id, platform, league_ref, team_id, name):
        row = self._run(
            "INSERT INTO user_leagues (user_id, platform, league_ref, team_id, name) VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT (user_id, platform, league_ref) DO UPDATE SET team_id = EXCLUDED.team_id, "
            "name = EXCLUDED.name RETURNING id", (user_id, platform, str(league_ref), team_id, (name or "")[:120]),
            fetch="one")
        return row["id"] if row else None

    def update_league(self, user_id, league_id, team_id=None, email_alerts=None):
        if team_id is not None:
            self._run("UPDATE user_leagues SET team_id = %s WHERE id = %s AND user_id = %s",
                      (team_id, league_id, user_id))
        if email_alerts is not None:
            self._run("UPDATE user_leagues SET email_alerts = %s WHERE id = %s AND user_id = %s",
                      (bool(email_alerts), league_id, user_id))

    def delete_league(self, user_id, league_id):
        return bool(self._run("DELETE FROM user_leagues WHERE id = %s AND user_id = %s",
                              (league_id, user_id), fetch="rowcount"))

    def alert_digest_targets(self):
        """E-posta uyarisi acik ligi olan kullanicilar."""
        return self._run(
            "SELECT u.id AS user_id, u.email, u.username, l.id, l.platform, l.league_ref, l.team_id, l.name "
            "FROM user_leagues l JOIN users u ON u.id = l.user_id "
            "WHERE l.email_alerts AND l.team_id IS NOT NULL AND l.platform = 'espn' ORDER BY u.id",
            fetch="all") or []

    def unsent_alert_keys(self, user_id, keys):
        if not keys:
            return set()
        rows = self._run("SELECT alert_key FROM league_alert_log WHERE user_id = %s AND alert_key = ANY(%s)",
                         (user_id, list(keys)), fetch="all") or []
        return set(keys) - {r["alert_key"] for r in rows}

    def log_alerts(self, user_id, keys):
        for k in keys:
            self._run("INSERT INTO league_alert_log (user_id, alert_key) VALUES (%s, %s) "
                      "ON CONFLICT DO NOTHING", (user_id, k[:200]))

    # ==================== ZIYARETCILER ====================

    def add_chat_message(self, item):
        self._run("INSERT INTO chat_messages (id, item) VALUES (%s, %s) ON CONFLICT (id) DO NOTHING", (item["id"], json.dumps(item)))

    def recent_chat(self, limit=80):
        rows = self._run("SELECT item FROM chat_messages ORDER BY ts DESC LIMIT %s", (limit,), fetch="all") or []
        items = [r["item"] if isinstance(r["item"], dict) else json.loads(r["item"]) for r in rows]
        return items[::-1]

    def delete_chat_messages(self, ids):
        if ids:
            self._run("DELETE FROM chat_messages WHERE id = ANY(%s)", (list(ids),))

    def add_theme_pick(self, theme, prev=None):
        self._run("INSERT INTO theme_picks (theme, prev) VALUES (%s, %s)", (theme[:20], (prev or "")[:20] or None))

    def add_partner_click(self, visitor, country, country_name, device, partner, place):
        self._run("INSERT INTO partner_clicks (visitor, country, country_name, device, partner, place) VALUES (%s, %s, %s, %s, %s, %s)",
                  (visitor, country, country_name, device, partner, place))

    def partner_report(self, days, since, patterns):
        """Son N takvim gunu: yer basina tiklama, gun gun tiklama, ulke ve o sayfalari goren gercek ziyaretci sayisi."""
        where, p = "ts >= CURRENT_DATE - %s * INTERVAL '1 day'", (days - 1,)
        places = self._run(f"SELECT place, COUNT(*) AS clicks, COUNT(DISTINCT visitor) AS people FROM partner_clicks WHERE {where} GROUP BY 1",
                           p, fetch="all") or []
        totals = self._run(f"SELECT partner, COUNT(DISTINCT (visitor, DATE(ts))) AS people FROM partner_clicks WHERE {where} GROUP BY 1",
                           p, fetch="all") or []
        daily = self._run(f"SELECT DATE(ts) AS day, partner, COUNT(*) AS clicks, COUNT(DISTINCT visitor) AS people "
                          f"FROM partner_clicks WHERE {where} GROUP BY 1, 2 ORDER BY 1 DESC, 4 DESC", p, fetch="all") or []
        countries = self._run(f"SELECT COALESCE(NULLIF(country_name, ''), 'Unknown') AS name, COUNT(DISTINCT visitor) AS people "
                              f"FROM partner_clicks WHERE {where} GROUP BY 1 ORDER BY 2 DESC LIMIT 8", p, fetch="all") or []
        us = " AND pv.country IN ('US', 'CA')"        # Career'da kart yalnizca bu ulkelere cikar (partners.CAREER_COUNTRIES)
        cols = ", ".join(f"COUNT(DISTINCT pv.visitor) FILTER (WHERE pv.path ~ %s{us if k == 'career' else ''}) AS s{i}" for i, k in enumerate(patterns))
        seen = self._run(f"{self._visitor_days(where)} SELECT {cols} FROM page_views pv JOIN v ON v.visitor = pv.visitor AND v.day = DATE(pv.ts) "
                         f"WHERE v.is_real AND pv.{where} AND pv.ts >= %s", p + tuple(patterns.values()) + p + (since,), fetch="one") or {}
        return {"places": places, "totals": {t["partner"]: int(t["people"]) for t in totals}, "daily": daily, "countries": countries,
                "seen": {k: seen.get(f"s{i}") for i, k in enumerate(patterns)}}

    def record_page_views(self, rows):
        pool = self._ensure_pool()
        if pool is None or not rows:
            return False
        conn = pool.getconn()
        try:
            from psycopg2.extras import execute_values
            with conn.cursor() as cur:
                execute_values(cur, "INSERT INTO page_views (visitor, country, country_name, path, source, device, theme) "
                                    "VALUES %s", rows)
                # 90 gunden eski kayitlar saatte bir temizlenir
                if time.time() - getattr(self, "_views_purged", 0) > 3600:
                    cur.execute("DELETE FROM page_views WHERE ts < NOW() - INTERVAL '90 days'")
                    self._views_purged = time.time()
            conn.commit()
            return True
        except Exception as exc:
            conn.rollback()
            print(f"page_views insert failed: {exc}")
            return False
        finally:
            pool.putconn(conn)

    @staticmethod
    def _visitor_days(where):
        """
        Gunluk ziyaretci kayitlari ve is_real isareti. Ham sayilar botlarla dolu (sezonda
        yaklasik %6'si gercek), "2+ sayfa" ya da "3+ sayfa" da yetmiyor: veri merkezlerinden
        masaustu tarayicilar saatlerce sayfa geziyor. Elenenler: veri merkezi agirlikli
        ulkeler, Avrupa'dan masaustu tarama, 40+ sayfa, 6+ saate yayilan masaustu ve
        kaynaksiz tek sayfa. Tahmindir: o ulkelerdeki gercek masaustu kullanicilari da duser.

        Ic baglanti etiketleri (rel-*, career-next/daily/end) kaynak sayilmaz: bot etiketli adresi
        dogrudan acinca tek sayfayla gercek gorunuyordu. Dagitik tarayici (28.12.2026: 40 dakikada
        115 "ziyaretci", hepsi baska sayfadan, 55 ulke) tek tek bakinca insana benziyor; toplu
        elenir: ayni 10 dakikada kaynaksiz 12+ kisi, 8+ ulke, girislerin %90'i farkli ic sayfa.
        Gercek kalabalik ayni linkten gelir, bu kurala takilmaz.

        2.1.2027 dalgasi (ABD, masaustu, kaynaksiz; iki saatte ~650 "ziyaretci", kisi basi 2-15 sayfa)
        iki izle elenir, ikisi de yalnizca kaynaksiz masaustunde:
          * hiz (rapid): 3+ sayfa ve sayfalar arasi ortanca 5 sn ya da az. Kaynakli masaustu ve mobil
            ziyaretcilerde %1-2 gorulur.
          * kalabalik (crowd): ayni 10 dakikada ayni ulkeden 8+ kisi, 5+ farkli ic sayfadan girmis.
            Normal gunde en cok 3 kisi; trafik cok buyurse (gunde binler) bu esik yeniden olculmeli.
        """
        return f"""WITH seq AS (SELECT *, EXTRACT(EPOCH FROM ts - LAG(ts) OVER (PARTITION BY DATE(ts), visitor ORDER BY ts)) AS gap
                     FROM page_views WHERE {where}),
             raw AS (SELECT DATE(ts) AS day, visitor, COUNT(*) AS n, bool_or(device = 'mobile') AS mob,
                            MIN(country_name) AS cn, MAX(country) AS iso,
                            (array_agg(CASE WHEN source ~ '{INTERNAL_REF}' THEN '' ELSE source END ORDER BY ts))[1] AS fsrc,
                            FLOOR(EXTRACT(EPOCH FROM MIN(ts)) / 600) AS slot, (array_agg(path ORDER BY ts))[1] AS entry,
                            EXTRACT(EPOCH FROM MAX(ts) - MIN(ts)) AS secs,
                            PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY gap) AS pace
                            , (array_agg(theme ORDER BY ts DESC))[1] AS theme
                     FROM seq GROUP BY 1, 2),
             ok AS (SELECT *, COALESCE(
                       COALESCE(cn, '') NOT IN ('Singapore', 'Hong Kong', 'China', 'Vietnam', 'Panama')
                       AND NOT (NOT mob AND cn IN ('France', 'Germany', 'Poland', 'Andorra', 'The Netherlands'))
                       AND n <= 40 AND NOT (NOT mob AND secs > 21600)
                       AND (n >= 2 OR COALESCE(fsrc, '') <> ''), FALSE) AS passed,
                       COALESCE(fsrc, '') = '' AND entry ~ '^/(players|nba)/' AS deep,
                       COALESCE(fsrc, '') = '' AND NOT mob AND n >= 3 AND COALESCE(pace, 999) <= 5 AS rapid,
                       COALESCE(fsrc, '') = '' AND NOT mob AND entry <> '/' AS inner_desk
                   FROM raw),
             swarm AS (SELECT slot FROM ok WHERE passed AND deep GROUP BY slot
                       HAVING COUNT(*) >= 12 AND COUNT(DISTINCT cn) >= 8 AND COUNT(DISTINCT entry) >= 0.9 * COUNT(*)),
             crowd AS (SELECT slot, cn FROM ok WHERE passed AND inner_desk GROUP BY slot, cn
                       HAVING COUNT(*) >= 8 AND COUNT(DISTINCT entry) >= 5),
             v AS (SELECT day, visitor, n, mob, cn, iso, fsrc, secs, theme,
                          passed AND NOT rapid AND NOT (deep AND slot IN (SELECT slot FROM swarm))
                          AND NOT (inner_desk AND EXISTS (SELECT 1 FROM crowd c WHERE c.slot = ok.slot AND c.cn = ok.cn)) AS is_real
                   FROM ok)"""

    def visitor_report(self, days):
        """Yonetici paneli: son N takvim gunu (bugun dahil); listeler yalnizca gercek ziyaretciler."""
        where = "ts >= CURRENT_DATE - %s * INTERVAL '1 day'"
        p = (days - 1,)
        days_cte = self._visitor_days(where)
        totals = self._run(f"SELECT COUNT(*) AS views, COUNT(DISTINCT visitor) AS visitors "
                           f"FROM page_views WHERE {where}", p, fetch="one") or {}
        countries = self._run(
            f"""{days_cte} SELECT COALESCE(NULLIF(cn, ''), 'Unknown') AS name, MAX(iso) AS iso, COUNT(*) AS visitors,
                       SUM(n) AS views FROM v WHERE is_real GROUP BY 1 ORDER BY visitors DESC, views DESC LIMIT 40""",
            p, fetch="all") or []
        pages = self._run(
            f"""{days_cte} SELECT pv.path, COUNT(DISTINCT pv.visitor) AS visitors, COUNT(*) AS views
                FROM page_views pv JOIN v ON v.visitor = pv.visitor AND v.day = DATE(pv.ts)
                WHERE v.is_real AND pv.{where} GROUP BY 1 ORDER BY visitors DESC LIMIT 25""", (days - 1, days - 1), fetch="all") or []
        sources = self._run(
            f"""{days_cte} SELECT COALESCE(NULLIF(fsrc, ''), 'direct') AS source, COUNT(*) AS visitors
                FROM v WHERE is_real GROUP BY 1 ORDER BY visitors DESC LIMIT 25""", p, fetch="all") or []
        devices = self._run(
            f"""{days_cte} SELECT CASE WHEN mob THEN 'mobile' ELSE 'desktop' END AS device, COUNT(*) AS visitors
                FROM v WHERE is_real GROUP BY 1 ORDER BY visitors DESC""", p, fetch="all") or []
        daily = self._run(
            f"""{days_cte}, s AS (SELECT DATE(created_at) AS day, COUNT(*) AS signups FROM users
                                  WHERE created_at >= CURRENT_DATE - %s * INTERVAL '1 day' GROUP BY 1)
                SELECT v.day, COUNT(*) AS visitors, SUM(v.n) AS views, COUNT(*) FILTER (WHERE v.is_real) AS humans,
                       COUNT(*) FILTER (WHERE v.is_real AND v.fsrc LIKE 'ref:google%%') AS google,
                       COALESCE(MAX(s.signups), 0) AS signups
                FROM v LEFT JOIN s ON s.day = v.day GROUP BY v.day ORDER BY v.day DESC""", (days - 1, days - 1), fetch="all") or []
        themes = self._run(
            f"""{days_cte} SELECT theme, COUNT(DISTINCT visitor) AS visitors, SUM(n) AS views
                FROM v WHERE is_real AND theme IS NOT NULL GROUP BY 1 ORDER BY visitors DESC""", p, fetch="all") or []
        picks = {r["theme"]: int(r["n"]) for r in self._run(
            "SELECT theme, COUNT(*) AS n FROM theme_picks WHERE ts >= CURRENT_DATE - %s * INTERVAL '1 day' GROUP BY 1",
            p, fetch="all") or []}
        tv = sum(int(t["visitors"] or 0) for t in themes) or 1
        for t in themes:
            t["share"] = round(100 * int(t["visitors"] or 0) / tv)
            t["picks"] = picks.pop(t["theme"], 0)
        themes += [{"theme": k, "visitors": 0, "views": 0, "share": 0, "picks": n} for k, n in picks.items()]
        humans = sum(int(d["humans"] or 0) for d in daily)
        google = sum(int(d["google"] or 0) for d in daily)
        totals["humans"] = humans
        totals["per_day"] = round(humans / len(daily)) if daily else 0
        totals["google_share"] = round(100 * google / humans) if humans else 0
        totals["signups"] = int(self._run("SELECT COUNT(*) FROM users WHERE created_at >= CURRENT_DATE - %s * INTERVAL '1 day'",
                                          p, fetch="value") or 0)
        totals["conversion"] = round(100 * totals["signups"] / humans, 1) if humans else 0
        recent = self._run(
            "SELECT ts, country_name, path, source, device FROM page_views ORDER BY ts DESC LIMIT 60",
            fetch="all") or []
        return {"themes": themes, "totals": totals, "countries": countries, "pages": pages, "sources": sources, "devices": devices,
                "daily": daily, "recent": recent, "goals": self._growth_goals(), "members": self._member_activity()}

    def _growth_goals(self):
        """Subat sonu kontrol noktasi icin bugunku deger: son 7 tam gun ve son 30 gun."""
        week = self._visitor_days("ts >= CURRENT_DATE - %s * INTERVAL '1 day' AND ts < CURRENT_DATE")
        row = self._run(f"""{week} SELECT COUNT(*) FILTER (WHERE is_real) AS r,
                                COUNT(*) FILTER (WHERE is_real AND fsrc LIKE 'ref:google%%') AS g FROM v""",
                        (7,), fetch="one") or {}
        real, google = int(row.get("r") or 0), int(row.get("g") or 0)
        signups = int(self._run("SELECT COUNT(*) FROM users WHERE created_at >= NOW() - INTERVAL '30 days'",
                                fetch="value") or 0)
        return {"per_day": round(real / 7), "google_per_day": round(google / 7),
                "google_share": round(100 * google / real) if real else 0, "signups_30": signups}

    def _member_activity(self):
        row = self._run(
            """SELECT COUNT(*) AS total,
                      COUNT(*) FILTER (WHERE last_seen >= NOW() - INTERVAL '1 day') AS seen_1,
                      COUNT(*) FILTER (WHERE last_seen >= NOW() - INTERVAL '7 days') AS seen_7,
                      COUNT(*) FILTER (WHERE last_seen >= NOW() - INTERVAL '30 days') AS seen_30,
                      COUNT(*) FILTER (WHERE created_at < NOW() - INTERVAL '7 days') AS older,
                      COUNT(*) FILTER (WHERE created_at < NOW() - INTERVAL '7 days'
                                       AND last_seen >= NOW() - INTERVAL '7 days') AS returning
               FROM users""", fetch="one") or {}
        out = {k: int(row.get(k) or 0) for k in ("total", "seen_1", "seen_7", "seen_30", "older", "returning")}
        out["returning_pct"] = round(100 * out["returning"] / out["older"]) if out["older"] else 0
        careers = self._run("SELECT COUNT(*) AS n, COUNT(*) FILTER (WHERE user_id IS NOT NULL) AS member FROM career_scores",
                            fetch="one") or {}
        out["careers"], out["careers_member"] = int(careers.get("n") or 0), int(careers.get("member") or 0)
        return out

    def touch_last_seen(self, user_id):
        return bool(self._run("UPDATE users SET last_seen = NOW() WHERE id = %s", (int(user_id),)))

    # ==================== DAVET E-POSTALARI ====================

    def outreach_status(self, emails):
        """{email: satir} - verilen adreslerin gecmisi."""
        if not emails:
            return {}
        rows = self._run("SELECT email, name, status, send_count, sent_at FROM outreach_contacts "
                         "WHERE email = ANY(%s)", (list(emails),), fetch="all") or []
        return {r["email"]: r for r in rows}

    def outreach_record(self, email, name, ok, error=None):
        if ok:
            self._run(
                "INSERT INTO outreach_contacts (email, name, status, send_count, sent_at) "
                "VALUES (%s, %s, 'sent', 1, NOW()) ON CONFLICT (email) DO UPDATE SET "
                "name = COALESCE(EXCLUDED.name, outreach_contacts.name), status = 'sent', "
                "send_count = outreach_contacts.send_count + 1, sent_at = NOW(), last_error = NULL",
                (email, name or None))
        else:
            self._run(
                "INSERT INTO outreach_contacts (email, name, status, last_error) "
                "VALUES (%s, %s, 'failed', %s) ON CONFLICT (email) DO UPDATE SET "
                "status = CASE WHEN outreach_contacts.status = 'unsubscribed' THEN 'unsubscribed' "
                "ELSE 'failed' END, last_error = EXCLUDED.last_error",
                (email, name or None, (error or "")[:300]))

    def outreach_unsubscribe(self, email):
        return bool(self._run(
            "INSERT INTO outreach_contacts (email, status, unsubscribed_at) "
            "VALUES (%s, 'unsubscribed', NOW()) ON CONFLICT (email) DO UPDATE SET "
            "status = 'unsubscribed', unsubscribed_at = NOW()", (email,)))

    def outreach_sent_today(self):
        return int(self._run("SELECT COUNT(*) FROM outreach_contacts "
                             "WHERE sent_at >= date_trunc('day', NOW())", fetch="value") or 0)

    def outreach_recent(self, limit=100):
        return self._run("SELECT email, name, status, send_count, sent_at, last_error "
                         "FROM outreach_contacts ORDER BY COALESCE(sent_at, added_at) DESC "
                         "LIMIT %s", (limit,), fetch="all") or []

    def outreach_signups(self):
        """E-posta linkinden gelen kayit sayisi."""
        return int(self._run("SELECT COUNT(*) FROM users WHERE signup_source LIKE 'email%%'",
                             fetch="value") or 0)

    # ==================== AYARLAR / DIL ====================

    def setting(self, key):
        return self._run("SELECT value FROM app_settings WHERE key = %s", (key,), fetch="value")

    def set_setting(self, key, value):
        return bool(self._run(
            "INSERT INTO app_settings (key, value, updated_at) VALUES (%s, %s, NOW()) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()", (key, value)))

    def claim_setting(self, key, value):
        """Anahtar yoksa yazar ve True doner; varsa dokunmaz (tek seferlik isler icin atomik kilit)."""
        return self._run("INSERT INTO app_settings (key, value, updated_at) VALUES (%s, %s, NOW()) "
                         "ON CONFLICT (key) DO NOTHING", (key, value), fetch="rowcount") == 1

    def settings_like(self, prefix, limit=20):
        return self._run("SELECT key, value, updated_at FROM app_settings WHERE key LIKE %s "
                         "ORDER BY key DESC LIMIT %s", (prefix.replace("%", "") + "%", int(limit)), fetch="all") or []

    def set_user_lang(self, user_id, lang):
        return bool(self._run("UPDATE users SET lang = %s WHERE id = %s AND lang IS DISTINCT FROM %s",
                              (lang, int(user_id), lang)))

    # ==================== MEMNUNIYET ANKETI ====================

    _SURVEY_ELIGIBLE = ("FROM users u WHERE u.email IS NOT NULL AND u.email <> '' "
                        "AND NOT EXISTS (SELECT 1 FROM outreach_contacts o "
                        "WHERE o.email = LOWER(u.email) AND o.status = 'unsubscribed') ")

    # Yeni uyeye anket kayittan hemen sonra gitmez (siteyi tanimadan cevap vermiyordu):
    # en az 14 gunluk olsun ve kayittan 3+ gun sonra siteye geri gelmis olsun.
    _SURVEY_READY = ("AND u.created_at < NOW() - INTERVAL '14 days' "
                     "AND u.last_seen > u.created_at + INTERVAL '3 days' ")

    def survey_targets(self, limit):
        """Anket e-postasi henuz gitmemis, hazir uyeler; en son gorulen once."""
        return self._run(
            "SELECT u.id, u.username, u.email, u.lang " + self._SURVEY_ELIGIBLE + self._SURVEY_READY
            + "AND NOT EXISTS (SELECT 1 FROM survey_sends s WHERE s.user_id = u.id AND s.status = 'sent') "
              "ORDER BY u.last_seen DESC NULLS LAST, u.id LIMIT %s", (int(limit),), fetch="all") or []

    def survey_remind_targets(self, limit):
        """Tek hatirlatma: 10+ gun once anketi alip cevaplamamis, sonra siteye donmus
        ve son 30 gunde gorulmus uyeler."""
        return self._run(
            "SELECT u.id, u.username, u.email, s.lang " + self._SURVEY_ELIGIBLE.replace("FROM users u ", "FROM users u "
            "JOIN survey_sends s ON s.user_id = u.id AND s.status = 'sent' AND s.reminded_at IS NULL "
            "AND s.sent_at < NOW() - INTERVAL '10 days' ")
            + "AND u.last_seen > s.sent_at + INTERVAL '1 day' AND u.last_seen > NOW() - INTERVAL '30 days' "
              "AND NOT EXISTS (SELECT 1 FROM survey_responses r WHERE r.user_id = u.id) "
              "ORDER BY u.last_seen DESC LIMIT %s", (int(limit),), fetch="all") or []

    def survey_mark_reminded(self, user_id):
        return bool(self._run("UPDATE survey_sends SET reminded_at = NOW() WHERE user_id = %s", (int(user_id),)))

    def survey_record_send(self, user_id, email, lang, ok, error=None):
        return bool(self._run(
            "INSERT INTO survey_sends (user_id, email, lang, status, error, sent_at) "
            "VALUES (%s, %s, %s, %s, %s, NOW()) ON CONFLICT (user_id) DO UPDATE SET "
            "email = EXCLUDED.email, lang = EXCLUDED.lang, status = EXCLUDED.status, "
            "error = EXCLUDED.error, sent_at = NOW()",
            (int(user_id), email, lang, "sent" if ok else "failed", (error or None) and str(error)[:300])))

    def survey_sent_today(self):
        return int(self._run("SELECT (SELECT COUNT(*) FROM survey_sends WHERE status = 'sent' "
                             "AND sent_at >= date_trunc('day', NOW())) + (SELECT COUNT(*) FROM survey_sends "
                             "WHERE reminded_at >= date_trunc('day', NOW()))", fetch="value") or 0)

    def survey_overview(self):
        """Gonderim durumu: uygun uye sayisi, dillere gore, gonderilen, kalan."""
        rows = self._run(
            "SELECT COALESCE(u.lang, 'en') AS lang, COUNT(*) AS n, "
            "COUNT(*) FILTER (WHERE EXISTS (SELECT 1 FROM survey_sends s WHERE s.user_id = u.id "
            "AND s.status = 'sent')) AS sent " + self._SURVEY_ELIGIBLE + "GROUP BY 1 ORDER BY 2 DESC",
            fetch="all") or []
        failed = int(self._run("SELECT COUNT(*) FROM survey_sends WHERE status = 'failed'", fetch="value") or 0)
        reminded = int(self._run("SELECT COUNT(*) FROM survey_sends WHERE reminded_at IS NOT NULL", fetch="value") or 0)
        waiting = int(self._run(
            "SELECT COUNT(*) " + self._SURVEY_ELIGIBLE
            + "AND NOT EXISTS (SELECT 1 FROM survey_sends s WHERE s.user_id = u.id AND s.status = 'sent') "
              "AND NOT (u.created_at < NOW() - INTERVAL '14 days' AND u.last_seen > u.created_at + INTERVAL '3 days')",
            fetch="value") or 0)
        return {"langs": rows, "total": sum(r["n"] for r in rows), "sent": sum(r["sent"] for r in rows),
                "failed": failed, "reminded": reminded, "waiting": waiting, "known_lang": int(self._run(
                    "SELECT COUNT(*) FROM users WHERE lang IS NOT NULL", fetch="value") or 0)}

    def survey_get(self, user_id):
        return self._run("SELECT * FROM survey_responses WHERE user_id = %s", (int(user_id),), fetch="one")

    def survey_save(self, user_id, lang, d):
        return bool(self._run(
            "INSERT INTO survey_responses (user_id, lang, freq, sat, nps, features, want, likes, suggest) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (user_id) DO UPDATE SET "
            "lang = EXCLUDED.lang, freq = EXCLUDED.freq, sat = EXCLUDED.sat, nps = EXCLUDED.nps, "
            "features = EXCLUDED.features, want = EXCLUDED.want, "
            "likes = EXCLUDED.likes, suggest = EXCLUDED.suggest, updated_at = NOW()",
            (int(user_id), lang, d["freq"], d["sat"], d["nps"], ",".join(d["features"]), ",".join(d["want"]),
             d["likes"] or None, d["suggest"] or None)))

    def survey_rows(self):
        return self._run(
            "SELECT r.*, u.username FROM survey_responses r LEFT JOIN users u ON u.id = r.user_id "
            "ORDER BY r.updated_at DESC", fetch="all") or []

    # ==================== MAC SIMULASYONLARI ====================

    def save_sim(self, game_id, day, payload):
        return bool(self._run("INSERT INTO game_sims (game_id, day, payload) VALUES (%s, %s, %s) "
                              "ON CONFLICT (game_id) DO UPDATE SET payload = EXCLUDED.payload, day = EXCLUDED.day, "
                              "created_at = NOW()", (str(game_id), day, payload)))

    def get_sim(self, game_id):
        import json
        raw = self._run("SELECT payload FROM game_sims WHERE game_id = %s", (str(game_id),), fetch="value")
        return json.loads(raw) if raw else None

    def sims_for_day(self, day):
        rows = self._run("SELECT game_id FROM game_sims WHERE day = %s", (day,), fetch="all") or []
        return {r["game_id"] for r in rows}

    # ---------------- Kazi kazan ----------------
    def scratch_get(self, user_id, day):
        return self._run("SELECT games, found, scratched FROM scratch_cards WHERE user_id = %s AND day = %s",
                         (int(user_id), day), fetch="one")

    def scratch_create(self, user_id, day, games_json):
        self._run("INSERT INTO scratch_cards (user_id, day, games) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                  (int(user_id), day, games_json))

    def scratch_mark(self, user_id, day):
        self._run("UPDATE scratch_cards SET scratched = TRUE WHERE user_id = %s AND day = %s", (int(user_id), day))

    def scratch_found(self, user_id, day, found_json):
        self._run("UPDATE scratch_cards SET found = %s WHERE user_id = %s AND day = %s", (found_json, int(user_id), day))

    # ---------------- NBA Career liderlik ----------------
    def add_career_score(self, row):
        cols = ["career_id", "user_id", "owner", "name", "pos", "arch", "seasons", "ppg", "pts", "rings", "mvps",
                "allstars", "earnings", "hof", "score", "ip", "daily", "ver"]
        row = {**row, "ver": row.get("ver") or 1}
        return self._run(f"INSERT INTO career_scores ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) "
                         "ON CONFLICT (career_id) DO NOTHING RETURNING id", tuple(row.get(c) for c in cols), fetch="one")

    def career_id_owner(self, career_id):
        return self._run("SELECT user_id, ip FROM career_scores WHERE career_id = %s", (career_id,), fetch="one")

    def career_alltime(self):
        """Tum zamanlar: oynanan kariyer, farkli oyuncu, Daily Career toplami."""
        return self._run("SELECT COUNT(*) AS n, COUNT(DISTINCT COALESCE('u' || user_id::text, ip)) AS players, "
                         "COUNT(daily) AS daily_n FROM career_scores", fetch="one") or {}

    def career_top_daily_alltime(self, limit=5, ver=2):
        return self._run("SELECT name, owner, pos, arch, seasons, ppg, pts, rings, mvps, allstars, earnings, hof, score, daily, "
                         "created_at FROM career_scores WHERE daily IS NOT NULL AND ver = %s ORDER BY score DESC, created_at ASC LIMIT %s",
                         (int(ver), int(limit)), fetch="all") or []

    def career_top(self, limit=5, ver=2):
        return self._run("SELECT name, owner, pos, arch, seasons, ppg, pts, rings, mvps, allstars, earnings, hof, score, "
                         "created_at FROM career_scores WHERE ver = %s ORDER BY score DESC, created_at ASC LIMIT %s",
                         (int(ver), int(limit)), fetch="all") or []

    def career_rank(self, score, ver=2):
        r = self._run("SELECT (SELECT COUNT(*) FROM career_scores WHERE ver = %s AND score > %s) + 1 AS rank, "
                      "(SELECT COUNT(*) FROM career_scores WHERE ver = %s) AS total", (int(ver), float(score), int(ver)), fetch="one")
        return (int(r["rank"]), int(r["total"])) if r else (None, None)

    def career_top_daily(self, n, limit=10):
        return self._run("SELECT name, owner, pos, arch, seasons, ppg, pts, rings, mvps, allstars, earnings, hof, score, "
                         "created_at FROM career_scores WHERE daily = %s ORDER BY score DESC, created_at ASC LIMIT %s",
                         (int(n), int(limit)), fetch="all") or []

    def career_rank_daily(self, n, score):
        r = self._run("SELECT (SELECT COUNT(*) FROM career_scores WHERE daily = %s AND score > %s) + 1 AS rank, "
                      "(SELECT COUNT(*) FROM career_scores WHERE daily = %s) AS total", (int(n), float(score), int(n)), fetch="one")
        return (int(r["rank"]), int(r["total"])) if r else (None, None)

    def careers_of(self, user_id, limit=200):
        """Uyenin biten kariyerleri, en yenisi once."""
        return [dict(r) for r in self._run(
            "SELECT name, pos, arch, seasons, ppg, pts, rings, mvps, allstars, earnings, hof, score, daily, ver, created_at "
            "FROM career_scores WHERE user_id = %s ORDER BY created_at DESC LIMIT %s", (int(user_id), int(limit)), fetch="all") or []]

    def career_totals(self, user_id):
        # En iyi puan yalnizca surum 2'den: eski surumun puani baska olcekte
        return self._run("SELECT COUNT(*) AS n, COALESCE(SUM(rings), 0) AS rings, COALESCE(SUM(mvps), 0) AS mvps, "
                         "COALESCE(SUM(allstars), 0) AS allstars, COALESCE(SUM(pts), 0) AS pts, COALESCE(SUM(seasons), 0) AS seasons, "
                         "COALESCE(SUM(earnings), 0) AS earnings, COUNT(*) FILTER (WHERE hof >= 50) AS hofs, "
                         "MAX(score) FILTER (WHERE ver = 2) AS best, MAX(rings) AS max_rings, MAX(ppg) AS max_ppg "
                         "FROM career_scores WHERE user_id = %s", (int(user_id),), fetch="one")

    def career_claim(self, ids, user_id, username):
        """Misafirken biten kariyerler hesaba gecer. Kimlikler yalnizca o tarayicida bulunur."""
        if not ids:
            return 0
        rows = self._run("UPDATE career_scores SET user_id = %s, owner = %s WHERE career_id = ANY(%s) AND user_id IS NULL "
                         "RETURNING id", (int(user_id), username, list(ids)), fetch="all") or []
        return len(rows)

    # ---------------- 3x3 Grid nadirlik ----------------
    def grid_pick(self, puzzle, cell, pid, count=True):
        """Gunluk grid'de bu karede bu oyuncu: (secen sayisi, karedeki toplam dogru cevap)."""
        if count:
            self._run("INSERT INTO grid_picks (puzzle, cell, pid, n) VALUES (%s, %s, %s, 1) "
                      "ON CONFLICT (puzzle, cell, pid) DO UPDATE SET n = grid_picks.n + 1", (int(puzzle), int(cell), str(pid)))
        r = self._run("SELECT COALESCE(SUM(n) FILTER (WHERE pid = %s), 0) AS n, COALESCE(SUM(n), 0) AS total "
                      "FROM grid_picks WHERE puzzle = %s AND cell = %s", (str(pid), int(puzzle), int(cell)), fetch="one") or {}
        return int(r.get("n") or 0), int(r.get("total") or 0)

    def career_recent_from_ip(self, ip, seconds=20):
        return self._run("SELECT COUNT(*) FROM career_scores WHERE ip = %s AND created_at > NOW() - (%s * INTERVAL '1 second')",
                         (ip, int(seconds)), fetch="value") or 0

    # ==================== OYUN SKOR TABLOLARI ====================
    # player: gunluk oyunda tek kayit icin kisi anahtari (uye kimligi ya da IP ozeti);
    # ayni gun ikinci deneme tabloya girmez. Genel kayitlarda (Virtual GM) bos.

    def add_game_score(self, game, day, user_id, owner, score, detail=None, player=None):
        import json
        row = self._run("INSERT INTO game_scores (game, day, user_id, owner, score, detail, player) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING id",
                        (game, day, user_id, owner, float(score), json.dumps(detail or {}), player), fetch="one")
        return bool(row)

    def game_top(self, game, day=None, limit=5, since_days=None):
        where, args = ["game = %s"], [game]
        if day is not None:
            where.append("day = %s"); args.append(day)
        if since_days:
            where.append("created_at > NOW() - (%s * INTERVAL '1 day')"); args.append(int(since_days))
        return self._run(f"SELECT owner, score, detail, created_at, day FROM game_scores WHERE {' AND '.join(where)} "
                         "ORDER BY score DESC, created_at ASC LIMIT %s", (*args, int(limit)), fetch="all") or []

    def game_rank(self, game, day, score):
        r = self._run("SELECT (SELECT COUNT(*) FROM game_scores WHERE game = %s AND day = %s AND score > %s) + 1 AS rank, "
                      "(SELECT COUNT(*) FROM game_scores WHERE game = %s AND day = %s) AS total",
                      (game, day, float(score), game, day), fetch="one")
        return (int(r["rank"]), int(r["total"])) if r else (None, None)

    def game_alltime(self, game):
        """Tum zamanlar: toplam oynanma ve farkli oyuncu."""
        return self._run("SELECT COUNT(*) AS n, COUNT(DISTINCT COALESCE(player, owner)) AS players, COUNT(DISTINCT day) AS days "
                         "FROM game_scores WHERE game = %s", (game,), fetch="one") or {}

    def game_count_where(self, game, field, value):
        """detail icindeki bir alan belli degerde olan kayit sayisi (quiz: 15/15)."""
        return int(self._run("SELECT COUNT(*) FROM game_scores WHERE game = %s AND (detail->>%s)::float = %s",
                             (game, field, float(value)), fetch="value") or 0)

    def game_stats(self, game, day):
        return self._run("SELECT COUNT(*) AS n, AVG(score) AS avg, MAX(score) AS best FROM game_scores WHERE game = %s AND day = %s",
                         (game, day), fetch="one") or {}

    def game_avg(self, game, day, field):
        """Gunun ortalamasi, detail icindeki bir sayisal alan uzerinden (quiz: dogru sayisi)."""
        v = self._run("SELECT AVG((detail->>%s)::float) FROM game_scores WHERE game = %s AND day = %s",
                      (field, game, day), fetch="value")
        return float(v) if v is not None else None

    def game_mine(self, game, day, player):
        return self._run("SELECT score, detail FROM game_scores WHERE game = %s AND day = %s AND player = %s",
                         (game, day, player), fetch="one")

    def game_details(self, game, since_days=7, limit=2000):
        rows = self._run("SELECT detail FROM game_scores WHERE game = %s AND created_at > NOW() - (%s * INTERVAL '1 day') "
                         "ORDER BY created_at DESC LIMIT %s", (game, int(since_days), int(limit)), fetch="all") or []
        return [r["detail"] for r in rows]

    def game_count(self, game, since_days=None):
        if since_days:
            return self._run("SELECT COUNT(*) FROM game_scores WHERE game = %s AND created_at > NOW() - (%s * INTERVAL '1 day')",
                             (game, int(since_days)), fetch="value") or 0
        return self._run("SELECT COUNT(*) FROM game_scores WHERE game = %s", (game,), fetch="value") or 0

    def tm_record(self, a, b, a_won):
        key = f"{a}|{b}"
        self._run("INSERT INTO tm_matchups (key, a, b, runs, a_wins) VALUES (%s, %s, %s, 1, %s) "
                  "ON CONFLICT (key) DO UPDATE SET runs = tm_matchups.runs + 1, a_wins = tm_matchups.a_wins + EXCLUDED.a_wins, "
                  "updated_at = NOW()", (key, a, b, 1 if a_won else 0))
        return self._run("SELECT runs, a_wins FROM tm_matchups WHERE key = %s", (key,), fetch="one")

    def tm_top(self, limit=10):
        return self._run("SELECT a, b, runs, a_wins FROM tm_matchups ORDER BY runs DESC, updated_at DESC LIMIT %s",
                         (int(limit),), fetch="all") or []

    def tm_get(self, a, b):
        return self._run("SELECT runs, a_wins FROM tm_matchups WHERE key = %s", (f"{a}|{b}",), fetch="one")

    def tm_total(self):
        return self._run("SELECT COALESCE(SUM(runs), 0) FROM tm_matchups", fetch="value") or 0

    def all_sims(self, limit=200):
        import json
        rows = self._run("SELECT game_id, day, payload FROM game_sims ORDER BY day DESC, created_at DESC LIMIT %s",
                         (int(limit),), fetch="all") or []
        out = []
        for r in rows:
            try:
                out.append({"game_id": r["game_id"], "day": r["day"], "sim": json.loads(r["payload"])})
            except ValueError:
                continue
        return out

    def sim_ids(self, game_ids):
        if not game_ids:
            return set()
        rows = self._run("SELECT game_id FROM game_sims WHERE game_id = ANY(%s)", (list(map(str, game_ids)),), fetch="all") or []
        return {r["game_id"] for r in rows}

    # ==================== WATCH PARTY ====================

    def add_watch_message(self, game_id, user_id, username, kind, body):
        return self._run("INSERT INTO watch_messages (game_id, user_id, username, kind, body) "
                         "VALUES (%s, %s, %s, %s, %s) RETURNING id",
                         (str(game_id), user_id, username, kind, body), fetch="value")

    def watch_messages(self, game_id, after=0, limit=80):
        rows = self._run("SELECT id, user_id, username, kind, body, created_at FROM watch_messages "
                         "WHERE game_id = %s AND id > %s ORDER BY id DESC LIMIT %s",
                         (str(game_id), int(after), int(limit)), fetch="all") or []
        return list(reversed(rows))

    # ==================== LIG TAHMINLERI ====================

    def save_prediction(self, user_id, league_ref, season, period, matchup_id, home, away):
        return bool(self._run(
            "INSERT INTO league_predictions (user_id, league_ref, season, period, matchup_id, home, away) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (user_id, league_ref, season, period, matchup_id) "
            "DO UPDATE SET home = EXCLUDED.home, away = EXCLUDED.away, saved_at = NOW()",
            (user_id, str(league_ref), season, period, matchup_id, home, away)))

    def my_predictions(self, user_id, league_ref, season, period):
        rows = self._run("SELECT matchup_id, home, away FROM league_predictions WHERE user_id = %s AND "
                         "league_ref = %s AND season = %s AND period = %s",
                         (user_id, str(league_ref), season, period), fetch="all") or []
        return {r["matchup_id"]: (r["home"], r["away"]) for r in rows}

    def league_predictions(self, league_ref, season):
        return self._run("SELECT p.user_id, u.username, p.period, p.matchup_id, p.home, p.away "
                         "FROM league_predictions p JOIN users u ON u.id = p.user_id "
                         "WHERE p.league_ref = %s AND p.season = %s", (str(league_ref), season), fetch="all") or []

    # ==================== OYUN SERILERI ====================

    def get_streaks(self, user_id):
        rows = self._run("SELECT game, last, streak FROM game_streaks WHERE user_id = %s",
                         (user_id,), fetch="all") or []
        return {r["game"]: {"last": r["last"], "streak": r["streak"]} for r in rows}

    def sync_streak(self, user_id, game, last, streak):
        """Cihazdaki daha uzun seriyi sunucuya yazar (yalnizca ileri gider)."""
        self._run("INSERT INTO game_streaks (user_id, game, last, streak) VALUES (%s, %s, %s, %s) "
                  "ON CONFLICT (user_id, game) DO UPDATE SET last = EXCLUDED.last, streak = EXCLUDED.streak "
                  "WHERE game_streaks.last < EXCLUDED.last OR (game_streaks.last = EXCLUDED.last "
                  "AND game_streaks.streak < EXCLUDED.streak)", (user_id, game, last, streak))

    def bump_streak(self, user_id, game, puzzle, seed=0):
        """Bugun oynandi: dun de oynandiysa seri +1, degilse 1 (ya da cihazdan gelen seri)."""
        row = self._run("SELECT last, streak FROM game_streaks WHERE user_id = %s AND game = %s",
                        (user_id, game), fetch="one")
        if row and row["last"] == puzzle:
            return row["streak"]
        if row and row["last"] == puzzle - 1:
            streak = row["streak"] + 1
        else:
            streak = max(1, int(seed or 0) + 1)
        self._run("INSERT INTO game_streaks (user_id, game, last, streak) VALUES (%s, %s, %s, %s) "
                  "ON CONFLICT (user_id, game) DO UPDATE SET last = EXCLUDED.last, streak = EXCLUDED.streak",
                  (user_id, game, puzzle, streak))
        return streak

    # ==================== DAVET (REFERANS) ====================

    def invite_code(self, user_id):
        """Kullanicinin kisisel davet kodu (ilk istekte uretilir)."""
        code = self._run("SELECT invite_code FROM users WHERE id = %s", (user_id,), fetch="value")
        if code:
            return code
        alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
        for _ in range(5):
            code = "".join(secrets.choice(alphabet) for _ in range(6))
            try:
                if self._run("UPDATE users SET invite_code = %s WHERE id = %s AND invite_code IS NULL",
                             (code, user_id), fetch="rowcount"):
                    return code
            except pg_errors.UniqueViolation:
                continue
        return self._run("SELECT invite_code FROM users WHERE id = %s", (user_id,), fetch="value")

    def user_by_google(self, sub):
        if not sub:
            return None
        return self._run("SELECT id, username, email FROM users WHERE google_sub = %s", (str(sub),), fetch="one")

    def user_by_email(self, email):
        if not email:
            return None
        return self._run("SELECT id, username, email, google_sub FROM users WHERE LOWER(email) = LOWER(%s)",
                         (email.strip(),), fetch="one")

    def username_taken(self, username):
        return bool(self._run("SELECT 1 FROM users WHERE LOWER(username) = LOWER(%s)", (username,), fetch="value"))

    def set_google_sub(self, user_id, sub):
        return bool(self._run("UPDATE users SET google_sub = %s WHERE id = %s AND (google_sub IS NULL OR google_sub = %s)",
                              (str(sub), user_id, str(sub))))

    def user_by_invite(self, code):
        if not code:
            return None
        return self._run("SELECT id, username, email FROM users WHERE invite_code = %s",
                         (code.lower()[:12],), fetch="one")

    def set_referred_by(self, user_id, referrer_id):
        return bool(self._run("UPDATE users SET referred_by = %s WHERE id = %s AND referred_by IS NULL "
                              "AND id <> %s", (referrer_id, user_id, referrer_id), fetch="rowcount"))

    def referral_count(self, user_id):
        return int(self._run("SELECT COUNT(*) FROM users WHERE referred_by = %s", (user_id,), fetch="value") or 0)

    def extend_pro(self, user_id, days):
        """Pro suresini uzatir (suresiz Pro'ya dokunmaz)."""
        plan, expires = self.get_plan(user_id)
        if plan == PLAN_PRO and expires is None:
            return True
        start = expires if (plan == PLAN_PRO and expires and expires > datetime.now()) else datetime.now()
        return bool(self._run("UPDATE users SET plan = %s, plan_expires_at = %s WHERE id = %s",
                              (PLAN_PRO, start + timedelta(days=days), user_id)))

    # ==================== PATREON ====================

    def link_patreon(self, user_id, patreon_id, until):
        """Patreon hesabini uyeye baglar. Bir Patreon tek HoopLife hesabina Pro verir: eski bag kopar."""
        self._run("UPDATE users SET patreon_id = NULL, patreon_until = NULL WHERE patreon_id = %s AND id <> %s",
                  (str(patreon_id), int(user_id)))
        return bool(self._run("UPDATE users SET patreon_id = %s, patreon_until = %s WHERE id = %s",
                              (str(patreon_id), until, int(user_id)), fetch="rowcount"))

    def unlink_patreon(self, user_id):
        return bool(self._run("UPDATE users SET patreon_id = NULL, patreon_until = NULL WHERE id = %s", (int(user_id),)))

    def set_patreon_until(self, patreon_id, until):
        """Webhook: degisen satir sayisi (bagli hesap yoksa 0, veritabani hatasinda None)."""
        return self._run("UPDATE users SET patreon_until = %s WHERE patreon_id = %s", (until, str(patreon_id)), fetch="rowcount")

    def pro_names(self, names):
        """Verilen kullanici adlarindan su an Pro olanlar (tablolardaki PRO isareti)."""
        names = sorted({n for n in names if n})
        if not names:
            return set()
        rows = self._run("SELECT username FROM users WHERE username = ANY(%s) AND (patreon_until > NOW() OR "
                         "(plan = %s AND (plan_expires_at IS NULL OR plan_expires_at > NOW())))", (names, PLAN_PRO), fetch="all") or []
        return {r["username"] for r in rows}

    # ==================== KAYNAK / PRO KODLARI ====================

    def set_signup_source(self, user_id, source):
        return bool(self._run("UPDATE users SET signup_source = %s "
                              "WHERE id = %s AND signup_source IS NULL",
                              ((source or "")[:120], user_id)))

    def signup_sources(self, days=30):
        """Son N gunde kaynak basina kayit sayisi (yonetici paneli)."""
        return self._run(
            "SELECT COALESCE(NULLIF(signup_source, ''), 'direct') AS source, COUNT(*) AS n "
            "FROM users WHERE created_at >= NOW() - %s * INTERVAL '1 day' "
            "GROUP BY 1 ORDER BY n DESC", (days,), fetch="all") or []

    def signup_totals(self):
        return self._run(
            "SELECT COUNT(*) AS total, "
            "COUNT(*) FILTER (WHERE created_at >= NOW() - INTERVAL '1 day') AS day, "
            "COUNT(*) FILTER (WHERE created_at >= NOW() - INTERVAL '7 day') AS week "
            "FROM users", fetch="one") or {}

    def create_promo_code(self, code, pro_days, max_uses, note=""):
        try:
            return bool(self._run(
                "INSERT INTO promo_codes (code, pro_days, max_uses, note) VALUES (%s, %s, %s, %s)",
                (code.upper(), int(pro_days), int(max_uses), note[:200])))
        except pg_errors.UniqueViolation:
            return False

    def list_promo_codes(self):
        return self._run("SELECT code, pro_days, max_uses, uses, note, created_at "
                         "FROM promo_codes ORDER BY created_at DESC LIMIT 50", fetch="all") or []

    def redeem_promo_code(self, user_id, code):
        """
        Kodu kullanir ve Pro'yu acar. (ok, mesaj) doner.
        Kullanim sayaci tek bir kosullu UPDATE ile artiyor: ayni anda iki
        kisi son hakki kullanmaya calissa da sinir asilmiyor.
        """
        code = (code or "").strip().upper()
        if not code:
            return False, "Enter a code."
        row = self._run("SELECT pro_days FROM promo_codes WHERE code = %s", (code,), fetch="one")
        if not row:
            return False, "That code does not exist."
        try:
            added = self._run("INSERT INTO promo_redemptions (code, user_id) VALUES (%s, %s)",
                              (code, user_id))
        except pg_errors.UniqueViolation:
            return False, "You have already used this code."
        if not added:
            return False, "Could not use the code right now. Try again."
        taken = self._run("UPDATE promo_codes SET uses = uses + 1 "
                          "WHERE code = %s AND uses < max_uses", (code,), fetch="rowcount")
        if not taken:
            self._run("DELETE FROM promo_redemptions WHERE code = %s AND user_id = %s",
                      (code, user_id))
            return False, "This code has been used up."
        days = int(row["pro_days"])
        # Zaten Pro olana sure eklenir, kisaltilmaz
        plan, expires = self.get_plan(user_id)
        if plan == PLAN_PRO and expires is None:
            return True, "You already have Pro with no end date."
        start = expires if (plan == PLAN_PRO and expires and expires > datetime.now()) else datetime.now()
        self._run("UPDATE users SET plan = %s, plan_expires_at = %s WHERE id = %s",
                  (PLAN_PRO, start + timedelta(days=days), user_id))
        return True, f"Pro unlocked for {days} days."

    # ==================== KAYITLI MOCK DRAFTLAR ====================

    def ensure_draft_table(self):
        """Tablo sema adiminda olusuyor; eski surumlerden kalan tabloya eksik sutunlari ekler."""
        for sql in ("ALTER TABLE mock_drafts ADD COLUMN IF NOT EXISTS format TEXT",
                    "ALTER TABLE mock_drafts ADD COLUMN IF NOT EXISTS team_count INTEGER",
                    "ALTER TABLE mock_drafts ADD COLUMN IF NOT EXISTS rounds INTEGER"):
            self._run(sql)
        return True

    def saved_draft_count(self, user_id):
        return int(self._run("SELECT COUNT(*) FROM mock_drafts WHERE user_id = %s",
                             (user_id,), fetch="value") or 0)

    def save_mock_draft(self, user_id, name, state_blob, grade=None, draft_id=None):
        """
        Draftin kaydi. Liste ekraninin gosterdigi ozet alanlar (format,
        takim sayisi, tur, bitti mi) ayri sutunlarda tutuluyor; eskiden
        yalnizca JSON'a yaziliyordu ve liste ekrani bu alanlari
        bulamayip cokuyordu.
        """
        meta = (state_blob.get("format"), state_blob.get("team_count"),
                state_blob.get("rounds"), bool(state_blob.get("complete")))
        if draft_id:
            updated = self._run(
                "UPDATE mock_drafts SET name = %s, state = %s, grade = %s, format = %s, "
                "team_count = %s, rounds = %s, complete = %s, "
                "updated_at = CURRENT_TIMESTAMP WHERE id = %s AND user_id = %s",
                (name, json.dumps(state_blob), grade, *meta, draft_id, user_id),
                fetch="rowcount")
            return draft_id if updated else None
        return self._run(
            "INSERT INTO mock_drafts (user_id, name, state, grade, format, team_count, "
            "rounds, complete) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (user_id, name, json.dumps(state_blob), grade, *meta), fetch="value")

    def list_mock_drafts(self, user_id, limit=25):
        return self._run(
            "SELECT id, name, grade, complete, format, team_count, rounds, "
            "created_at, updated_at "
            "FROM mock_drafts WHERE user_id = %s ORDER BY updated_at DESC LIMIT %s",
            (user_id, limit), fetch="all") or []

    # ==================== SUREN MOCK DRAFTLAR ====================

    def save_live_draft(self, draft_id, owner, state_blob, saved_id=None):
        return bool(self._run(
            "INSERT INTO live_drafts (id, owner, state, saved_id, updated_at) "
            "VALUES (%s, %s, %s, %s, CURRENT_TIMESTAMP) "
            "ON CONFLICT (id) DO UPDATE SET state = EXCLUDED.state, "
            "saved_id = EXCLUDED.saved_id, updated_at = CURRENT_TIMESTAMP",
            (draft_id, owner, json.dumps(state_blob), saved_id)))

    def load_live_draft(self, draft_id, owner):
        row = self._run("SELECT state, saved_id FROM live_drafts WHERE id = %s AND owner = %s",
                        (draft_id, owner), fetch="one")
        if not row:
            return None
        state = row["state"]
        if isinstance(state, str):
            state = json.loads(state)
        return state, row.get("saved_id")

    def claim_live_drafts(self, old_owner, new_owner):
        """Misafirken baslanan draftlar giris/kayit sonrasi hesaba gecer."""
        return self._run("UPDATE live_drafts SET owner = %s WHERE owner = %s",
                         (new_owner, old_owner), fetch="rowcount") or 0

    def get_daily_stats(self, user_id):
        value = self._run("SELECT stats FROM daily_stats WHERE user_id = %s", (user_id,), fetch="value")
        if isinstance(value, str):
            value = json.loads(value)
        return value

    def save_daily_stats(self, user_id, stats):
        return bool(self._run(
            "INSERT INTO daily_stats (user_id, stats, updated_at) VALUES (%s, %s, NOW()) "
            "ON CONFLICT (user_id) DO UPDATE SET stats = EXCLUDED.stats, updated_at = NOW()",
            (user_id, json.dumps(stats))))

    def purge_live_drafts(self, days=3):
        return self._run("DELETE FROM live_drafts WHERE updated_at < CURRENT_TIMESTAMP - %s * INTERVAL '1 day'",
                         (days,), fetch="rowcount")

    def load_mock_draft(self, user_id, draft_id):
        return self._run("SELECT * FROM mock_drafts WHERE id = %s AND user_id = %s",
                         (draft_id, user_id), fetch="one")

    def delete_mock_draft(self, user_id, draft_id):
        affected = self._run("DELETE FROM mock_drafts WHERE id = %s AND user_id = %s",
                             (draft_id, user_id), fetch="rowcount")
        return bool(affected)


    # ==================== ALT/UST TAHMINI ====================

    def ensure_win_pick_tables(self):
        """
        Iki tablo: dondurulmus baremler ve kullanici tahminleri.

        Baremler ayri bir tabloda tutuluyor cunku yarismanin adil olmasi
        icin cizginin donmasi sart: model her gun yeniden hesaplansa,
        erken tahmin eden ile gec tahmin eden farkli bareme oynamis olur.
        Bir sezon icin bir kez yazilir, sonra hep oradan okunur.

        Surec basina bir kez calisir. Her cagrida calistirmak dort DDL
        gidis-donusu demekti ve altindaki asil sorguyu golgede birakiyordu:
        olculdu, basit bir SELECT 1.5 saniye suruyordu, bunun ~1.4'u bu
        kontroldu.
        """
        if self._win_tables_ready:
            return True

        lines = self._run(
            """CREATE TABLE IF NOT EXISTS season_win_lines (
                   season INTEGER NOT NULL,
                   team TEXT NOT NULL,
                   team_name TEXT NOT NULL,
                   line NUMERIC(4,1) NOT NULL,
                   projected NUMERIC(4,1),
                   frozen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                   PRIMARY KEY (season, team)
               )""")
        # Konferans ve gecen sezon rekoru sonradan eklendi. Bunlar cizgiyi
        # degistirmeyen gosterim alanlari ama burada durmalari sart: yoksa
        # sayfa her acilista sadece bu iki alan icin butun draft tablosunu
        # (16MB) yeniden cekmek zorunda kaliyor.
        self._run("ALTER TABLE season_win_lines ADD COLUMN IF NOT EXISTS conf TEXT")
        self._run("ALTER TABLE season_win_lines "
                  "ADD COLUMN IF NOT EXISTS last_wins NUMERIC(4,1)")
        # Vegas oranlari (ust / alt). Model cizgisinden Vegas'a gecildiginde
        # eklendi; model satirlarinda bos.
        self._run("ALTER TABLE season_win_lines ADD COLUMN IF NOT EXISTS over_odds INTEGER")
        self._run("ALTER TABLE season_win_lines ADD COLUMN IF NOT EXISTS under_odds INTEGER")
        self._win_tables_ready = bool(lines)
        picks = self._run(
            """CREATE TABLE IF NOT EXISTS season_win_picks (
                   user_id INTEGER NOT NULL,
                   season INTEGER NOT NULL,
                   team TEXT NOT NULL,
                   pick TEXT NOT NULL CHECK (pick IN ('over', 'under')),
                   line NUMERIC(4,1) NOT NULL,
                   created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                   updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                   PRIMARY KEY (user_id, season, team)
               )""")
        return bool(lines and picks)

    def win_lines_frozen(self, season):
        """Bu sezonun baremleri daha once dondurulmus mu?"""
        self.ensure_win_pick_tables()
        return int(self._run("SELECT COUNT(*) FROM season_win_lines WHERE season = %s",
                             (season,), fetch="value") or 0) > 0

    def freeze_win_lines(self, season, rows):
        """
        Baremleri bir kez yazar. Zaten varsa hicbir seye dokunmaz.

        rows: [{team, team_name, line, projected}, ...]
        """
        self.ensure_win_pick_tables()
        if self.win_lines_frozen(season):
            return False
        for row in rows:
            self._run(
                "INSERT INTO season_win_lines "
                "(season, team, team_name, line, projected, conf, last_wins, "
                " over_odds, under_odds) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (season, team) DO NOTHING",
                (season, row["team"], row["team_name"], row["line"],
                 row.get("projected"), row.get("conf"), row.get("last_wins"),
                 row.get("over_odds"), row.get("under_odds")))
        return True

    def replace_win_lines(self, season, lines):
        """
        Dondurulmus cizgileri yenileriyle degistirir (model -> Vegas).

        lines: {team: (line, over_odds, under_odds)}

        Mevcut tahminler korunabildigi kadar korunur. 45.5 ustu diyen biri
        43.5 ustunu de zaten demis oluyor; o tahmin yeni cizgiye tasinir.
        Yeni cizginin ima etmedigi tahmin (45.5 ustu -> 47.5) silinir:
        kullanici adina bir karar uydurulmuyor, yeniden secmesi gerekiyor.

        Returns:
            Silinen tahmin sayisi, basarisizsa None.
        """
        self.ensure_win_pick_tables()
        cleared = 0
        for team, (line, over_odds, under_odds) in lines.items():
            done = self._run(
                "UPDATE season_win_lines SET line = %s, over_odds = %s, "
                "under_odds = %s, frozen_at = CURRENT_TIMESTAMP "
                "WHERE season = %s AND team = %s",
                (line, over_odds, under_odds, season, team))
            if not done:
                return None
            self._run(
                "UPDATE season_win_picks SET line = %s, updated_at = CURRENT_TIMESTAMP "
                "WHERE season = %s AND team = %s AND line <> %s AND "
                "((pick = 'over' AND line >= %s) OR (pick = 'under' AND line <= %s))",
                (line, season, team, line, line, line))
            cleared += int(self._run(
                "DELETE FROM season_win_picks "
                "WHERE season = %s AND team = %s AND line <> %s",
                (season, team, line), fetch="rowcount") or 0)
        return cleared

    def backfill_win_line_details(self, season, rows):
        """
        Dondurulmus satirlara konferans/gecen sezon bilgisini ekler.

        Cizgiye dokunmaz - yalnizca gosterim alanlarini doldurur, ve bir kez
        doldurulduktan sonra model bir daha hic calistirilmaz.
        """
        self.ensure_win_pick_tables()
        for row in rows:
            self._run(
                "UPDATE season_win_lines SET conf = %s, last_wins = %s "
                "WHERE season = %s AND team = %s AND conf IS NULL",
                (row.get("conf"), row.get("last_wins"), season, row["team"]))
        return True

    def get_win_lines(self, season):
        self.ensure_win_pick_tables()
        return self._run(
            "SELECT team, team_name, line, projected, conf, last_wins, "
            "over_odds, under_odds, frozen_at "
            "FROM season_win_lines WHERE season = %s ORDER BY line DESC",
            (season,), fetch="all") or []

    def save_win_pick(self, user_id, season, team, pick, line):
        """Tahmini yazar veya degistirir (son teslim tarihine kadar)."""
        self.ensure_win_pick_tables()
        return bool(self._run(
            "INSERT INTO season_win_picks (user_id, season, team, pick, line) "
            "VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT (user_id, season, team) DO UPDATE SET "
            "pick = EXCLUDED.pick, updated_at = CURRENT_TIMESTAMP",
            (user_id, season, team, pick, line)))

    def clear_win_pick(self, user_id, season, team):
        self.ensure_win_pick_tables()
        return bool(self._run(
            "DELETE FROM season_win_picks WHERE user_id = %s AND season = %s AND team = %s",
            (user_id, season, team), fetch="rowcount"))

    def get_win_picks(self, user_id, season):
        """{team: pick} seklinde kullanicinin tahminleri."""
        self.ensure_win_pick_tables()
        rows = self._run(
            "SELECT team, pick FROM season_win_picks WHERE user_id = %s AND season = %s",
            (user_id, season), fetch="all") or []
        return {row["team"]: row["pick"] for row in rows}

    def win_pick_counts(self, season):
        """Her takimda kac kisi ust, kac kisi alt demis (kalabalik gorunsun)."""
        self.ensure_win_pick_tables()
        rows = self._run(
            "SELECT team, pick, COUNT(*) AS n FROM season_win_picks "
            "WHERE season = %s GROUP BY team, pick", (season,), fetch="all") or []
        out = {}
        for row in rows:
            out.setdefault(row["team"], {"over": 0, "under": 0})[row["pick"]] = int(row["n"])
        return out


db = Database()
