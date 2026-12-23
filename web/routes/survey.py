"""Uye memnuniyet anketi: uyeye ozel link ile form ve yonetici sayfasi."""
from fastapi import APIRouter, Request

import config
from services import mailer, survey
from services.database import db
from web.core import current_user, login_required, redirect, render

router = APIRouter()


def _who(request, u, t):
    """Linkteki imzali uye ya da giris yapmis uye. (user_id, link_param) doner."""
    if u and t and survey.verify(u, t):
        return int(u)
    user = current_user(request)
    return int(user["id"]) if user else None


def _lang(request, l, user_id):
    if l in survey.LANGS:
        return l
    user = current_user(request)
    if user and user.get("lang") in survey.LANGS:
        return user["lang"]
    return survey.pick_lang(request.headers.get("accept-language")) or "en"


def _page(request, uid, lang, u, t, **ctx):
    prev = db.survey_get(uid) if uid else None
    return render(request, "survey.html", lang=lang, tx=survey.texts(lang), langs=survey.LANG_NAMES,
                  uid=uid, u=u, t=t, freq=survey.FREQ, features=survey.FEATURES, want=survey.WANT,
                  prev=ctx.pop("prev", prev), **ctx)


@router.get("/survey")
def survey_page(request: Request, u: str = "", t: str = "", l: str = ""):
    uid = _who(request, u, t)
    lang = _lang(request, l, uid)
    if not uid:
        return _page(request, None, lang, u, t, status_code=403 if u else 200)
    return _page(request, uid, lang, u, t)


@router.post("/survey")
async def survey_submit(request: Request, u: str = "", t: str = "", l: str = ""):
    uid = _who(request, u, t)
    lang = _lang(request, l, uid)
    if not uid:
        return _page(request, None, lang, u, t, status_code=403)
    form = await request.form()
    data, missing = survey.clean_answers(form)
    if missing:
        draft = dict(data, features=",".join(data["features"]), want=",".join(data["want"]))
        return _page(request, uid, lang, u, t, error=survey.texts(lang)["need"], prev=draft, status_code=400)
    db.survey_save(uid, lang, data)
    return _page(request, uid, lang, u, t, done=True)


# ==================== YONETICI ====================

def _admin(request):
    user = current_user(request)
    return user if user and user.get("username") in config.ADMIN_USERNAMES else None


def _admin_page(request, **ctx):
    rows = db.survey_rows()
    plang = ctx.pop("preview_lang_val", "en")
    return render(request, "admin_survey.html", active="account", ov=db.survey_overview(),
                  s=survey.summary(rows), rows=rows, tx=survey.texts("en"), langs=survey.LANG_NAMES,
                  launched=db.setting("survey_active") == "1", paused=db.setting("survey_paused") == "1",
                  quota=survey.quota_left(), cap=survey.DAILY_CAP, mail_ready=mailer.enabled(),
                  send_hour=survey.SEND_HOUR_UTC, remind_from=survey.REMIND_FROM.strftime("%b %d").replace(" 0", " "), preview_lang=ctx.pop("preview_lang", "en"),
                  preview=survey.render_email({"id": 0, "username": "Jordan", "email": "jordan@example.com"},
                                              plang), **ctx)


@router.get("/admin/survey")
def admin_survey(request: Request, lang: str = "en"):
    gate = login_required(request)
    if gate:
        return gate
    if not _admin(request):
        return redirect("/account", "Admins only.", "error")
    lang = lang if lang in survey.LANGS else "en"
    return _admin_page(request, preview_lang=lang, preview_lang_val=lang)


@router.post("/admin/survey")
async def admin_survey_action(request: Request):
    admin = _admin(request)
    if not admin:
        return redirect("/account", "Admins only.", "error")
    form = await request.form()
    action = form.get("action")
    lang = form.get("lang") if form.get("lang") in survey.LANGS else "en"
    notice = error = None
    if action == "pause":
        db.set_setting("survey_paused", "1")
        notice = "Sending is paused."
    elif action == "resume":
        db.set_setting("survey_paused", "0")
        notice = "Sending is back on."
    elif action == "test":
        m = survey.message(dict(admin, email=admin["email"]), lang)
        ok, err = mailer.send_batch([m])
        notice, error = ("Test sent to " + admin["email"] + ".", None) if ok else (None, err or "Send failed.")
    elif action == "launch":
        n = survey.launch()
        left = db.survey_overview()
        rest = left["total"] - left["sent"]
        notice = (f"Sent to {n} members." if n else "Nothing sent today (the daily limit is used up).") + (
            f" {rest} more will get it automatically over the next days (daily email limit)." if rest > 0 else
            " Everyone has it now.")
    return _admin_page(request, notice=notice, error=error, preview_lang=lang, preview_lang_val=lang)
