"""Site ici ?ref= etiketleri ziyaretcinin kaynagi sayilmaz; disaridaki etiketler sayilir."""
import re

from fastapi import Response
from starlette.requests import Request

from services.database import INTERNAL_REF, Database
from web.core import SOURCE_COOKIE, remember_source


def _cookie(query, referer=""):
    headers = [(b"host", b"testserver")] + ([(b"referer", referer.encode())] if referer else [])
    req = Request({"type": "http", "method": "GET", "path": "/", "query_string": query.encode(), "headers": headers,
                   "scheme": "http", "server": ("testserver", 80), "client": ("127.0.0.1", 1)})
    res = Response()
    remember_source(req, res)
    return next((c for c in res.headers.getlist("set-cookie") if c.startswith(SOURCE_COOKIE + "=")), "")


def test_internal_ref_is_not_a_source():
    assert _cookie("ref=rel-home-scores") == "" and _cookie("ref=career-next") == "" and _cookie("ref=career-end") == ""
    assert "google" in _cookie("ref=rel-home-scores", "https://www.google.com/")
    assert "career-share" in _cookie("ref=career-share") and "pwa" in _cookie("ref=pwa")
    for tag in ("career-share", "grid-share", "pwa", "instagram", "ref:google.com", ""):
        assert not re.match(INTERNAL_REF, tag)


def test_visitor_sql_has_no_stray_percent():
    """Sorgu parametreyle calisir: SQL'deki tek % psycopg2'yi dusurur."""
    assert "%" not in Database._visitor_days("ts >= CURRENT_DATE")


def test_bot_rules_keep_one_date_placeholder():
    """Sorgular tek tarih parametresi verir: filtreye eklenen kural "where"i ikinci kez kullanirsa rapor bozulur."""
    sql = Database._visitor_days("ts >= %s")
    assert sql.count("%s") == 1
    assert "NOT rapid" in sql and "FROM crowd" in sql
