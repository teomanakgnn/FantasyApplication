"""
Gunun Instagram reel'ini uretir ve siteye yukler (GitHub Actions, .github/workflows/reels.yml).

Video sitenin sunucusunda uretilmiyor: Pillow ile kare kare cizim Python kilidini tutuyor ve site
dakikalarca yavasliyordu. Burada (Actions makinesinde) uretilip /api/ig/reel'e gizli anahtarla gonderilir.

    python scripts/make_reel.py                 # bugun (UTC), siteye yukler
    python scripts/make_reel.py --day 2026-12-22 --out reel.mp4   # yalnizca dosyaya yaz

Ortam: IG_SHARE_KEY (yukleme anahtari), SITE_URL (varsayilan https://app.hooplifenba.com).
"""
import argparse
import base64
import os
import sys
import time
from datetime import date, datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import requests  # noqa: E402

from services import ig_reels  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", default=datetime.now(timezone.utc).date().isoformat())
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    day = date.fromisoformat(args.day)
    t0 = time.time()
    reel = ig_reels.produce(day)
    if not reel:
        print("no reel today (no data)")
        return 1
    print(f"{day} {reel['kind']}: {len(reel['video']) // 1024} KB in {time.time() - t0:.0f}s")
    if args.out:
        with open(args.out, "wb") as f:
            f.write(reel["video"])
        return 0
    key = os.environ.get("IG_SHARE_KEY", "").strip()
    if not key:
        print("IG_SHARE_KEY missing")
        return 1
    site = os.environ.get("SITE_URL", "https://app.hooplifenba.com").rstrip("/")
    r = requests.post(f"{site}/api/ig/reel", headers={"x-key": key}, timeout=120,
                      json={"day": day.isoformat(), "kind": reel["kind"], "caption": reel["caption"],
                            "video": base64.b64encode(reel["video"]).decode("ascii")})
    print("upload", r.status_code, r.text[:200])
    return 0 if r.ok else 1


if __name__ == "__main__":
    sys.exit(main())
