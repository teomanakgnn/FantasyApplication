"""
Kilitlenme bekcisi.

Sunucu zaman zaman ayakta kalip yanit vermeyi kesiyordu (is parcacigi havuzu
tukeniyor ya da bir istek takiliyor) ve Fly'dan elle yeniden baslatmak
gerekiyordu. Fly'in saglik kontrolu makineyi yeniden baslatmaz, yalnizca
trafigi keser.

Bu bekci her 30 sn'de kendi /healthz adresini cagirir. /healthz bilerek
senkron: istekleri isleyen ayni havuzda calisir, havuz tukenince o da yanit
veremez. Ust uste 4 deneme (yaklasik 2 dk) yanitsiz kalirsa tum is
parcaciklarinin yigin dokumunu loglara basar (sebebi sonradan gorebilmek
icin) ve sureci hata koduyla kapatir; Fly'in "on-failure" politikasi makineyi
yeniden baslatir.
"""
import faulthandler
import os
import sys
import threading
import time
import urllib.error
import urllib.request

INTERVAL = 30
TIMEOUT = 15
MAX_FAILURES = 4


def _alive(url):
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as resp:
            resp.read()
        return True
    except urllib.error.HTTPError:
        return True        # 503 (isinma) da olsa sunucu yanit veriyor
    except Exception:
        return False


MEM_FILE = "/tmp/hooplife_mem.json"
MEM_EVERY = 300


def _rss_mb():
    out = {}
    try:
        for line in open("/proc/self/status"):
            if line.startswith(("VmRSS", "VmHWM", "VmSwap")):
                out[line.split(":")[0]] = round(int(line.split()[1]) / 1024)
    except OSError:
        pass
    return out


def _tidy_memory():
    """
    Bellek bakimi (5 dk'da bir): suresi dolan onbellek kayitlarini at, bos kalan
    bellegi isletim sistemine geri ver (glibc kendiliginden vermiyor; 1 GB makine
    zirvede tasip OOM ile oluyordu) ve durumu dosyaya yaz:
    `fly ssh console -C "cat /tmp/hooplife_mem.json"`.
    """
    import ctypes
    import gc
    import json
    before = _rss_mb()
    sizes = []
    try:
        from services import cache
        sizes = cache.sweep_all()
    except Exception:
        pass
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:
        pass
    try:
        from services import espn_api
        final = len(espn_api._FINAL_CACHE)
    except Exception:
        final = None
    report = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "before": before, "after": _rss_mb(),
              # blocks: yasayan Python nesneleri. RSS artar da bu artmazsa sizinti degil, bellek parcalanmasi
              "blocks": sys.getallocatedblocks(), "final_cache": final, "threads": threading.active_count(),
              "caches": sorted([s for s in sizes if s[1]], key=lambda s: -s[1])[:25]}
    try:
        with open(MEM_FILE, "w") as fh:
            json.dump(report, fh, indent=1)
    except OSError:
        pass


def _loop(url):
    time.sleep(180)        # acilis ve isinma bitsin
    failures = 0
    tidied = 0
    while True:
        if time.time() - tidied > MEM_EVERY:
            tidied = time.time()
            try:
                _tidy_memory()
            except Exception as exc:
                print(f"watchdog: bellek bakimi basarisiz: {exc}", flush=True)
        if _alive(url):
            failures = 0
        else:
            failures += 1
            print(f"watchdog: /healthz yanit vermedi ({failures}/{MAX_FAILURES})", flush=True)
            if failures >= MAX_FAILURES:
                print("watchdog: sunucu kilitlendi, is parcaciklari:", flush=True)
                faulthandler.dump_traceback(file=sys.stdout, all_threads=True)
                sys.stdout.flush()
                try:
                    from services import mailer
                    mailer.alert("Server hung, restarting", "Watchdog: /healthz did not answer for 2 minutes.")
                except Exception:
                    pass
                time.sleep(5)      # e-posta arka planda gitsin
                os._exit(3)
        time.sleep(INTERVAL)


def start(port):
    url = f"http://127.0.0.1:{port}/healthz"
    threading.Thread(target=_loop, args=(url,), daemon=True, name="watchdog").start()
