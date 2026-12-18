"""Gunun hikayesi: /nba/story ve /nba/story/{tarih}."""
from datetime import date, timedelta

from fastapi import APIRouter, Request
from fastapi.exceptions import HTTPException

from services import daily_story as ds
from services.nba_pages import game_slug, today_et
from web.core import render

router = APIRouter()


def _page(request, story, archive, canonical):
    for g in (story or {}).get("games", []):
        g["path"] = f"/nba/game/{g['id']}"
    return render(request, "nba_story.html", active="story", story=story, archive=archive, canonical=canonical)


@router.get("/nba/story")
def story_latest(request: Request):
    archive = ds.latest(14)
    story = archive[0] if archive else None
    if not story:
        # Henuz kayitli hikaye yok: dunun maclarindan sablonla (kaydetmeden)
        try:
            day = today_et() - timedelta(days=1)
            f = ds.facts(day, wait=3)
            if f:
                story = ds._template(f)
                story.update(day=day.isoformat(), date=f["date"], scorigami=f.get("scorigami") or [],
                             games=[{"id": g["id"], "away": g["away"], "home": g["home"], "away_pts": g["away_pts"],
                                     "home_pts": g["home_pts"], "watch": g["watch_rating"]} for g in f["games"]])
        except Exception as exc:
            print(f"story fallback failed: {exc}")
    return _page(request, story, archive[1:], "/nba/story")


@router.get("/nba/story/{day}")
def story_day(request: Request, day: str):
    try:
        d = date.fromisoformat(day)
    except ValueError:
        raise HTTPException(404)
    story = ds.get(d)
    if not story:
        raise HTTPException(404)
    archive = [s for s in ds.latest(14) if s["day"] != story["day"]]
    return _page(request, story, archive, f"/nba/story/{d.isoformat()}")
