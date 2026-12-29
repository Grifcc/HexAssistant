"""Real pinned equipment tables, no network and no client."""
import json
from pathlib import Path

import pytest

from haidou.catalog import Catalog
from haidou.recommendation import recommend_items, rule_coverage


@pytest.fixture(scope="module")
def catalog(tmp_path_factory):
    return Catalog(tmp_path_factory.mktemp("items"))


def plan(catalog, hero="1", items=(), augments=(), gold=None, **extra):
    return recommend_items(catalog, {"champion_id": hero, "items": list(items),
                                     "confirmed_augments": list(augments), "gold": gold, **extra})


@pytest.mark.parametrize("gold, elapsed, expected", [
    (1400, 0, 71), (1400, 12.5, 59), (1400, 59.4, 12), (1400, None, 12),
    (1408.5, 60, 11), (1491.5, 70, 1), (1491.49, 70, 2), (1499.99, 71, 1),
    (1500, 71, 0), (1512, 71, 0), (None, 71, None),
])
def test_passive_gold_wait_uses_exact_gap_after_component_credit(catalog, gold, elapsed, expected):
    row = plan(catalog, items=["3802"], gold=gold, game_time=elapsed, queue_id=3270)[0]
    assert row["remaining_price"] == 1500
    assert row["wait_seconds"] == expected
    assert row["wait_text"] == (f"静等约 {expected} 秒" if expected else "")
    if gold == 1491.5:
        assert row["gold_gap"] == 9 and row["wait_seconds"] == 1


def test_no_mayhem_wait_for_other_queues(catalog):
    row = plan(catalog, gold=1400, queue_id="420")[0]
    assert row["gold_gap"] > 0
    assert row["wait_seconds"] is None and row["wait_text"] == ""


def test_every_hero_opening_has_real_items_and_one_affordable_first_step(catalog):
    for hero in catalog.store.heroes:
        rows = plan(catalog, hero, gold=1400)
        assert 1 <= len(rows) <= 6
        assert len({r["name"] for r in rows}) == len(rows)
        assert all(r["price"] > 0 and r["short_reason"] and r["cost_text"] for r in rows)
        assert sum("Boots" in catalog.static_item(r["id"])["tags"] for r in rows) <= 1
        first = rows[0]
        assert first["name"] in first["route"]
        assert first["component_hint"].startswith("开局可买 ")
        assert int(first["component_hint"].split()[-2]) <= 1400


def test_components_gap_and_affordability(catalog):
    first = plan(catalog, gold=1400)[0]
    assert first["id"] == "3118" and first["price"] == 2700
    assert first["component_hint"] == "开局可买 遗失的章节 · 1200 金"
    partial = plan(catalog, items=["3802"], gold=1200.75)[0]
    assert partial["id"] == "3118" and partial["remaining_price"] == 1500
    assert partial["gold_gap"] == 300
    assert "爆裂魔杖" in partial["component_hint"]
    assert "已有合成散件" in partial["short_reason"]
    ready = plan(catalog, items=["3802", "1026"], gold=650)[0]
    assert ready["remaining_price"] == 650
    assert ready["gold_gap"] == 0 and ready["component_hint"] == ""
    assert not ready["can_buy_at_full_price"]
    unknown = plan(catalog, items=["3802"])[0]
    assert unknown["gold_gap"] is None and "可买" not in unknown["component_hint"]
    assert "can_buy_at_full_price" not in unknown


def test_nested_recipe_only_credits_an_owned_part_once(catalog):
    # A single tome is a child of both Lost Chapter and Fated Ashes.
    rows = plan(catalog, "25", items=["1052"], gold=800)
    torch = next(r for r in rows if r["id"] == "2503")
    assert torch["remaining_price"] == torch["price"] - 400
    assert "可合" in torch["component_hint"]
    rows = plan(catalog, items=["2421", "1058"], augments=["1318"], gold=450)
    assert rows[0]["id"] == "3157" and rows[0]["remaining_price"] == 450
    assert rows[0]["component_hint"] == ""
    assert "碎裂的护臂" not in plan(catalog, augments=["1318"], gold=1600)[0]["component_hint"]


def test_common_boots_are_scoped_and_upgrade_only_once(catalog):
    rows = plan(catalog, items=["1001"], gold=700)
    boot = next(r for r in rows if r["id"] == "3020")
    assert boot["remaining_price"] == 800 and boot["gold_gap"] == 100
    assert "鞋类持有" in boot["source"] and "含装备干扰" in boot["stat_scope"]
    assert boot["games"] == catalog._table("hero_item_holdings.json")["1"]["3020"]["games"]
    for inventory in (["3020"], ["3175"], ["223020"]):
        assert not any("鞋类" in r["source"] for r in plan(catalog, items=inventory))
    assert not any("鞋类" in r["source"] for r in plan(catalog, augments=["1343"]))


def test_existing_purchases_choose_a_different_route_and_shoes(catalog):
    assert plan(catalog, "22")[0]["id"] == "3118"
    attack = plan(catalog, "22", items=["3032"])
    assert attack[0]["id"] == "3085" and attack[0]["route_ordered"]
    assert "育恩塔尔荒野箭" in attack[0]["route"]
    assert any(r["id"] == "3006" for r in attack)
    assert all(r["id"] not in ("3032", "3158") for r in attack)
    assert not plan(catalog, "234")[0]["route_ordered"]


def test_slot_guards_and_transformed_items(catalog):
    filled = ["3118", "3116", "6653", "3089", "4645"]
    assert plan(catalog, items=filled + ["3020"]) == []
    assert [r["id"] for r in plan(catalog, items=filled + ["1001"])] == ["3020"]
    rows = plan(catalog, "45", items=["3040"], augments=["3081"])
    assert all(r["id"] not in ("3003", "3004", "3119", "2526") for r in rows)
    assert all(not r.get("conditional_augment_id") for r in rows)


def test_upgrade_and_quest_priorities_end_on_purchase(catalog):
    assert plan(catalog, "89", augments=["1152"])[0]["short_reason"] == "钢化你心"
    assert plan(catalog, "89", items=["3068"], augments=["1361"])[0]["id"] == "6664"
    assert "6664" not in [r["id"] for r in plan(catalog, "89", items=["3068"])]
    assert plan(catalog, "89", augments=["1996"])[0]["id"] == "6662"
    hydras = plan(catalog, "266", items=["3074"], augments=["2141"])
    assert {r["id"] for r in hydras[:2]} == {"3748", "6698"}
    finished = plan(catalog, "266", items=["226668"], augments=["2141"])
    assert not any(r["id"] in {"3748", "3074", "6698"} for r in finished)


def test_attribute_rule_adapts_without_inventing_win_rates(catalog):
    mage = plan(catalog, augments=["1048"])
    first = mage[0]
    assert first["id"] == "123430" and "珠光护手" in first["short_reason"]
    stats = next(r for r in catalog.equipment("1") if r["id"] == "123430")
    assert first["games"] == stats["games"] and first["win_rate"] == stats["win_rate"]
    assert first.get("conditional_augment_id") is None
    assert sum("珠光护手" in r["short_reason"] for r in mage) == 1
    assert plan(catalog, "22", augments=["1328"])[0]["id"] == "3032"
    stale = plan(catalog, items=["3802"], augments=["1048"], patch="99.9")
    assert all("机制规则" not in r["source"] and r["remaining_price"] == r["price"] for r in stale)


def test_more_mechanics_are_backed_by_bundled_names_and_descriptions(catalog):
    rules = json.loads((Path(__file__).resolve().parents[1] / "app/haidou/rules.json").read_text(encoding="utf-8"))
    coverage = rule_coverage(catalog)
    assert coverage["objective_rules"] == len(rules["objectives"])
    assert coverage["attribute_rules"] == len(rules["attribute_rules"])
    for rule in rules["objectives"]:
        info = catalog.static_augment(rule["augment_id"])
        assert info["name"] == rule["augment_name"] and info["desc"]
        assert all(catalog.static_item(i)["name"] for i in rule["item_ids"])
    for aid, name, tag, reason in rules["attribute_rules"]:
        info = catalog.static_augment(aid)
        assert info["name"] == name and info["desc"] and reason
        assert any(tag in r["types"] for r in catalog.item_metadata().values())
