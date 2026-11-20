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


def _loop(url):
    time.sleep(180)        # acilis ve isinma bitsin
    failures = 0
    while True:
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
