"""Plan metinleri: neyin ucretsiz, neyin Pro oldugu tek yerde."""
from services.database import FREE_WATCHLIST_LIMIT

PRO_PRICE = "$1 a month"
UPGRADE_NOTE = "You can get Pro free by inviting a friend."

PRO_FEATURES = [
    ("Every past puzzle", "Play any earlier Mystery Player, 3x3 Grid, Starting Five and Pyramid. Free accounts get yesterday's."),
    ("Your full career history", "Every NBA Career you finished, with totals and personal records. Free accounts see the last three."),
    ("No ads or sponsor cards", "Nothing for sale between you and the page."),
    ("Player trends", "Who is heating up and who is fading, plus trade rumours."),
    ("Extra punt builds", "Punt points, assists, rebounds or threes in the home page scoring."),
    ("Unlimited watchlist", f"Free accounts track up to {FREE_WATCHLIST_LIMIT} players."),
    ("A PRO tag by your name", "In the site chat and on the career leaderboards."),
]
