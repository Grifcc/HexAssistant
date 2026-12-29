"""Read-only views of the versioned mechanics and public observations."""
from __future__ import annotations

from collections import defaultdict
from functools import lru_cache

from .offer_rating import synergy_index
from .recommendation import _rules
from .visuals import augment_description


@lru_cache(maxsize=1)
def _links():
    """The index already contains reverse entries except for one-way links."""
    by_card = defaultdict(list)
    for (a, b), link in synergy_index()[1].items():
        by_card[a].append((b, link))
        if link.get("directed"):
            by_card[b].append((a, link))
    return by_card


def atlas_rows(catalog) -> list[dict]:
    """Produce badges without querying any hero or band statistics."""
    rows = catalog.augment_choices()
    for row in rows:
        links = _links().get(row["id"], ())
        conflicts = sum(link["weight"] < 0 or bool(link.get("disables_b")) for _, link in links)
        row.update(positive_count=len(links) - conflicts, conflict_count=conflicts)
    return sorted(rows, key=lambda r: (-r["positive_count"], -r["conflict_count"], r["id"]))


def _partners(catalog, aid):
    positives, conflicts = [], []
    for partner, link in _links().get(aid, ()):
        info = catalog.static_augment(partner)
        name = info.get("name") or catalog.augment_name(partner)
        note = ""
        if link.get("directed") or link.get("disables_b"):
            first, second = (aid, partner) if aid in link["a"] else (partner, aid)
            note = f"先选{catalog.augment_name(first)}，后选{catalog.augment_name(second)}"
            if link.get("disables_b"):
                note += "会失效"
        row = {"partner_id": partner, "partner_name": name, "partner_rarity": info.get("rarity"),
               "weight": link["weight"], "why": link["why"], "directed_note": note,
               "blocked_by": [catalog.augment_name(i) for i in link.get("blocked_by", ())]}
        if link["weight"] < 0 or link.get("disables_b"):
            row["disables"] = bool(link.get("disables_b"))
            conflicts.append(row)
        else:
            positives.append(row)
    positives.sort(key=lambda r: (-r["weight"], r["partner_id"]))
    conflicts.sort(key=lambda r: (r["weight"], r["partner_id"]))
    return positives, conflicts


def _item_rules(catalog, aid):
    rules = _rules()
    result = []
    roles = {"mage": "法师", "marksman": "射手", "tank": "坦克", "fighter": "战士"}
    for rule in rules["rules"] + rules["objectives"]:
        if rule["augment_id"] == aid:
            result.append({"items": [catalog.item_name(i) for i in rule["item_ids"]],
                           "kind": rule["kind"], "reason": rule["reason"],
                           "roles": [roles.get(r, r) for r in rule.get("requires_roles", ())],
                           "excluded": [catalog.hero_name(i) for i in rule.get("excluded_heroes", ())],
                           "blocked_by": [catalog.augment_name(i) for i in rule.get("blocked_by", ())]})
    for key, _, tag, reason in rules["attribute_rules"]:
        if key == aid:
            items = [catalog.item_name(i) for i, meta in catalog.item_metadata().items()
                     if meta.get("category") == "complete_equipment" and tag in meta.get("types", ())]
            result.append({"items": items, "kind": "attribute", "reason": reason, "attribute": tag})
    return result


def _observations(catalog, aid, band):
    # Read only the requested tables. Never switch the live recommendation
    # band or label a fallback to all bands as a band-specific observation.
    ds = catalog.store.dataset
    if not ds:
        return None, 0, []
    heroes, by_hero = ds.table(None if band == "all" else band)
    games = wins = 0
    ranked = []
    for hid, augments in by_hero.items():
        row = augments.get(aid)
        if not row:
            continue
        n = row["games"]
        games += n
        wins += row["wins"]
        hero = heroes.get(hid)
        if n < 250 or not hero:
            continue
        # Same 300-game hero prior as lolhex.recommend.smoothed_delta.
        # Smoothing changes order only. Preserve the observed value verbatim.
        rate = row["win_rate"]
        score = (rate * n + hero["win_rate"] * 300) / (n + 300)
        ranked.append((score, {"hero_id": hid, "hero_name": hero.get("name") or catalog.hero_name(hid),
                               "win_rate": rate, "games": n}))
    ranked.sort(key=lambda pair: (-pair[0], -pair[1]["games"], pair[1]["hero_id"]))
    return wins / games if games else None, games, [row for _, row in ranked[:10]]


def augment_atlas_detail(catalog, augment_id, band="all") -> dict:
    """Inspect both ends of each link independently of the current session."""
    aid = str(augment_id)
    with catalog.lock, catalog.store._lock:
        info = catalog.static_augment(aid)
        positives, conflicts = _partners(catalog, aid)
        rate, games, best = _observations(catalog, aid, band)
        return {
            "id": aid, "name": catalog.augment_name(aid), "rarity": info.get("rarity", ""),
            "description": augment_description(catalog, aid), "win_rate": rate, "games": games,
            "positive_synergies": positives, "conflicts": conflicts, "item_rules": _item_rules(catalog, aid),
            "best_heroes": best,
        }
