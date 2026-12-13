ITEM = {"id": 1, "title": {"romaji": "Cowboy Bebop", "english": None}, "description": "Space <br>cowboys",
        "averageScore": 87, "episodes": 26, "coverImage": {"extraLarge": "u"},
        "trailer": {"id": "abc", "site": "youtube"}}


def page(*items):
    return {"data": {"Page": {"media": list(items)}}}


def media(item):
    return {"data": {"Media": item}}
