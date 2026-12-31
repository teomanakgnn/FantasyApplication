"""Yilbasi penceresi: ABD Dogu saatiyle 1 Ocak 23:59'a kadar, sonra kendiliginden kalkar."""
from datetime import datetime, timezone

from web.core import new_year_until


def test_ends_at_midnight_eastern():
    on = lambda *a, path="/": new_year_until(path, datetime(*a, tzinfo=timezone.utc)) is not None
    assert on(2026, 12, 31, 14)
    assert on(2027, 1, 2, 4, 59)            # 1 Ocak 23:59 ET
    assert not on(2027, 1, 2, 5, 0)


def test_not_on_sign_in_admin_or_live_rooms():
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    for path in ("/login", "/register", "/admin/visitors", "/grid/room/abc", "/82-0/room/abc", "/auction/room/abc"):
        assert new_year_until(path, now) is None, path
    for path in ("/", "/grid", "/players/larry-bird", "/nba/scores"):
        assert new_year_until(path, now), path
