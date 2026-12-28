"""Skor kartinda baslama saati: yalnizca baslamamis ve saati belli maclarda, ABD Dogu saatiyle."""
from services.espn_api import _tip_time


def _tip(date, desc="Scheduled", valid=True):
    return _tip_time({"date": date}, {"status": {"type": {"description": desc}}, "timeValid": valid})


def test_tip_time():
    assert _tip("2026-12-29T00:30Z") == "7:30 PM ET"
    assert _tip("2026-12-25T17:00Z") == "12:00 PM ET"
    assert _tip("2026-10-21T00:00Z") == "8:00 PM ET"        # yaz saati
    assert _tip("2026-12-29T05:00Z", valid=False) is None   # saat belli degil
    assert _tip("2026-12-29T00:30Z", "In Progress") is None
    assert _tip("2026-12-29T00:30Z", "Final") is None
    assert _tip("") is None
