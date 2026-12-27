"""Career surum 2 (miras puani): sunucu dogrulamasi ve kalemler."""
from services import career_board as CB


def _season(age, team, role, po, aw=(), gp=78, pts=24.0):
    return {"gp": gp, "pts": pts, "age": age, "aw": list(aw), "role": role, "team": team, "po": po}


def _body(seasons, **kw):
    b = {"id": "abcdefghij1234567890", "name": "Test Player", "pos": "SG", "arch": "scorer", "gold": 0,
         "earnings": 300.0, "seasons": seasons, "v": 2, "fame_peak": 60, "clutch": 1, "goal": "as5"}
    b.update(kw)
    return b


def test_legacy_parts_and_ring_value_by_role():
    seasons = [_season(20 + i, "BOS", "star" if i > 3 else "starter", 5 if i in (5, 7) else 2,
                       aw=(["as"] if i > 2 else []) + (["ring"] if i in (5, 7) else [])) for i in range(9)]
    row, err = CB.validate(_body(seasons))
    assert err is None and row["ver"] == 2
    p = row["parts"]
    assert p["rings"] == 12.0                       # iki yuzuk, ikisi de yildizken
    assert p["loyalty"] == 4.0                      # 9 sezon ayni takim
    assert p["fame"] == 6.0 and p["money"] == 2.0 and p["clutch"] == 2.0
    assert p["goal"] == 5.0                         # 6 All-Star >= 5
    assert abs(row["score"] - sum(p.values())) < 0.01
    bench = [dict(s, role="bench") for s in seasons]
    row2, _ = CB.validate(_body(bench))
    assert row2["parts"]["rings"] == 3.0            # yedekken kazanilan yuzuk daha az deger


def test_v2_rejects_inconsistent_careers():
    ring_no_final = [_season(20, "BOS", "star", 3, aw=["ring"])]
    assert CB.validate(_body(ring_no_final))[1]
    too_clutch = [_season(20, "BOS", "star", 1)]
    assert CB.validate(_body(too_clutch, clutch=1))[1]          # ikinci tura cikmadan son saniye basketi yok
    assert CB.validate(_body([_season(20, "bos", "star", 1)], clutch=0))[1]
    assert CB.validate(_body([_season(20, "BOS", "captain", 1)], clutch=0))[1]
    assert CB.validate(_body([_season(20, "BOS", "star", 1)], clutch=0, earnings=900))[1]


def test_old_clients_still_score_the_old_way():
    body = _body([_season(20, "BOS", "star", 1)], clutch=0)
    for k in ("v", "fame_peak", "clutch", "goal"):
        body.pop(k)
    row, err = CB.validate(body)
    assert err is None and row["ver"] == 1 and "parts" not in row
