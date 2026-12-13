ITEM = {"id": 1, "title": {"romaji": "Cowboy Bebop", "english": None}, "description": "Space <br>cowboys",
        "averageScore": 87, "episodes": 26, "startDate": {"year": 1998, "month": 4, "day": 3}, "coverImage": {"extraLarge": "u"},
        "trailer": {"id": "abc", "site": "youtube"}}


def page(*items):
    return {"data": {"Page": {"media": list(items)}}}


def media(item):
    return {"data": {"Media": item}}
