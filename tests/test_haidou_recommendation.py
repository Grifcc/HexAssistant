from copy import deepcopy
import json
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from haidou.recommendation import evaluate_offer, recommend_items, rule_coverage


class FakeStore:
    def __init__(self):
        self.band = None
        self.hint = {}

    def set_band(self, band):
        self.band = band

    def augment_items(self, hero, augment):
        return deepcopy(self.hint)


class FakeCatalog:
    def __init__(self):
        self.store = FakeStore()
        self.lock = threading.RLock()
        self.metadata = {"patch": "16.24", "static_patch": "16.24"}
        self.augment_data = {
            "1030": {"name": "尤里卡"}, "1097": {"name": "巫师式思考"},
            "1129": {"name": "神射法师"}, "1318": {"name": "升级：中娅"},
            "1319": {"name": "升级：献祭"}, "1181": {"name": "重量级打击手"},
        }
        self.hero_data = {"1": {"name": "安妮", "roles": ["mage"]},
                          "202": {"name": "烬", "roles": ["marksman", "mage"]}}
        self.item_data = {i: {"name": name, "price": price, "category": "complete_equipment"}
                          for i, name, price in [
                              ("3115", "纳什之牙", 3000), ("3089", "灭世者的死亡之帽", 3600),
                              ("3157", "中娅沙漏", 3250), ("4645", "影焰", 3000),
                              ("4646", "风暴狂涌", 2900), ("3084", "心之钢", 3000),
                              ("3068", "日炎圣盾", 2700), ("6664", "璀璨回响", 2800),
                          ]}
        self.equipment_data = [
            {"id": i, "games": 5000, "wins": 2500, "win_rate": .5, "price": d["price"]}
            for i, d in self.item_data.items()
        ]
        self.build_data = [{"items": ["4646", "4645", "3089"], "games": 10000, "wins": 6000,
                            "win": .6, "ordering_semantics": "record_order"}]

    def static_augment(self, aid):
        return deepcopy(self.augment_data.get(str(aid), {}))

    def static_item(self, iid):
        return deepcopy(self.item_data.get(str(iid), {}))

    def static_hero(self, hid):
        return deepcopy(self.hero_data.get(str(hid), {}))

    def item_name(self, iid):
        return self.static_item(iid).get("name", str(iid))

    def augment_name(self, aid):
        return self.static_augment(aid).get("name", str(aid))

    def equipment(self, hid):
        return deepcopy(self.equipment_data)

    def builds(self, hid):
        return deepcopy(self.build_data)


class RecommendationTests(unittest.TestCase):
    def setUp(self):
        self.catalog = FakeCatalog()
        self.context = {"champion_id": "1", "confirmed_augments": [], "items": [], "offer": [],
                        "session_id": "session", "revision": 3, "band": "all"}

    def _offer(self, second_score=1.5, thin=None):
        return {"slots": [
            {"index": 0, "augment_id": "1097", "name": "巫师式思考", "score": 1.0,
             "win": .51, "games": 5000, "basis": "hero_win", "verdict": "ok", "reasons": []},
            {"index": 1, "augment_id": "1318", "name": "升级：中娅", "score": second_score,
             "win": .52, "games": 5000, "basis": "hero_win", "verdict": "best", "reasons": []},
            {"index": 2, "augment_id": None, "score": None, "basis": None,
             "verdict": "unknown", "reasons": ["未识别"]}],
            "best_index": 1, "advice": "首选「升级：中娅」"}

    def test_context_rules_never_modify_statistical_score_or_rate(self):
        self.context.update(offer=["1097", "1318", None], confirmed_augments=["1030"])
        original = self._offer()
        with patch("haidou.recommendation.upstream.evaluate", return_value=original) as evaluate:
            result = evaluate_offer(self.catalog, self.context)
        evaluate.assert_called_once_with(self.catalog.store, "1", ["1097", "1318", None])
        row = result["slots"][0]
        self.assertEqual((row["score"], row["win"], row["games"]), (1.0, .51, 5000))
        self.assertGreater(row["confidence_penalty"], 0)
        self.assertAlmostEqual(row["priority"], 1.75 - row["confidence_penalty"])
        self.assertEqual(row["statistical_verdict"], "ok")
        self.assertEqual(row["verdict"], "best")
        self.assertEqual(result["best_index"], 0)
        self.assertIn("不代表组合胜率", result["advice"])
        self.assertEqual(result["revision"], 3)
        self.assertEqual(original["slots"][0]["reasons"], [])
        self.assertIsNone(result["slots"][2]["id"])

    def test_rules_do_not_promote_thin_or_missing_data(self):
        self.context.update(offer=["1097", "1318", None], confirmed_augments=["1030"])
        original = self._offer()
        original["slots"][0].update(score=50, games=10, thin="too_few", sample_warning=True)
        with patch("haidou.recommendation.upstream.evaluate", return_value=original):
            self.assertEqual(evaluate_offer(self.catalog, self.context)["best_index"], 1)
        original["slots"][0].update(score=None, basis="new", verdict="nodata")
        with patch("haidou.recommendation.upstream.evaluate", return_value=original):
            result = evaluate_offer(self.catalog, self.context)
        self.assertEqual(result["best_index"], 1)
        self.assertIsNone(result["slots"][0]["priority"])

    def test_version_mismatch_and_name_mismatch_disable_rules(self):
        self.context.update(offer=["1097", "1318", None], confirmed_augments=["1030"])
        for modification in ("patch", "static_patch"):
            with self.subTest(modification=modification):
                self.catalog.metadata[modification] = "16.25"
                with patch("haidou.recommendation.upstream.evaluate", return_value=self._offer()):
                    result = evaluate_offer(self.catalog, self.context)
                self.assertEqual(result["slots"][0]["rule_priority"], 0)
                self.assertFalse(result["rule_coverage"]["enabled"])
                self.catalog.metadata[modification] = "16.24"
        self.catalog.augment_data["1030"]["name"] = "different"
        with patch("haidou.recommendation.upstream.evaluate", return_value=self._offer()):
            self.assertEqual(evaluate_offer(self.catalog, self.context)["slots"][0]["rule_priority"], 0)

    def test_ap_conversion_blocks_ap_synergy(self):
        self.context.update(confirmed_augments=["1030", "1206"], offer=["1097", "1318", None])
        with patch("haidou.recommendation.upstream.evaluate", return_value=self._offer()):
            result = evaluate_offer(self.catalog, self.context)
        self.assertEqual(result["slots"][0]["rule_priority"], 0)

    def test_owned_item_supports_corresponding_upgrade(self):
        self.context.update(items=["3157"], offer=["1097", "1318", None])
        with patch("haidou.recommendation.upstream.evaluate", return_value=self._offer()):
            result = evaluate_offer(self.catalog, self.context)
        self.assertEqual(result["slots"][1]["rule_priority"], 1.0)
        self.assertEqual(result["slots"][1]["score"], 1.5)

    def test_confirmed_offer_is_not_recommended_again(self):
        self.context.update(confirmed_augments=["1318"], offer=["1097", "1318", None])
        with patch("haidou.recommendation.upstream.evaluate", return_value=self._offer()):
            result = evaluate_offer(self.catalog, self.context)
        self.assertEqual(result["best_index"], 0)
        self.assertEqual(result["slots"][1]["verdict"], "unknown")
        self.context["confirmed_augments"] = ["1318", "1097"]
        with patch("haidou.recommendation.upstream.evaluate", return_value=self._offer()):
            self.assertIsNone(evaluate_offer(self.catalog, self.context)["best_index"])

    def test_item_limit_owned_filter_and_core_sequence(self):
        self.context["items"] = ["4646"]
        rows = recommend_items(self.catalog, self.context)
        self.assertLessEqual(len(rows), 6)
        self.assertNotIn("4646", [r["id"] for r in rows])
        self.assertEqual([r["id"] for r in rows[:2]], ["4645", "3089"])
        self.assertEqual(rows[0]["win_rate"], .5)
        self.assertNotEqual(rows[0]["win_rate"], self.catalog.build_data[0]["win"])
        self.assertIn("三件套", rows[0]["source"])

    def test_display_only_route_never_claims_purchase_order(self):
        self.catalog.build_data[0]["ordering_semantics"] = "display_order_only"
        rows = recommend_items(self.catalog, self.context)
        self.assertIn("不代表购买顺序", rows[0]["reason"])
        self.assertNotIn("记录顺序", rows[0]["reason"])

    def test_rare_high_win_item_does_not_displace_common_items(self):
        self.catalog.build_data = []
        for row in self.catalog.equipment_data:
            row.update(games=100000, wins=50000, win_rate=.5)
        self.catalog.equipment_data[0].update(games=1001, wins=900, win_rate=.899)
        rows = recommend_items(self.catalog, self.context)
        self.assertNotIn(self.catalog.equipment_data[0]["id"], [r["id"] for r in rows])

    def test_upgrade_with_no_item_stats_never_invents_winrate(self):
        self.context["confirmed_augments"] = ["1318"]
        self.catalog.equipment_data = [r for r in self.catalog.equipment_data if r["id"] != "3157"]
        rows = recommend_items(self.catalog, self.context)
        self.assertEqual(rows[0]["id"], "3157")
        self.assertIsNone(rows[0]["win_rate"])
        self.assertIsNone(rows[0]["games"])
        self.assertIn("机制规则", rows[0]["source"])
        self.assertIn("不代表组合胜率", rows[0]["reason"])

    def test_role_and_special_hero_restrictions(self):
        self.context["confirmed_augments"] = ["1129", "1181"]
        rows = recommend_items(self.catalog, self.context)
        self.assertEqual(rows[0]["id"], "3115")
        self.assertFalse(any(r["id"] == "3084" and "机制规则" in r["source"] for r in rows))
        self.context["champion_id"] = "202"
        rows = recommend_items(self.catalog, self.context)
        self.assertFalse(any("机制规则" in r["source"] for r in rows))
        self.context["champion_id"] = "unknown"
        self.assertFalse(any("机制规则" in r["source"] for r in recommend_items(self.catalog, self.context)))

    def test_immolate_upgrade_selects_only_one_alternative(self):
        self.context["confirmed_augments"] = ["1319"]
        rows = recommend_items(self.catalog, self.context)
        mechanism_rows = [r for r in rows if "机制规则" in r["source"]]
        self.assertEqual(len(mechanism_rows), 1)
        self.context["items"] = ["3068"]
        self.assertFalse(any("机制规则" in r["source"] for r in recommend_items(self.catalog, self.context)))

    def test_destiny_uses_explicit_conditional_stats_and_order(self):
        self.context["confirmed_augments"] = ["3081"]
        self.catalog.store.hint = {"source": "stats", "items": [
            {"item": "3115", "win": .49, "games": 2000},
            {"item": "3157", "win": .68, "games": 1000}]}
        rows = recommend_items(self.catalog, self.context)
        self.assertEqual([r["id"] for r in rows[:2]], ["3115", "3157"])
        self.assertEqual(rows[0]["win_rate"], .49)
        self.assertEqual(rows[0]["games"], 2000)
        self.assertIn("首件记录代理", rows[0]["source"])
        self.assertIn("非真实绑定状态", rows[0]["stat_scope"])

    def test_destiny_with_owned_completed_item_does_not_infer_binding(self):
        self.context.update(confirmed_augments=["3081"], items=["3157"])
        self.catalog.store.hint = {"source": "stats", "items": [{"item": "3115", "win": .9, "games": 5000}]}
        rows = recommend_items(self.catalog, self.context)
        self.assertFalse(any(r.get("conditional_augment_id") for r in rows))

    def test_no_destiny_stats_uses_only_base_population(self):
        self.context["confirmed_augments"] = ["3081"]
        self.catalog.store.hint = {"source": "stats", "items": [], "note": "无可靠样本"}
        rows = recommend_items(self.catalog, self.context)
        self.assertTrue(rows)
        self.assertFalse(any(r.get("conditional_augment_id") for r in rows))
        self.assertFalse(any("命运之武器" in r["source"] for r in rows))

    def test_gold_is_full_price_reference_not_component_affordability(self):
        self.context["gold"] = 1000
        row = recommend_items(self.catalog, self.context)[0]
        self.assertFalse(row["can_buy_at_full_price"])
        self.assertIn("未计算已有组件抵扣", row["reason"])

    def test_duplicate_item_name_filtered_across_mode_ids(self):
        self.catalog.item_data["99999"] = dict(self.catalog.item_data["4646"])
        self.context["items"] = ["99999"]
        self.assertNotIn("4646", [r["id"] for r in recommend_items(self.catalog, self.context)])

    def test_unknown_champion_is_empty_and_coverage_is_explicit(self):
        self.context["champion_id"] = None
        self.assertEqual(recommend_items(self.catalog, self.context), [])
        coverage = rule_coverage(self.catalog, self.context)
        self.assertEqual(coverage["equipment_rules"], 11)
        self.assertGreater(coverage["augment_synergies"], 700)
        self.assertEqual(coverage["synergy_directions"], 2 * coverage["augment_synergies"])

    def test_bundled_rules_match_real_static_names_and_known_items(self):
        app = Path(__file__).resolve().parents[1] / "app"
        static = json.loads((app / "lolhex/data/static_bundled.json").read_text(encoding="utf-8"))
        rules = json.loads((app / "haidou/rules.json").read_text(encoding="utf-8"))
        self.assertIn(static["patch"], rules["patches"])
        for rule in rules["rules"]:
            self.assertEqual(static["augments"][rule["augment_id"]]["name"], rule["augment_name"])
            self.assertTrue(static["augments"][rule["augment_id"]]["desc"])
            for item in rule["item_ids"]:
                self.assertTrue(static["items"][item]["name"])
        links = json.loads((app / "haidou/synergies.json").read_text(encoding="utf-8"))
        for aid, name in links["names"].items():
            self.assertEqual(static["augments"][aid]["name"], name)


if __name__ == "__main__":
    unittest.main()
