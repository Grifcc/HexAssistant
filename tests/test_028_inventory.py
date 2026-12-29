"""Inventory, recipe and quest regressions against the bundled snapshot."""
import pytest

from haidou.catalog import Catalog
from haidou.context import SessionStore
from haidou.offer_context import _inventory
from haidou.recommendation import _Shop, recommend_items, rule_coverage


@pytest.fixture(scope="module")
def catalog(tmp_path_factory):
    return Catalog(tmp_path_factory.mktemp("inventory"))


def test_duplicate_slots_block_new_components_but_credit_both_required_rods(catalog):
    session = SessionStore()
    session.update_live({"items": [0, {"itemID": 1058}, "1058", None, 1036, 1036, 1036, 1036]})
    snapshot = session.snapshot()
    assert snapshot["items"] == ["1058", "1058", "1036", "1036", "1036", "1036"]
    shop = _Shop(catalog, snapshot, set(), True)
    assert shop.no_free_slot and not shop.full
    assert shop.quote("3089")[0] == 2 * catalog.item_metadata()["1058"]["total"]
    session.set_items([0] + [1036] * 17)
    assert session.snapshot()["items"] == ["1036"] * 16


@pytest.mark.parametrize("live_patch", [None, "16.24.1"])
def test_static_skew_keeps_recipe_credit_and_component_hint(catalog, monkeypatch, live_patch):
    monkeypatch.setattr(catalog.store, "_personal_static", {**catalog.store.static, "patch": "16.25"})
    context = {"champion_id": "1", "patch": live_patch, "items": ["3802"], "gold": 1200}
    assert not rule_coverage(catalog, context)["enabled"]
    row = recommend_items(catalog, context)[0]
    assert row["id"] == "3118" and row["remaining_price"] == 1500
    assert "爆裂魔杖" in row["component_hint"]
    assert row["cost_text"] and row["cost_text"] not in row["reason"]
    assert "三件套" in row["reason"]
    context["patch"] = "16.25"
    assert not _Shop(catalog, context, set(), False).ingredients


def test_stacked_tear_blocks_sibling_items_and_supplies_tags(catalog, monkeypatch):
    shop = _Shop(catalog, {"items": ["2530"]}, set(), True)
    assert "2526" in shop.ids and len(shop.complete) == 1
    assert {"3003", "3004", "3119", "2526"} <= shop.excluded
    assert "Mana" in _inventory(catalog, ["2530"])[1]
    static_item = catalog.static_item
    monkeypatch.setattr(catalog, "static_item", lambda iid: {} if iid == "2530" else static_item(iid))
    assert set(_inventory(catalog, ["2530"])[1]) == set(static_item("2526")["tags"])


def test_static_skew_preserves_transformed_item_ownership_without_rule_scores(catalog, monkeypatch):
    monkeypatch.setattr(catalog.store, "_personal_static", {**catalog.store.static, "patch": "16.25"})
    context = {"champion_id": "1", "items": ["2421", "1029"], "gold": 1600}
    shop = _Shop(catalog, context, set(), False)
    assert shop.quote("3157")[0] == 1600
    assert "2421" not in shop.ingredients["3157"]
    context.update(items=["2530"], confirmed_augments=["3081", "1030"])
    rows = recommend_items(catalog, context)
    assert rows and all(not r.get("conditional_augment_id") and "机制规则" not in r["source"] for r in rows)
    context["items"] = ["228002"]
    assert not {"3089", "3157"}.intersection(r["id"] for r in recommend_items(catalog, context))


def test_witchcap_objective_ends_after_fusion(catalog):
    context = {"champion_id": "1", "confirmed_augments": ["1156"]}
    rows = recommend_items(catalog, context)
    assert {r["id"] for r in rows[:2]} == {"3089", "3157"}
    assert all("任务要求同时持有" in r["reason"] for r in rows[:2])
    context["items"] = ["3089"]
    assert recommend_items(catalog, context)[0]["id"] == "3157"
    context["items"] = ["228002"]
    rows = recommend_items(catalog, context)
    assert rows and not {"3089", "3157"}.intersection(r["id"] for r in rows)
    context["confirmed_augments"] = []
    assert not {"3089", "3157"}.intersection(r["id"] for r in recommend_items(catalog, context))
    assert context["confirmed_augments"] == []


@pytest.mark.parametrize("item, augment, consumed", [
    ("223069", "1361", {"3068", "6664"}),
    ("226668", "2141", {"3074", "3748", "6698"}),
    ("228002", "1156", {"3089", "3157"}),
    ("994403", "1154", set()),
])
def test_fused_reward_counts_as_one_finished_item_with_its_own_tags(catalog, item, augment, consumed):
    items = [item, "3118", "3116", "6653", "4645"]
    shop = _Shop(catalog, {"items": items}, {augment}, True)
    assert consumed <= shop.ids
    assert shop.complete == set(items) and not shop.full
    assert _Shop(catalog, {"items": items + ["3020"]}, {augment}, True).full
    ids, tags = _inventory(catalog, [item])
    assert ids == {item}
    assert set(tags) == set(catalog.item_metadata()[item]["types"])
