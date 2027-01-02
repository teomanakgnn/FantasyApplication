"""
Gecmis gunlerin bulmacalari (/archive): Mystery Player, 3x3 Grid, Starting Five, Pyramid.

Yeni veri tutulmaz: Mystery Player'in her gunu zaten daily_player tablosunda, digerleri gunun
tarihinden yeniden kurulur. Dunku bulmaca her uyeye acik, daha eskisi Pro. Arsiv oyunu seriye,
istatistige ve gunluk tabloya yazilmaz.
"""
from datetime import timedelta

from services import daily_player, grid, pyramid, starting_five

GAMES = {
    "daily": {"title": "Mystery Player", "path": "/daily", "mod": daily_player, "blurb": "Guess the player in 8 tries"},
    "grid": {"title": "3x3 Grid", "path": "/grid", "mod": grid, "blurb": "Nine squares, nine players"},
    "starting5": {"title": "Starting Five", "path": "/starting-five", "mod": starting_five, "blurb": "Name a famous game's starters"},
    "pyramid": {"title": "Pyramid", "path": "/pyramid", "mod": pyramid, "blurb": "Rank ten players by one stat"},
}


def latest(game):
    """Arsivdeki en yeni numara: dunku bulmaca."""
    return GAMES[game]["mod"].puzzle_number() - 1


def day_of(game, n):
    """Bulmaca numarasinin gunu; bugun, gelecek ya da gecersizse None."""
    if game not in GAMES or not 1 <= n <= latest(game):
        return None
    return GAMES[game]["mod"].LAUNCH + timedelta(days=n - 1)


def is_open(game, n, pro):
    return bool(pro) or n == latest(game)


def total():
    return sum(latest(g) for g in GAMES)


def listing(pro):
    out = []
    for key, g in GAMES.items():
        top = latest(key)
        out.append({"key": key, "title": g["title"], "blurb": g["blurb"],
                    "items": [{"n": n, "day": day_of(key, n), "open": is_open(key, n, pro)} for n in range(top, 0, -1)]})
    return out
