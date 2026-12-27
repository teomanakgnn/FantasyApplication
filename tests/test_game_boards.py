"""Oyun skor tablolari: gunluk GOAT quiz ve Six Degrees, Time Machine sayaci, Virtual GM kaydi.
Uretim veritabanina dokunmamak icin bellekte sahte bir veritabani kullanilir."""
import os

os.environ.setdefault("SKIP_WARMUP", "1")

import pytest
from fastapi.testclient import TestClient

from services import game_boards as gb
from services import history_games as hg
from web.app import app

HEAD = {"Origin": "http://testserver"}


class FakeDB:
    available = True

    def __init__(self):
        self.rows, self.tm = [], {}

    def add_game_score(self, game, day, user_id, owner, score, detail=None, player=None):
        if player and any(r["game"] == game and r["day"] == day and r["player"] == player for r in self.rows):
            return False
        self.rows.append({"game": game, "day": day, "owner": owner, "score": float(score), "detail": detail or {},
                          "player": player, "created_at": len(self.rows)})
        return True

    def _of(self, game, day=None):
        return [r for r in self.rows if r["game"] == game and (day is None or r["day"] == day)]

    def game_top(self, game, day=None, limit=5, since_days=None):
        return sorted(self._of(game, day), key=lambda r: (-r["score"], r["created_at"]))[:limit]

    def game_rank(self, game, day, score):
        rows = self._of(game, day)
        return 1 + sum(1 for r in rows if r["score"] > score), len(rows)

    def game_stats(self, game, day):
        rows = self._of(game, day)
        return {"n": len(rows), "avg": sum(r["score"] for r in rows) / len(rows) if rows else None,
                "best": max((r["score"] for r in rows), default=None)}

    def game_alltime(self, game):
        rows = self._of(game)
        return {"n": len(rows), "players": len({r["player"] or r["owner"] for r in rows}), "days": len({r["day"] for r in rows})}

    def game_count_where(self, game, field, value):
        return sum(1 for r in self._of(game) if r["detail"].get(field) == value)

    def game_avg(self, game, day, field):
        rows = self._of(game, day)
        return sum(r["detail"][field] for r in rows) / len(rows) if rows else None

    def game_mine(self, game, day, player):
        return next((r for r in self._of(game, day) if r["player"] == player), None)

    def game_details(self, game, since_days=7, limit=2000):
        return [r["detail"] for r in self._of(game)]

    def game_count(self, game, since_days=None):
        return len(self._of(game))

    def _run(self, sql, args=None, fetch=None):
        rows = self._of(args[0], args[1])
        dist = {}
        for r in rows:
            dist[r["detail"]["steps"]] = dist.get(r["detail"]["steps"], 0) + 1
        return [{"steps": k, "n": v} for k, v in sorted(dist.items())]

    def tm_record(self, a, b, a_won):
        r = self.tm.setdefault((a, b), {"runs": 0, "a_wins": 0})
        r["runs"] += 1
        r["a_wins"] += 1 if a_won else 0
        return dict(r)

    def tm_get(self, a, b):
        return self.tm.get((a, b))

    def tm_top(self, limit=10):
        return [{"a": a, "b": b, **v} for (a, b), v in sorted(self.tm.items(), key=lambda kv: -kv[1]["runs"])][:limit]

    def tm_total(self):
        return sum(v["runs"] for v in self.tm.values())


@pytest.fixture()
def fake(monkeypatch):
    import services.database as dbmod
    db = FakeDB()
    monkeypatch.setattr(dbmod, "db", db)
    gb._recent.clear()
    from web.routes import history_games
    history_games._QUIZ_RUNS.clear()
    return db


def test_daily_quiz_runs_on_server_and_counts_once(fake):
    c = TestClient(app)
    start = c.post("/api/goat-quiz/daily/start", headers=HEAD).json()
    assert not start["played"] and len(start["questions"]) == 15
    assert all("a" not in q for q in start["questions"])            # cevaplar tarayiciya gitmez
    quiz = hg.quiz(gb.daily_seed())
    for q in quiz["questions"][:3]:
        r = c.post("/api/goat-quiz/daily/answer", json={"a": q["a"]}, headers=HEAD).json()
        assert r["correct"]
    wrong = next(o for o in quiz["questions"][3]["o"] if o != quiz["questions"][3]["a"])
    r = c.post("/api/goat-quiz/daily/answer", json={"a": wrong}, headers=HEAD).json()
    assert not r["correct"] and r["done"] and r["board"]["mine"]["correct"] == 3
    again = c.post("/api/goat-quiz/daily/start", headers=HEAD).json()
    assert again["played"]                                          # gunde bir kez
    assert len(fake.rows) == 1


def test_daily_quiz_skip_joker_once(fake):
    c = TestClient(app)
    c.post("/api/goat-quiz/daily/start", headers=HEAD)
    quiz = hg.quiz(gb.daily_seed())
    sk = c.post("/api/goat-quiz/daily/joker", json={"kind": "skip"}, headers=HEAD).json()
    assert sk["q"] == quiz["spare"][0]["q"]
    assert c.post("/api/goat-quiz/daily/joker", json={"kind": "skip"}, headers=HEAD).status_code == 409
    r = c.post("/api/goat-quiz/daily/answer", json={"a": quiz["spare"][0]["a"]}, headers=HEAD).json()
    assert r["correct"]


def test_six_degrees_daily_validates_chain(fake):
    c = TestClient(app)
    d = c.get("/api/six-degrees/daily").json()
    path = hg.path(d["a"]["id"], d["b"]["id"])
    bad = c.post("/api/six-degrees/daily", json={"chain": [d["a"]["id"], d["b"]["id"]], "secs": 5}, headers=HEAD)
    assert bad.status_code == 422
    ok = c.post("/api/six-degrees/daily", json={"chain": [s["player"]["id"] for s in path], "secs": 42}, headers=HEAD).json()
    assert ok["added"] and ok["rank"] == 1 and ok["mine"]["steps"] == len(path) - 1
    assert ok["board"]["dist"][0]["n"] == 1


def test_time_machine_counts_matchups(fake):
    c = TestClient(app)
    r = c.post("/api/time-machine/run", json={"a": "bulls-1996", "b": "warriors-2017", "winner": "bulls-1996"}, headers=HEAD).json()
    assert r["runs"] == 1 and r["share"] == 1.0
    assert c.post("/api/time-machine/run", json={"a": "nope-1", "b": "warriors-2017", "winner": "nope-1"},
                  headers=HEAD).status_code == 400
    page = c.get("/time-machine").text
    assert "Most-run matchups" in page and "1 run" in page


def test_virtual_gm_records_moves_and_board(fake, monkeypatch):
    from services import virtual_gm as vg
    from web.routes import virtual_gm as route
    res = {"team": "LAL", "nick": "Lakers", "before": {"title": 0.08}, "after": {"title": 0.2}, "sample": {}, "roster": [],
           "partners": [], "strength": {}, "record": {}}
    monkeypatch.setattr(vg, "evaluate", lambda team, trades: (None, {**res, "before": dict(res["before"]), "after": dict(res["after"])}))
    monkeypatch.setattr(vg, "rosters", lambda: {"MIA": [{"id": "9", "name": "Star Guy"}], "LAL": [{"id": "1", "name": "Bench Guy"}]})
    c = TestClient(app)
    r = c.post("/api/virtual-gm/evaluate", json={"team": "LAL", "trades": [{"partner": "MIA", "give": ["1"], "get": ["9"]}]}, headers=HEAD)
    assert r.status_code == 200
    assert fake.rows[0]["score"] == 12.0 and fake.rows[0]["detail"]["trades"][0]["get"] == ["Star Guy"]
    b = route.gm_board()
    assert b["moves"][0]["gain"] == 12.0 and b["wanted"][0] == ("Star Guy", 1)
    page = c.get("/virtual-gm")                     # kayitli hamleyle sayfa da acilmali (t.get hatasi)
    assert page.status_code == 200 and "Got <b>Star Guy</b> from the Heat for Bench Guy" in page.text


def test_quiz_average_uses_correct_answers(fake):
    fake.add_game_score(gb.QUIZ, gb.day(), None, "Guest", gb.quiz_score(4, 30), {"correct": 4, "secs": 30}, "p1")
    fake.add_game_score(gb.QUIZ, gb.day(), None, "Guest", gb.quiz_score(10, 90), {"correct": 10, "secs": 90}, "p2")
    b = TestClient(app).get("/api/goat-quiz/board").json()
    assert b["avg"] == 7.0 and b["top"][0]["correct"] == 10


def test_star_pairs_are_famous():
    d = hg.degrees()["players"]
    for pid in hg._stars():
        p = d[pid]
        assert p.get("as", 0) >= 3 or p.get("c", 0) >= 17000
    names = {d[pid]["n"] for pid in hg._stars()}
    assert {"Larry Bird", "Magic Johnson", "Michael Jordan", "LeBron James"} <= names


def test_today_strip_lists_daily_games_first():
    page = TestClient(app).get("/injuries").text
    strip = page.split('class="today"', 1)[1].split("</nav>", 1)[0]
    for path in ("/daily", "/grid", "/goat-quiz", "/six-degrees", "/stat-match", "/starting-five", "/pyramid", "/82-0"):
        assert f'href="{path}"' in strip
    nav = page.split('class="nav"', 1)[1]
    assert nav.index('data-group="daily"') < nav.index('data-group="nba"')
