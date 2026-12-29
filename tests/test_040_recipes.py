"""Check pinned item quantities and independent inventory quotes offline."""
from collections import Counter
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from haidou.catalog import Catalog
from haidou.recommendation import _Shop, recommend_items
from lolhex.data.tencent import parse_items


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def catalog(tmp_path_factory):
    return Catalog(tmp_path_factory.mktemp("recipes"))


def test_every_recipe_has_matching_edges_and_exact_combine_fee(catalog):
    table = json.loads((ROOT / "app/haidou/item_recipes.json").read_text(encoding="utf-8"))
    assert table["patch"] == catalog.metadata["patch"] == "16.24"
    assert "item_recipes.json" in (ROOT / "tools/haidou.spec").read_text(encoding="utf-8")
    meta = catalog.item_metadata()
    recipes = table["recipes"]
    # 2530 is a tear transformation, not a shop recipe.
    assert set(recipes) == {iid for c in meta.values() for iid in c["into"] if iid in meta} - {"2530"}
    assert sum(len(set(r["from"])) < len(r["from"]) for r in recipes.values()) == 29
    for target, recipe in recipes.items():
        parts = recipe["from"]
        assert parts and all(target in meta[c]["into"] for c in parts), target
        subtotal = sum(meta[c]["total"] for c in parts)
        assert 0 <= subtotal <= meta[target]["total"], target
        assert meta[target]["total"] - subtotal == recipe["base"], target
        shop = _Shop(catalog, {"items": parts}, set(), True)
        assert shop.quote(target) == (subtotal, []), target


@pytest.mark.parametrize("items, remaining, hint", [
    (["1058"], 2300, "可买 无用大棒 · 1200 金"),
    (["1058", "1058"], 1100, ""),
    ([1058, 1058, 1058], 1100, ""),
    (["1058", "1026"], 2300, "可买 无用大棒 · 1200 金"),
])
def test_deathcap_matches_two_rods_and_no_blasting_wand(catalog, items, remaining, hint):
    rows = recommend_items(catalog, {"champion_id": "1", "confirmed_augments": ["1030"],
                                     "items": items, "gold": 1200})
    cap = next(r for r in rows if r["id"] == "3089")
    assert cap["remaining_price"] == remaining
    assert cap["gold_gap"] == max(0, remaining - 1200)
    assert cap["component_hint"] == hint
    assert "按配方所需件数" in cap["reason"]


@pytest.mark.parametrize("target, items, credit", [
    ("3006", ["1042", "1042", "1001"], 800),
    ("3144", ["1042"] * 3, 500),
    ("3077", ["1036"] * 2, 700),
    ("3133", ["1036", "2022", "1036"], 950),
    ("3083", ["1011", "1011", "3801"], 2600),
    ("3083", ["1011", "1011", "1801"], 1800),
    ("3046", ["1042"] * 4, 750),  # Two direct plus one inside Zeal.
    ("3046", ["1042"] * 3 + ["3086"], 1700),
    ("3074", ["1036"] * 6, 1750),  # Shared across three branches.
    ("3074", ["3077", "1036", "1053"], 2450),
    ("3157", ["2421", "2420", "1052"], 1600),
])
def test_credit_each_owned_part_once_per_alternative(catalog, target, items, credit):
    shop = _Shop(catalog, {"items": items}, set(), True)
    assert shop.quote(target)[0] == credit
    assert shop.quote("3144")[0] == min(2, items.count("1042")) * 250
    assert shop.quote("3134")[0] == min(2, items.count("1036")) * 350
    assert shop.quote(target)[0] == credit


def test_tencent_multiplicity_used_only_when_static_patch_matches():
    parsed = parse_items({"items": [{"itemId": 3089, "total": "3500", "from": [1058, None, "bad", "1058"]},
                                     {"itemId": 1058}]})
    assert parsed["3089"]["from"] == ["1058", "1058"]
    assert parsed["1058"]["from"] == []
    graph = {"1058": {"total": 1200, "into": ["3089", "3089"]}, "3089": {"total": 3500}}
    catalog = SimpleNamespace(metadata={"patch": "16.25", "static_patch": "16.25"},
                              static_item=parsed.__getitem__, item_metadata=lambda: graph)
    context = {"items": ["1058", "1058"], "patch": "16.25.1"}
    shop = _Shop(catalog, context, set(), False)
    assert shop.quote("3089")[0] == 2400
    assert shop.owned_counts == Counter({"1058": 2})
    parsed["3089"]["price"] = 3400
    assert _Shop(catalog, context, set(), False).quote("3089")[0] == 1200
    parsed["3089"]["price"] = 3500
    catalog.metadata["static_patch"] = "16.24"
    fallback = _Shop(catalog, context, set(), False)
    row = {"id": "3089", "price": 3500, "reasons": []}
    fallback.annotate(row)
    assert row["remaining_price"] == 2300
    assert "估算" in row["reasons"][0]
    context["patch"] = "16.26"
    assert _Shop(catalog, context, set(), False).quote("3089") == (0, [])
