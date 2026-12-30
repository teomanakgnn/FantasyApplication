"""Onbellek ayni anda cok is parcacigindan yazilir: en eskiyi ararken sozluk degisip sayfa dusmesin."""
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

from services import espn_api
from services.cache import cache_data


@pytest.fixture(autouse=True)
def _fast_switch():
    old = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    yield
    sys.setswitchinterval(old)


def _hammer(fn, n=6000):
    with ThreadPoolExecutor(16) as ex:
        assert list(ex.map(fn, range(n))) == [[i] for i in range(n)]


def test_final_cache_concurrent_eviction(monkeypatch):
    monkeypatch.setattr(espn_api, "_FINAL_CACHE", {})
    _hammer(lambda i: espn_api._cached_if_final("box", i, lambda g: ([g], "post")))
    assert len(espn_api._FINAL_CACHE) == 400


def test_cache_data_concurrent_eviction():
    f = cache_data(ttl=600, max_entries=200)(lambda i: [i])
    _hammer(f)
    assert f.size() == 200
