"""Yonetici: davet e-postalari gonderme paneli ve abonelikten cikma sayfasi."""
from fastapi import APIRouter, Form, Request
from fastapi.responses import PlainTextResponse

import config
from services import mailer, outreach, partners
from services.database import db
from web.core import client_ip, current_user, login_required, redirect, render

router = APIRouter()


def _admin(request):
    user = current_user(request)
    return user if user and user.get("username") in config.ADMIN_USERNAMES else None


def _page(request, **context):
    context.setdefault("subject", outreach.DEFAULT_SUBJECT)
    context.setdefault("body", outreach.DEFAULT_BODY)
    context.setdefault("code", "HOOPFRIENDS")
    context.setdefault("recipients", "")
    context.setdefault("resend", False)
    return render(request, "admin_outreach.html", active="account",
                  sender=config.OUTREACH_FROM, reply_to=config.OUTREACH_REPLY_TO,
                  sent_today=db.outreach_sent_today(), daily_limit=config.OUTREACH_DAILY_LIMIT,
                  max_per_send=outreach.MAX_PER_SEND, history=db.outreach_recent(),
                  email_signups=db.outreach_signups(), mail_ready=mailer.enabled(), **context)


@router.get("/admin/outreach")
def outreach_page(request: Request):
    gate = login_required(request)
    if gate:
        return gate
    if not _admin(request):
        return redirect("/account", "Admins only.", "error")
    return _page(request)


def _plan(people, resend):
    """Kime gidecek, kim neden atlanacak."""
    history = db.outreach_status([p["email"] for p in people])
    send, skipped = [], []
    for p in people:
        past = history.get(p["email"])
        if past and past["status"] == "unsubscribed":
            skipped.append((p, "unsubscribed"))
        elif past and past["status"] == "sent" and not resend:
            skipped.append((p, "already emailed"))
        else:
            send.append(p)
    return send, skipped


@router.post("/admin/outreach")
def outreach_send(request: Request, action: str = Form("preview"), recipients: str = Form(""),
                  subject: str = Form(""), body: str = Form(""), code: str = Form(""),
                  resend: str = Form(None)):
    admin = _admin(request)
    if not admin:
        return redirect("/account", "Admins only.", "error")
    subject = subject.strip()[:150] or outreach.DEFAULT_SUBJECT
    body = body.strip() or outreach.DEFAULT_BODY
    code = "".join(ch for ch in code.upper() if ch.isalnum() or ch in "-_")[:32]
    form = {"recipients": recipients, "subject": subject, "body": body, "code": code,
            "resend": bool(resend)}

    if action == "test":
        me = {"email": admin["email"], "name": admin.get("username") or ""}
        ok, error = mailer.send_batch([outreach.message(me, subject, body, code)])
        if ok:
            return _page(request, notice=f"Test email sent to {me['email']}.", **form)
        return _page(request, error=f"Test email failed: {error}", **form)

    people, bad = outreach.parse_recipients(recipients)
    send, skipped = _plan(people, bool(resend))
    if not people:
        return _page(request, error="Add at least one email address.", bad=bad, **form)
    if len(send) > outreach.MAX_PER_SEND:
        return _page(request, error=f"At most {outreach.MAX_PER_SEND} people per send. Split the list.",
                     bad=bad, **form)
    left = config.OUTREACH_DAILY_LIMIT - db.outreach_sent_today()
    if len(send) > left:
        return _page(request, error=f"Today's limit leaves room for {max(0, left)} more emails. "
                                    "Send the rest tomorrow.", bad=bad, **form)

    if action != "send":
        preview = outreach.render(send[0] if send else people[0], subject, body, code)
        return _page(request, preview=preview, to_send=send, skipped=skipped, bad=bad, **form)

    if not send:
        return _page(request, error="Nobody left to email in this list.", skipped=skipped, bad=bad, **form)
    ok, error = mailer.send_batch([outreach.message(p, subject, body, code) for p in send])
    for p in send:
        db.outreach_record(p["email"], p["name"], ok, error)
    if not ok:
        return _page(request, error=f"Sending failed: {error}", bad=bad, **form)
    form["recipients"] = ""
    return _page(request, notice=f"Sent to {len(send)} people."
                 + (f" Skipped {len(skipped)}." if skipped else ""), skipped=skipped, bad=bad, **form)


# ==================== ZIYARETCILER ====================

def _flag(iso):
    iso = (iso or "").upper()
    if len(iso) != 2 or not iso.isalpha():
        return "🌐"
    return "".join(chr(0x1F1E6 + ord(c) - 65) for c in iso)


@router.get("/admin/visitors")
def visitors_page(request: Request, days: int = 7):
    gate = login_required(request)
    if gate:
        return gate
    if not _admin(request):
        return redirect("/account", "Admins only.", "error")
    days = days if days in (1, 7, 30, 90) else 7
    report = db.visitor_report(days)
    for row in report["countries"]:
        row["flag"] = _flag(row.get("iso"))
    total = sum(r["visitors"] for r in report["countries"]) or 1
    for row in report["countries"]:
        row["share"] = round(100 * row["visitors"] / total)
    return render(request, "admin_visitors.html", active="account", days=days, r=report)


@router.post("/api/out")
def partner_click(request: Request, at: str = ""):
    """Ortak baglantisina tiklandi (app.js sendBeacon); yonetici sayilmaz."""
    if not request.cookies.get("hl_me") and not _admin(request):
        partners.record(at, client_ip(request), request.headers.get("user-agent", ""))
    return PlainTextResponse("", status_code=204)


@router.get("/admin/partners")
def partners_page(request: Request, days: int = 7):
    gate = login_required(request)
    if gate:
        return gate
    if not _admin(request):
        return redirect("/account", "Admins only.", "error")
    days = days if days in (1, 7, 30, 90) else 7
    return render(request, "admin_partners.html", active="account", days=days, r=partners.report(days))


@router.get("/admin/search")
def search_page(request: Request, days: int = 28):
    """Search Console: aramalar, gosterim, tiklama, sira (servis hesabi baglaninca)."""
    from services import search_console
    gate = login_required(request)
    if gate:
        return gate
    if not _admin(request):
        return redirect("/account", "Admins only.", "error")
    days = days if days in (7, 28, 90) else 28
    return render(request, "admin_search.html", active="account", days=days, r=search_console.report(days),
                  site_url=config.SITE_URL.rstrip("/"), verified=bool(config.GOOGLE_SITE_VERIFICATION))


# ==================== INSTAGRAM ====================

def _ig_day(value):
    from datetime import date
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


@router.get("/ig/{day}/{name}.jpg")
def instagram_image(request: Request, day: str, name: str):
    """Gonderi gorseli: Instagram resmi bu adresten ceker. Gelecek gunler yalnizca yoneticiye."""
    from fastapi import HTTPException
    from fastapi.responses import Response
    from services import instagram
    d = _ig_day(day)
    slot, i = instagram.parse_name(name)
    if not d or slot not in instagram.SLOTS or i < 0 or (d > instagram.utc_today() and not _admin(request)):
        raise HTTPException(404)
    post = instagram.build(d, slot)
    if not post or i >= len(post["images"]):
        raise HTTPException(404)
    return Response(post["images"][i], media_type="image/jpeg", headers={"Cache-Control": "public, max-age=3600"})


@router.get("/ig/{day}/reel.mp4")
def instagram_reel(request: Request, day: str):
    """Gunun reel videosu (henuz yuklenmediyse 404)."""
    from fastapi import HTTPException
    from fastapi.responses import Response
    from services import ig_reels, instagram
    d = _ig_day(day)
    if not d or (d > instagram.utc_today() and not _admin(request)):
        raise HTTPException(404)
    reel = ig_reels.get(d)
    if not reel:
        raise HTTPException(404)
    return Response(reel["video"], media_type="video/mp4", headers={"Cache-Control": "public, max-age=3600"})


@router.get("/api/ig/status")
def instagram_status():
    """Bugunun hangi parcalari henuz yuklenmedi: reels.yml her tetikte once buna bakar, tamamsa cizmez."""
    from services import ig_reels, instagram
    day = instagram.utc_today()
    missing = [s for s in instagram.SLOTS if not instagram.has_render(day, s)]
    if not ig_reels.get(day):
        missing.append("reel")
    return {"day": day.isoformat(), "missing": missing}


@router.post("/api/ig/reel")
async def instagram_reel_upload(request: Request):
    """GitHub Actions'in urettigi reel'i al (gizli anahtarla)."""
    import base64
    from fastapi import HTTPException
    from services import ig_reels
    body = await request.json()
    if not _share_ok(request, request.headers.get("x-key", "")):
        raise HTTPException(404)
    d = _ig_day(body.get("day"))
    if not d or body.get("kind") not in ig_reels.BUILDERS:
        raise HTTPException(400, "bad day or kind")
    video = base64.b64decode(body.get("video") or "")
    if len(video) < 10000 or len(video) > 30_000_000:
        raise HTTPException(400, "bad video")
    ig_reels.store(d, body["kind"], str(body.get("caption") or "")[:2200], video)
    return {"ok": True, "bytes": len(video)}


@router.post("/api/ig/post")
async def instagram_post_upload(request: Request):
    """GitHub Actions'in Studio'da cizdigi gonderiyi al (gizli anahtarla): {day, slot, kind, title, caption, images[]}."""
    import base64
    from fastapi import HTTPException
    from services import instagram
    body = await request.json()
    if not _share_ok(request, request.headers.get("x-key", "")):
        raise HTTPException(404)
    d = _ig_day(body.get("day"))
    if not d or body.get("slot") not in instagram.SLOTS:
        raise HTTPException(400, "bad day or slot")
    try:
        images = [base64.b64decode(x) for x in body.get("images") or []]
    except (ValueError, TypeError):
        raise HTTPException(400, "bad images")
    if not 1 <= len(images) <= 10 or any(len(x) < 5000 or len(x) > 8_000_000 or x[:2] != b"\xff\xd8" for x in images):
        raise HTTPException(400, "bad images")
    instagram.store_render(d, body["slot"], str(body.get("kind") or "post")[:20], str(body.get("title") or "Post")[:120],
                           str(body.get("caption") or "")[:2200], images)
    return {"ok": True, "images": len(images)}


def _ig_page(request, notice=None, error=None):
    from datetime import timedelta
    from services import instagram
    today = instagram.utc_today()
    days = []
    for d in (today, today + timedelta(days=1)):
        slots = []
        for s in instagram.schedule_for(d):
            post = instagram.build(d, s["slot"]) if d == today else None
            slots.append(dict(s, post=post))
        days.append({"day": d, "slots": slots})
    acc = instagram.account()
    return render(request, "admin_instagram.html", active="account", days=days, acc=acc,
                  connected=bool(acc and not acc.get("error")), paused=instagram.paused(),
                  history=instagram.recent_log(20), notice=notice, error=error,
                  bio_link=f"{config.SITE_URL.rstrip('/')}/?ref=instagram")


@router.get("/admin/instagram")
def instagram_page(request: Request):
    gate = login_required(request)
    if gate:
        return gate
    if not _admin(request):
        return redirect("/account", "Admins only.", "error")
    return _ig_page(request)


@router.post("/admin/instagram")
def instagram_action(request: Request, action: str = Form(""), token: str = Form(""),
                     day: str = Form(""), slot: str = Form("")):
    from services import instagram
    if not _admin(request):
        return redirect("/account", "Admins only.", "error")
    if action == "connect":
        acc = instagram.connect(token)
        if acc.get("error"):
            return _ig_page(request, error=f"Instagram did not accept the token. {acc['error']}")
        return _ig_page(request, notice=f"Connected as @{acc.get('username')}. Posts go out on schedule.")
    if action in ("pause", "resume"):
        db.set_setting("ig_paused", "1" if action == "pause" else "0")
        return _ig_page(request, notice="Auto-posting paused." if action == "pause" else "Auto-posting is on.")
    if action == "post":
        d = _ig_day(day)
        if not d or slot not in instagram.SLOTS or d != instagram.utc_today():
            return _ig_page(request, error="Only today's posts can be sent by hand.")
        entry = instagram.run_slot(d, slot, manual=True)
        if entry and entry.get("status") == "posted":
            return _ig_page(request, notice="Posted." + (f" {entry['permalink']}" if entry.get("permalink") else ""))
        return _ig_page(request, error=f"Not posted: {(entry or {}).get('error') or (entry or {}).get('status')}")
    return _ig_page(request)


# ---------- Telefondan tek dokunusla paylasim ----------
# Instagram API baglamadan: sayfa gorselleri telefona indirir, dokununca aciklamayi panoya kopyalar ve
# telefonun paylas menusunu gorsellerle acar (Instagram secilir, aciklama yapistirilir). Gizli bagla
# (IG_SHARE_KEY) giris gerekmez; yonetici girisiyle de acilir.

def _share_ok(request, k):
    import hmac
    import os
    key = os.environ.get("IG_SHARE_KEY", "").strip()
    return bool(key and k and hmac.compare_digest(k.strip(), key)) or bool(_admin(request))


def _share_posts():
    import zlib
    from datetime import datetime, timedelta, timezone
    from services import ig_reels, instagram
    now = datetime.now(timezone.utc)
    today = now.date()
    # Dun gecenin maclari ~06:00 UTC'de biter; bugunun Studio gonderisi yuklendiyse hemen o, yoksa
    # 09:00 UTC'ye kadar bir onceki gunun gonderileri gosterilir
    ready = False
    if now.hour < 9:
        try:
            ready = bool(instagram.stored(today, "early") or ig_reels.get(today))
        except Exception:
            ready = False
    day = today if now.hour >= 9 or ready else today - timedelta(days=1)
    out = []
    for slot, when in (("early", "Best around 16:00 UTC (19:00 TR, 11:00 ET)"),
                       ("late", "Best around 22:00 UTC (01:00 TR, 17:00 ET)")):
        post = instagram.build(day, slot)
        entry = instagram.log(day, slot) or {}
        item = {"id": f"{day.isoformat()}-{slot}", "day": day.isoformat(), "slot": slot, "when": when,
                "done": entry.get("status") in ("posted", "shared"), "ready": bool(post), "video": None}
        if post:
            item.update(title=post["title"], caption=post["caption"],
                        images=[f"/ig/{day.isoformat()}/{instagram.image_name(slot, i)}.jpg?v={zlib.crc32(img) % 100000}"
                                for i, img in enumerate(post["images"])])
        else:
            item["title"] = "Post"
        out.append(item)
    reel = ig_reels.get(day)                          # GitHub Actions her gun ~10:30 UTC'de yukler
    entry = instagram.log(day, "reel") or {}
    item = {"id": f"{day.isoformat()}-reel", "day": day.isoformat(), "slot": "reel", "when": "Reel · any time, best in the US evening",
            "done": entry.get("status") == "shared", "ready": bool(reel), "images": [], "title": "Reel"}
    if reel:
        item.update(title=reel["title"].replace("Reel: ", "Reel · ").title(), caption=reel["caption"],
                    video=f"/ig/{day.isoformat()}/reel.mp4?v={zlib.crc32(reel['video']) % 100000}")
    out.append(item)
    return out


@router.get("/share/ig")
def ig_share_page(request: Request, k: str = ""):
    from fastapi import HTTPException
    if not _share_ok(request, k):
        raise HTTPException(404)
    return render(request, "ig_share.html", active="account", posts=_share_posts(), k=k)


@router.post("/share/ig/done")
def ig_share_done(request: Request, k: str = Form(""), day: str = Form(""), slot: str = Form("")):
    """Paylasildi olarak isaretle (API sonradan baglanirsa ayni gonderi ikinci kez gitmesin)."""
    from datetime import datetime, timezone
    from fastapi import HTTPException
    from services import instagram
    d = _ig_day(day)
    if not _share_ok(request, k) or not d or (slot not in instagram.SLOTS and slot != "reel"):
        raise HTTPException(404)
    cur = instagram.log(d, slot) or {}
    if cur.get("status") != "posted":
        instagram._save(d, slot, status="shared", at=datetime.now(timezone.utc).isoformat(), tries=cur.get("tries", 0))
    return {"ok": True}


# ==================== ABONELIKTEN CIKMA ====================

@router.get("/unsubscribe")
def unsubscribe_page(request: Request, e: str = "", t: str = ""):
    email = outreach.verify_unsubscribe(e, t)
    return render(request, "unsubscribe.html", email=email, e=e, t=t, done=False)


@router.post("/unsubscribe")
def unsubscribe(request: Request, e: str = "", t: str = ""):
    """
    Hem sayfadaki buton hem de e-posta istemcilerinin tek tikla cikma
    istegi (List-Unsubscribe-Post) buraya gelir.
    """
    email = outreach.verify_unsubscribe(e, t)
    if not email:
        return PlainTextResponse("Invalid link.", status_code=400)
    db.outreach_unsubscribe(email)
    return render(request, "unsubscribe.html", email=email, e=e, t=t, done=True)
