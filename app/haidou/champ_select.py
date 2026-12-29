"""Band-specific champion comparisons for local selection previews."""
from __future__ import annotations

from .context import bench_champion_ids, normalize_champion_id
from .recommendation import _wilson


def _tier_grade(win_rate, games):
    """B if the 95% Wilson interval covers 50%. S/D require a 3 pp margin."""
    # Below 50%, use the lower bound of the loss rate for symmetric grading.
    bound = _wilson({"win_rate": max(win_rate, 1 - win_rate), "games": games})
    if bound <= 0.5:
        return "B"
    if win_rate > 0.5:
        return "S" if bound >= 0.53 else "A"
    return "D" if bound >= 0.53 else "C"


def _top_augments(catalog, hid, band):
    reliable = [a for a in catalog.augments(hid, band)
                if a.get("games", 0) >= 250 and a.get("win_rate") is not None]
    reliable.sort(key=lambda a: (-a["win_rate"], -a["games"]))
    return [{"name": a["name"], "rarity": a.get("rarity", ""), "win_rate": a["win_rate"]}
            for a in reliable[:3]]


def compare_champ_select(catalog, context) -> list[dict]:
    """Pin the current pick and compare unique candidates in the same band."""
    current = normalize_champion_id(context.get("champion_id"))
    candidates = set(bench_champion_ids(context.get("bench_champion_ids")))
    if current:
        candidates.add(current)
    if not candidates:
        return []

    band = context.get("band") or "all"
    result = []
    for rank, hero in enumerate(catalog.heroes(band), 1):
        hid = str(hero["id"])
        if hid not in candidates or hero.get("win_rate") is None:
            continue
        rate, games = hero["win_rate"], hero["games"]
        result.append({
            "id": hid, "name": hero["name"], "title": hero.get("title", ""),
            "is_current": hid == current, "win_rate": rate, "games": games,
            "rank": hero.get("rank") or rank, "tier_grade": _tier_grade(rate, games),
            "top_augments": _top_augments(catalog, hid, band),
        })
    result.sort(key=lambda h: (not h["is_current"], -h["win_rate"], h["rank"]))
    return result
