"""3x3 Grid havuzu: 1985-86'dan bu yana oynayan herkes cevap olabilir, ama grid kurulumu yalnizca taninanlari sayar."""
from services import grid


def _p(name):
    return [p for p in grid.data()["players"].values() if p["n"] == name]


def test_legends_and_role_players_are_answers():
    for name in ("Larry Bird", "Kareem Abdul-Jabbar", "Kevin McHale", "Julius Erving", "Muggsy Bogues", "Boban Marjanovic"):
        assert _p(name), name
    bird = _p("Larry Bird")[0]
    cats = grid.categories()
    boston = next(k for k, c in cats.items() if c["label"] == "Boston Celtics")
    for key in (boston, "champ", "as5", "mvp", "fmvp", "roy", "c20", "c8r", "c6a"):
        assert cats[key]["test"](bird), key
    assert not cats["smoy"]["test"](bird)


def test_boards_need_well_known_answers():
    """Az bilinenler ("x") cevap sayisina girer ama karenin kurulmasina yetmez."""
    cats = grid.categories()
    for n in range(12):
        g = grid.build(f"p-test{n}")
        for ri, r in enumerate(g["rows"]):
            for ci, c in enumerate(g["cols"]):
                fit = [p for p in grid.data()["players"].values() if cats[r]["test"](p) and cats[c]["test"](p)]
                assert g["counts"][ri][ci] == len(fit)
                assert sum(grid._well_known(p, r, c) for p in fit) >= grid.MIN_ANSWERS


def test_original_charlotte_hornets_count_as_charlotte():
    test = grid.categories()["t30"]["test"]
    for name in ("Alonzo Mourning", "Glen Rice", "Dell Curry", "Muggsy Bogues", "Larry Johnson"):
        assert test(_p(name)[0]), name


def test_search_finds_common_names():
    names = {n for p in grid.player_list() for n in (p["name"], p.get("alt"))}
    assert {"Muggsy Bogues", "Larry Johnson", "Penny Hardaway", "Ron Artest", "Hot Rod Williams"} <= names


def test_stats_are_plausible():
    for p in grid.data()["players"].values():
        c = p["c"]
        assert 0 <= c.get("gp", 0) <= 1700 and c.get("pts", 0) < 35 and c.get("reb", 0) < 25 and c.get("ast", 0) < 13, p["n"]
        assert p["t"], p["n"]
