"""Pyramid: ilk bakis cevabi acmaz, son kilit acar."""
from fastapi.testclient import TestClient

from services import pyramid
from web.app import app


def test_first_look_hides_answer():
    puzzle = pyramid.build("p-test-1")
    if not puzzle:
        return
    order = [p["id"] for p in puzzle["players"]]
    c = TestClient(app)
    first = c.post("/api/pyramid/check", json={"seed": "p-test-1", "order": order, "final": False}).json()
    assert set(first) == {"marks", "score"} and len(first["marks"]) == pyramid.N
    final = c.post("/api/pyramid/check", json={"seed": "p-test-1", "order": order}).json()
    assert "answer" in final and final["score"] == first["score"]
