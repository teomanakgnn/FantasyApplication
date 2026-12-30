"""
Sureli bellek onbellegi (Streamlit'in st.cache_data'sinin yerine).

Ayni argumanlarla gelen cagriyi, sure dolana kadar ilk sonucla yanitlar.
Ayni anahtar icin ayni anda gelen iki istek, pahali islemi iki kez
calistirmaz: ikincisi birincinin bitmesini bekler (ESPN'e ayni anda
otuz istek yagmasin diye).

Donen deger paylasilir. pandas DataFrame gibi degistirilebilir nesneler
cagiran tarafta degistirilecekse once kopyalanmali; st.cache_data
her seferinde kopya donduruyordu, bu yuzden kopyalama burada da
varsayilan olarak acik.
"""
import copy
import functools
import threading
import time

_REGISTRY = []


def _key(args, kwargs):
    try:
        return (args, tuple(sorted(kwargs.items())))
    except TypeError:
        return repr((args, sorted(kwargs.items())))


def _empty(value):
    if value is None:
        return True
    if hasattr(value, "empty") and isinstance(getattr(value, "empty"), bool):
        return value.empty
    try:
        return len(value) == 0
    except TypeError:
        return False


def cache_data(ttl=None, show_spinner=None, copy_result=True, max_entries=256, skip_empty=False):
    """
    Dekorator. ``ttl`` saniye cinsinden (None = surec boyunca).

    ``skip_empty``: bos sonuc (bos liste/sozluk, None) saklanmaz. ESPN'in
    anlik bir hatasi ya da henuz dolmamis veri uzun sure onbellekte kalmasin
    (bir macin kutu skoru 24 saat bos gorunuyordu).

    ``show_spinner`` Streamlit uyumlulugu icin kabul edilip yok sayilir.
    ``_`` ile baslayan anahtar kelime argumanlari da Streamlit'teki gibi
    anahtara girmez.
    """
    def wrap(func):
        store = {}
        locks = {}
        guard = threading.Lock()

        @functools.wraps(func)
        def inner(*args, **kwargs):
            visible = {k: v for k, v in kwargs.items() if not k.startswith("_")}
            key = _key(args, visible)
            now = time.time()
            hit = store.get(key)
            if hit is not None and (ttl is None or now - hit[0] < ttl):
                return copy.deepcopy(hit[1]) if copy_result else hit[1]

            with guard:
                lock = locks.setdefault(key, threading.Lock())
            with lock:
                hit = store.get(key)
                if hit is not None and (ttl is None or time.time() - hit[0] < ttl):
                    return copy.deepcopy(hit[1]) if copy_result else hit[1]
                value = func(*args, **kwargs)
                if skip_empty and _empty(value):
                    return value
                with guard:      # farkli anahtarlar ayni anda yazar: arama sirasinda sozluk degismesin
                    if len(store) >= max_entries:
                        oldest = min(store, key=lambda k: store[k][0])
                        store.pop(oldest, None)
                    store[key] = (time.time(), value)
                if time.time() - swept[0] > 60:
                    sweep()
                return copy.deepcopy(value) if copy_result else value

        swept = [time.time()]

        def sweep():
            """Suresi dolan kayitlari ve artik anahtari olmayan kilitleri at. Eskiden
            suresi dolan kayit, yerine yenisi gelene kadar bellekte kaliyordu (botlarin
            bir kez actigi her oyuncu/mac sayfasinin verisi saatlerce)."""
            swept[0] = time.time()
            with guard:
                if ttl is not None:
                    cutoff = time.time() - ttl
                    for k in [k for k, v in store.items() if v[0] < cutoff]:
                        store.pop(k, None)
                for k in [k for k, lk in locks.items() if k not in store and not lk.locked()]:
                    locks.pop(k, None)

        def clear():
            with guard:
                store.clear()

        inner.clear = clear
        inner.sweep = sweep
        inner.size = lambda: len(store)
        _REGISTRY.append(inner)
        return inner

    return wrap


def clear_all():
    for func in _REGISTRY:
        func.clear()


def sweep_all():
    """Tum onbelleklerde suresi dolanlari at; (ad, kayit sayisi) listesi dondur."""
    sizes = []
    for func in _REGISTRY:
        try:
            func.sweep()
            sizes.append((f"{func.__module__}.{func.__qualname__}", func.size()))
        except Exception:
            pass
    return sizes
