"""
Gunun Instagram gonderilerini (early, late) ve reel'ini HoopLife Studio ile cizer, siteye yukler
(GitHub Actions, .github/workflows/reels.yml). Tasarimlar assets/ig/ altinda HTML/CSS; Chromium
(Playwright) ile JPEG ve MP4'e cevrilir. Site yuklenen tasarimi kullanir, yoksa eski cizime duser.

    python scripts/make_studio.py                        # bugun (UTC), siteye yukler
    python scripts/make_studio.py --day 2026-12-22 --out studio_out   # yalnizca klasore yaz

Ortam: IG_SHARE_KEY (yukleme anahtari), SITE_URL (varsayilan https://app.hooplifenba.com).
Kurulum: pip install -r requirements.txt -r requirements-studio.txt && playwright install --with-deps chromium
"""
import argparse
import base64
import os
import sys
import time
from datetime import date, datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import requests  # noqa: E402

from services import ig_studio  # noqa: E402


def _post(path, payload):
    key = os.environ.get("IG_SHARE_KEY", "").strip()
    if not key:
        print("IG_SHARE_KEY missing")
        return False
    site = os.environ.get("SITE_URL", "https://app.hooplifenba.com").rstrip("/")
    for attempt in range(3):
        try:
            r = requests.post(f"{site}{path}", headers={"x-key": key}, json=payload, timeout=180)
            print("upload", path, r.status_code, r.text[:200])
            if r.ok:
                return True
            if r.status_code < 500:
                return False
        except requests.RequestException as exc:
            print("upload error", path, exc)
        time.sleep(10 * (attempt + 1))
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", default=datetime.now(timezone.utc).date().isoformat())
    ap.add_argument("--out", default="", help="klasor: yuklemek yerine dosyalari buraya yaz")
    ap.add_argument("--save", default="", help="klasor: yuklemenin yaninda dosyalari buraya da yaz (Actions onizlemesi)")
    ap.add_argument("--only", default="", help="early,late,reel (bos: hepsi)")
    args = ap.parse_args()
    day = date.fromisoformat(args.day)
    only = set(filter(None, args.only.split(","))) or {"early", "late", "reel"}
    keep = args.out or args.save
    if keep:
        os.makedirs(keep, exist_ok=True)
    ok = True
    R = ig_studio.Renderer()
    try:
        for slot in ("early", "late"):
            if slot not in only:
                continue
            t0 = time.time()
            try:
                post = ig_studio.choose(day, slot)
                images = [R.image(h) for h in post["pages"]] if post else []
            except Exception as exc:
                print(f"{slot} failed: {exc}")
                post, images = None, []
            if not post or not images:
                print(f"{day} {slot}: no studio post (site falls back to the old drawing)")
                continue
            print(f"{day} {slot} {post['kind']}: {len(images)} image(s), {sum(map(len, images)) // 1024} KB in {time.time() - t0:.0f}s")
            if keep:
                for i, img in enumerate(images):
                    with open(os.path.join(keep, f"{slot}-{i + 1}.jpg"), "wb") as f:
                        f.write(img)
                with open(os.path.join(keep, f"{slot}.txt"), "w", encoding="utf-8") as f:
                    f.write(post["caption"])
            if args.out:
                continue
            ok &= _post("/api/ig/post", {"day": day.isoformat(), "slot": slot, "kind": post["kind"], "title": post["title"],
                                         "caption": post["caption"], "images": [base64.b64encode(x).decode("ascii") for x in images]})
        if "reel" in only:
            t0 = time.time()
            reel, video = None, None
            try:
                reel = ig_studio.reel(day)
                video = R.video(reel["html"]) if reel else None
            except Exception as exc:
                print(f"studio reel failed: {exc}")
            if not video:                                  # yedek: eski Pillow reel'i
                from services import ig_reels
                old = ig_reels.produce(day)
                if old:
                    reel, video = {"kind": old["kind"], "caption": old["caption"]}, old["video"]
            if not video:
                print("no reel today (no data)")
            else:
                print(f"{day} reel {reel['kind']}: {len(video) // 1024} KB in {time.time() - t0:.0f}s")
                if keep:
                    with open(os.path.join(keep, "reel.mp4"), "wb") as f:
                        f.write(video)
                    with open(os.path.join(keep, "reel.txt"), "w", encoding="utf-8") as f:
                        f.write(reel["caption"])
                if not args.out:
                    ok &= _post("/api/ig/reel", {"day": day.isoformat(), "kind": reel["kind"], "caption": reel["caption"],
                                                 "video": base64.b64encode(video).decode("ascii")})
    finally:
        R.close()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
