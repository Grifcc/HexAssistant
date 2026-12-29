"""Rebuild the offline recipe table from local copies of the two URLs below.

Usage: python tools/build_item_recipes.py item.json items.json
"""
import argparse
import json
from pathlib import Path


APP = Path(__file__).resolve().parents[1] / "app"
VERSION = "16.24.1"
PATCH = VERSION.rsplit(".", 1)[0]
RIOT = f"https://ddragon.leagueoflegends.com/cdn/{VERSION}/data/zh_CN/item.json"
CDRAGON = f"https://raw.communitydragon.org/{PATCH}/plugins/rcp-be-lol-game-data/global/default/v1/items.json"


def build(riot, community, metadata):
    if riot["version"] != VERSION:
        raise ValueError(f"Expected Data Dragon {VERSION}")
    by_id = {str(row["id"]): row for row in community}
    recipes = {}
    for iid, item in sorted(metadata.items(), key=lambda pair: int(pair[0])):
        row = riot["data"].get(iid, {})
        parts = row.get("from")
        if not parts:  # Basic items and non-purchasable transformations.
            continue
        base = row["gold"]["base"]
        other = by_id[iid]
        edges = {c for c, child in metadata.items() if iid in child["into"]}
        if iid == "3157":
            edges.discard("2421")  # The spent armguard replaces 2420.
        if not (set(parts) == edges and sorted(parts) == sorted(map(str, other["from"]))
                and base == other["price"] and base >= 0
                and item["total"] == row["gold"]["total"] == other["priceTotal"]
                == base + sum(metadata[c]["total"] for c in parts)):
            raise ValueError(f"Inconsistent components or price for {iid}")
        recipes[iid] = {"from": parts, "base": base}
    return recipes


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("riot", type=Path)
    parser.add_argument("community", type=Path)
    args = parser.parse_args()
    data = APP / "lolhex/data/bundled/item_metadata.json"
    recipes = build(*(json.loads(path.read_text(encoding="utf-8")) for path in (args.riot, args.community, data)))
    lines = ",\n".join(f'    "{iid}": {json.dumps(row)}' for iid, row in recipes.items())
    out = APP / "haidou/item_recipes.json"
    out.write_text(
        f'{{\n  "patch": "{PATCH}",\n  "source": "{RIOT}",\n  "verified_against": "{CDRAGON}",\n'
        f'  "recipes": {{\n{lines}\n  }}\n}}\n', encoding="utf-8", newline="\n",
    )
