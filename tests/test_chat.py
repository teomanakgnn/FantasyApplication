"""Site sohbeti: mesaj, link engeli, oyun odasi daveti. Veritabanina yazilmaz (saklama taklit edilir)."""
import os

os.environ.setdefault("SKIP_WARMUP", "1")

import pytest
from fastapi.testclient import TestClient

from web.app import app
from web.routes import chat

HEAD = {"Origin": "http://testserver"}


@pytest.fixture(autouse=True)
def no_db(monkeypatch):
    saved = []
    monkeypatch.setattr(chat.db, "add_chat_message", lambda item: saved.append(item))
    monkeypatch.setattr(chat.db, "recent_chat", lambda limit=80: [])
    monkeypatch.setattr(chat.db, "delete_chat_messages", lambda ids: None)
    monkeypatch.setattr(chat, "_items", [])
    monkeypatch.setattr(chat, "_loaded", True)
    monkeypatch.setattr(chat, "_last", {})
    return saved


def test_chat_message_roundtrip(no_db):
    c = TestClient(app)
    with c.websocket_connect("/ws/chat", headers=HEAD) as ws:
        assert ws.receive_json()["t"] == "history"
        ws.send_json({"t": "hello", "cid": "testcid123", "name": "Tester"})
        assert ws.receive_json()["t"] == "online"
        ws.send_json({"t": "msg", "text": "hello   there", "name": "Tester"})
        m = ws.receive_json()
        assert m["t"] == "msg" and m["item"]["text"] == "hello there" and m["item"]["name"] == "Tester"
        assert "cid" not in m["item"]
        ws.send_json({"t": "msg", "text": "visit https://spam.example", "name": "Tester"})
        assert ws.receive_json()["t"] == "error"
    assert len(no_db) == 1
    assert c.get("/api/chat/latest").json()["id"] == no_db[0]["id"]


def test_chat_needs_a_name():
    with TestClient(app).websocket_connect("/ws/chat", headers=HEAD) as ws:
        ws.receive_json()
        ws.send_json({"t": "hello", "cid": "testcid456", "name": ""})
        ws.receive_json()
        ws.send_json({"t": "msg", "text": "hi"})
        assert ws.receive_json()["t"] == "error"


def test_invite_only_for_open_rooms():
    c = TestClient(app)
    r = c.post("/api/chat/invite", json={"game": "grid", "code": "nosuchroom", "cid": "testcid789", "name": "Tester"})
    assert r.status_code == 400
    code = c.post("/api/grid/room", headers=HEAD).json()["code"]
    r = c.post("/api/chat/invite", json={"game": "grid", "code": code, "cid": "testcid789", "name": "Tester"})
    assert r.status_code == 200 and r.json()["ok"]
    with c.websocket_connect("/ws/chat", headers=HEAD) as ws:
        hist = ws.receive_json()["items"]
        inv = [x for x in hist if x.get("kind") == "invite"]
        assert inv and inv[0]["url"] == f"/grid/room/{code}" and inv[0]["open"] is True


def test_chat_panel_on_pages():
    page = TestClient(app).get("/injuries").text
    assert 'id="chat-panel"' in page and "/static/js/chat.js" in page and "data-chat-open" in page
