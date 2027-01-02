"""
Site sohbeti: herkese acik tek oda. Hesap gerekmez (oyun odalari gibi ad + tarayicidaki rastgele
kimlik); giris yapmissa kullanici adi kullanilir. Oyun odasi kuran kisi odayi sohbete "davet"
olarak gonderebilir; isteyen karttaki dugmeyle katilir. Davet karti oda dolunca / bitince kapanir.

  WS   /ws/chat              hello, msg, del (yonetici), mute (yonetici)
  GET  /api/chat/latest      son mesaj kimligi (okunmamis rozeti icin, baglanti acmadan) ve sitede su an kac kisi var
                             (?c=tarayici kimligi; her acik sekme dakikada bir sorar, uye olmayanlar dahil)
  POST /api/chat/invite      oda davetini sohbete gonder

Mesajlar bellekte (tek makine) ve veritabaninda (yeniden baslatmada son mesajlar geri gelir).
Baglanti yalnizca sohbet paneli acikken kurulur.
"""
import asyncio
import json
import re
import secrets
import time

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

import config
from services.database import db
from web.core import current_user, is_admin, is_pro

router = APIRouter()
HISTORY = 80
MAX_LEN = 280
MSG_GAP = 1.5            # ayni kisiden iki mesaj arasi en az (sn)
BURST = (6, 30)          # 30 sn'de en fazla 6 mesaj
INVITE_GAP = 20
_items = []              # son mesajlar
_loaded = False
_conns = {}              # conn_id -> {"ws", "cid", "name", "admin"}
_muted = set()
_last = {}               # cid -> [zamanlar]
_seen = {}               # cid -> son nabiz (sitede acik sekme)
LIVE_WINDOW = 150        # sn: bu sure icinde nabzi gelen tarayici "su an sitede"
CID_RE = re.compile(r"^[a-z0-9]{8,40}$")
URL_RE = re.compile(r"(https?://|www\.)\S+", re.I)
BAD = re.compile(r"\b(n[i1]gg(a|er)|f[a@]gg?ot|retard)\w*", re.I)

GAMES = {
    "auction": ("NBA Auction", "Outbid each other for an NBA starting five"),
    "auction-party": ("NBA Auction party", "Up to 8 players bid for a starting five"),
    "82-0": ("82-0 Challenge", "Same spins for everyone, best lineup wins"),
    "grid": ("3x3 Grid", "Tic-tac-toe with NBA players"),
}


def _clean_name(raw):
    name = re.sub(r"[^\w .\-]", "", str(raw or ""), flags=re.UNICODE).strip()[:20]
    return name if len(name) >= 2 else None


def _load():
    global _loaded, _items
    if _loaded:
        return
    _loaded = True
    try:
        _items = db.recent_chat(HISTORY) or []
    except Exception as exc:          # veritabani yoksa yalnizca bellek
        print("chat history load failed:", exc)
        _items = []


def _room_state(game, code):
    """Davet edilen oda hala katilinabilir mi: (var_mi, acik_mi)."""
    if not re.match(r"^[A-Za-z0-9]{6,12}$", code or ""):
        return False, False
    try:
        if game in ("auction", "auction-party"):
            from web.routes import auction
            r = auction._rooms.get(code)
            if not r or r.get("life") or r.get("solo"):
                return False, False
            if r.get("party"):
                return True, r.get("phase") == "waiting" and len(r.get("names") or []) < 8
            return True, not (r.get("names") or [None, None])[1]
        if game == "82-0":
            from web.routes import ez_room
            r = ez_room._rooms.get(code)
            return (True, len(r["seats"]) < ez_room.MAX_PLAYERS) if r else (False, False)
        if game == "grid":
            from web.routes import grid
            r = grid._rooms.get(code)
            return (True, any(v is None for v in r["seats"].values()) and not r.get("result")) if r else (False, False)
    except Exception as exc:
        print("chat room check failed:", exc)
    return False, False


def _url(game, code):
    return {"auction": f"/auction/room/{code}", "auction-party": f"/auction/room/{code}", "82-0": f"/82-0/room/{code}",
            "grid": f"/grid/room/{code}"}[game]


def _public(item):
    """Gonderilecek bicim: davetlerde odanin su anki durumu."""
    out = {k: v for k, v in item.items() if k != "cid"}
    if item.get("kind") == "invite":
        alive, open_ = _room_state(item["game"], item["code"])
        out["open"] = alive and open_
    return out


def _add(item):
    item["id"] = secrets.token_hex(6)
    item["ts"] = int(time.time())
    _items.append(item)
    del _items[:-HISTORY]
    try:
        db.add_chat_message(item)
    except Exception as exc:
        print("chat save failed:", exc)
    return item


async def _broadcast(payload):
    dead = []
    for cid, c in list(_conns.items()):
        try:
            await c["ws"].send_text(json.dumps(payload))
        except Exception:
            dead.append(cid)
    for cid in dead:
        _conns.pop(cid, None)


def _site_online(now=None):
    """Sitede su an acik sekmesi olan farkli tarayicilar (sohbettekiler dahil)."""
    now = now or time.time()
    for k in [k for k, t in _seen.items() if now - t > LIVE_WINDOW]:
        _seen.pop(k, None)
    return len(set(_seen) | {c["cid"] for c in _conns.values()})


async def _online():
    await _broadcast({"t": "online", "n": len({c["cid"] for c in _conns.values()}), "site": _site_online()})


def _limited(cid, gap=MSG_GAP):
    now = time.time()
    hist = [t for t in _last.get(cid, []) if now - t < BURST[1]]
    if (hist and now - hist[-1] < gap) or len(hist) >= BURST[0]:
        return True
    hist.append(now)
    _last[cid] = hist
    return False


@router.get("/api/chat/latest")
def chat_latest(request: Request, c: str = ""):
    _load()
    from services.visits import is_bot
    if CID_RE.match(c or "") and not is_bot(request.headers.get("user-agent", "")):
        if c not in _seen and len(_seen) > 20000:          # asiri yuk korumasi
            _site_online()
        _seen[c] = time.time()
    return {"id": _items[-1]["id"] if _items else "", "ts": _items[-1]["ts"] if _items else 0,
            "online": _site_online(), "chat": len({x["cid"] for x in _conns.values()})}


@router.post("/api/chat/invite")
async def chat_invite(request: Request):
    _load()
    try:
        b = await request.json()
    except Exception:
        b = {}
    game, code = str(b.get("game") or ""), str(b.get("code") or "")
    cid = str(b.get("cid") or "")[:40]
    user = current_user(request)
    name = (user or {}).get("username") or _clean_name(b.get("name"))
    if game not in GAMES or len(cid) < 8 or not name:
        return JSONResponse({"error": "Pick a name first."}, status_code=400)
    if cid in _muted:
        return JSONResponse({"error": "You can't post in the chat right now."}, status_code=403)
    alive, open_ = _room_state(game, code)
    if not alive or not open_:
        return JSONResponse({"error": "This room isn't open to new players."}, status_code=400)
    if any(x.get("kind") == "invite" and x.get("code") == code and time.time() - x["ts"] < 600 for x in _items):
        return {"ok": True, "dup": True}
    if _limited(cid + ":inv", INVITE_GAP):
        return JSONResponse({"error": "Wait a few seconds before sending another invite."}, status_code=429)
    title, sub = GAMES[game]
    item = _add({"kind": "invite", "name": name, "cid": cid, "game": game, "code": code, "url": _url(game, code), "title": title, "sub": sub})
    await _broadcast({"t": "msg", "item": _public(item)})
    return {"ok": True}


@router.websocket("/ws/chat")
async def chat_ws(ws: WebSocket):
    origin = ws.headers.get("origin") or ""
    if config.PRODUCTION and origin and origin.rstrip("/") != config.SITE_URL.rstrip("/"):
        await ws.close(code=4403)
        return
    _load()
    await ws.accept()
    conn_id = secrets.token_hex(6)
    user = None
    try:
        token = ws.cookies.get("hl_session")
        if token:
            from web.core import _cached_user
            user = _cached_user(token)
    except Exception:
        user = None
    admin = is_admin(user)
    await ws.send_text(json.dumps({"t": "history", "items": [_public(x) for x in _items], "admin": admin,
                                   "me": (user or {}).get("username") or ""}))
    conn = None
    try:
        while True:
            raw = await ws.receive_text()
            if len(raw) > 2000:
                continue
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            t = msg.get("t")
            if t == "hello":
                cid = str(msg.get("cid") or "")[:40]
                name = (user or {}).get("username") or _clean_name(msg.get("name"))
                if len(cid) < 8:
                    continue
                conn = {"ws": ws, "cid": cid, "name": name, "admin": admin}
                _conns[conn_id] = conn
                await _online()
            elif t == "msg" and conn:
                name = (user or {}).get("username") or _clean_name(msg.get("name")) or conn.get("name")
                text = re.sub(r"\s+", " ", str(msg.get("text") or "")).strip()[:MAX_LEN]
                if not text or not name:
                    if not name:
                        await ws.send_text(json.dumps({"t": "error", "text": "Pick a name (2+ letters)."}))
                    continue
                conn["name"] = name
                if conn["cid"] in _muted:
                    await ws.send_text(json.dumps({"t": "error", "text": "You can't post in the chat right now."}))
                    continue
                if _limited(conn["cid"]):
                    await ws.send_text(json.dumps({"t": "error", "text": "Slow down a little."}))
                    continue
                if URL_RE.search(text) and not admin:
                    await ws.send_text(json.dumps({"t": "error", "text": "Links aren't allowed. Use the game invite button to share a room."}))
                    continue
                if BAD.search(text):
                    await ws.send_text(json.dumps({"t": "error", "text": "Keep it friendly."}))
                    continue
                item = _add({"kind": "text", "name": name, "cid": conn["cid"], "text": text, "admin": admin, "pro": is_pro(user)})
                await _broadcast({"t": "msg", "item": _public(item)})
            elif t in ("del", "mute") and admin:
                mid = str(msg.get("id") or "")
                target = next((x for x in _items if x["id"] == mid), None)
                if not target:
                    continue
                if t == "mute" and target.get("cid"):
                    _muted.add(target["cid"])
                gone = [x["id"] for x in _items if x["id"] == mid or (t == "mute" and x.get("cid") == target.get("cid"))]
                _items[:] = [x for x in _items if x["id"] not in gone]
                try:
                    db.delete_chat_messages(gone)
                except Exception as exc:
                    print("chat delete failed:", exc)
                await _broadcast({"t": "del", "ids": gone})
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        print("chat ws error:", exc)
    finally:
        _conns.pop(conn_id, None)
        try:
            await _online()
        except Exception:
            pass
        await asyncio.sleep(0)
