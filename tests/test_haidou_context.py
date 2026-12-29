import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from haidou.context import SessionStore, pending_transmute


class SessionStoreTests(unittest.TestCase):
    def setUp(self):
        self.store = SessionStore()
        self.store.set_hero("1")

    def test_disappearing_offer_does_not_confirm(self):
        self.store.set_offer(["1030", None, "1097"])
        self.assertEqual(self.store.snapshot()["offer"], ["1030", None, "1097"])
        self.store.set_offer([])
        self.assertEqual(self.store.snapshot()["confirmed_augments"], [])

    def test_bonus_does_not_allow_two_regular_choices(self):
        self.store.set_offer(["1238", "1030", "1097"])
        self.store.confirm_augment("1238")
        with self.assertRaises(ValueError):
            self.store.confirm_augment("1030")
        with self.assertRaises(ValueError):
            self.store.confirm_augment("1030", extra=True, offer_id=self.store.snapshot()["offer_id"])
        self.store.confirm_augment("1030", extra=True, granted_by="1238")
        with self.assertRaises(ValueError):
            self.store.confirm_augment("1097", extra=True, granted_by="1238")
        self.assertFalse(self.store.confirm_augment("1030", extra=True))

    def test_chaos_two_rewards_and_stale_picker(self):
        self.store.confirm_augment("1243")
        self.store.confirm_augment("1097", extra=True, granted_by="1243")
        self.assertEqual(pending_transmute(self.store.snapshot()), "1243")
        self.store.confirm_augment("1237", extra=True, granted_by="1243")
        self.assertEqual(pending_transmute(self.store.snapshot()), "1237")
        self.store.confirm_augment("1002", extra=True, granted_by="1237")
        self.assertIsNone(pending_transmute(self.store.snapshot()))
        self.store.remove_augment("1243")
        self.assertEqual(self.store.snapshot()["confirmed_augments"], [])
        with self.assertRaises(ValueError):
            self.store.confirm_augment("1097", extra=True, granted_by="1243")

    def test_confirm_remove_and_same_inputs_are_idempotent(self):
        self.store.set_offer(["1030", None, "1097"])
        self.assertTrue(self.store.confirm_augment("1030"))
        revision = self.store.snapshot()["revision"]
        self.assertFalse(self.store.confirm_augment("1030"))
        self.assertFalse(self.store.set_hero("1"))
        self.assertFalse(self.store.set_offer(["1030", None, "1097"]))
        self.assertEqual(self.store.snapshot()["revision"], revision)
        self.assertTrue(self.store.remove_augment("1030"))
        self.assertFalse(self.store.remove_augment("1030"))
        events = self.store.snapshot()["selection_events"]
        self.assertEqual([e["action"] for e in events], ["confirm", "remove"])

    def test_cross_game_clears_selection_items_and_offer(self):
        self.store.update_live({"game_id": "game1", "observed_at": 1})
        self.store.confirm_augment("1030")
        self.store.set_items(["3115"])
        self.store.set_offer(["1097"])
        before = self.store.snapshot()
        self.store.update_live({"game_id": "game2", "champion_id": "1", "gold": 500, "observed_at": 2})
        after = self.store.snapshot()
        self.assertNotEqual(after["session_id"], before["session_id"])
        self.assertEqual(after["confirmed_augments"], [])
        self.assertEqual(after["items"], [])
        self.assertEqual(after["offer"], [])
        self.assertEqual(after["gold"], 500)
        self.assertEqual(after["champion_id"], "1")
        self.assertGreater(after["revision"], before["revision"])

    def test_same_game_preserves_confirmed_augments(self):
        self.store.update_live({"game_id": "game1", "observed_at": 1})
        self.store.confirm_augment("1030")
        before = self.store.snapshot()
        self.store.update_live({"game_id": "game1", "gold": 200, "observed_at": 2})
        after = self.store.snapshot()
        self.assertEqual(before["session_id"], after["session_id"])
        self.assertEqual(after["confirmed_augments"], ["1030"])

    def test_missing_live_identity_does_not_erase_game_boundary(self):
        self.store.update_live({"game_id": "game1", "observed_at": 1})
        self.store.confirm_augment("1030")
        self.store.update_live({"game_id": None, "champion_id": None, "observed_at": 2})
        self.assertEqual(self.store.snapshot()["game_id"], "game1")
        self.assertEqual(self.store.snapshot()["champion_id"], "1")
        self.store.update_live({"game_id": "game2", "observed_at": 3})
        self.assertEqual(self.store.snapshot()["confirmed_augments"], [])
        self.assertIsNone(self.store.snapshot()["champion_id"])

    def test_old_session_live_and_ocr_results_rejected(self):
        old_session = self.store.snapshot()["session_id"]
        self.store.reset()
        current = self.store.snapshot()
        self.assertFalse(self.store.update_live({"game_id": "old", "gold": 9999}, old_session))
        self.assertFalse(self.store.set_offer(["1097"], session_id=old_session))
        self.assertEqual(self.store.snapshot(), current)

    def test_old_revision_results_rejected(self):
        current = self.store.snapshot()
        self.store.confirm_augment("1030")
        self.assertFalse(self.store.update_live({"gold": 999}, current["session_id"], revision=current["revision"]))
        self.assertFalse(self.store.set_offer(["1097"], session_id=current["session_id"], revision=current["revision"]))
        self.assertEqual(self.store.snapshot()["offer"], [])
        self.assertIsNone(self.store.snapshot()["gold"])

    def test_live_rejects_out_of_order_observations(self):
        self.store.update_live({"gold": 200, "observed_at": 10})
        self.assertFalse(self.store.update_live({"gold": 1, "observed_at": 9}))
        self.assertEqual(self.store.snapshot()["gold"], 200)

    def test_validation_is_atomic(self):
        before = self.store.snapshot()
        with self.assertRaises(ValueError):
            self.store.update_live({"champion_id": "2", "gold": float("nan")})
        self.assertEqual(self.store.snapshot(), before)
        with self.assertRaises(ValueError):
            self.store.set_gold(True)

    def test_unknown_live_fields_cannot_confirm_augments(self):
        self.store.update_live({"confirmed_augments": ["1030"], "offer": ["1097"]})
        current = self.store.snapshot()
        self.assertEqual(current["confirmed_augments"], [])
        self.assertEqual(current["offer"], [])

    def test_snapshot_deeply_isolated(self):
        self.store.update_live({"participants": [{"name": "test"}], "observed_at": None})
        snapshot = self.store.snapshot()
        snapshot["participants"][0]["name"] = "changed"
        snapshot["sources"]["participants"]["source"] = "changed"
        self.assertEqual(self.store.snapshot()["participants"][0]["name"], "test")
        self.assertEqual(self.store.snapshot()["sources"]["participants"]["source"], "live")

    def test_reset_and_new_hero_clear_match_context(self):
        self.store.set_band("high")
        self.store.confirm_augment("1030")
        self.store.set_gold(1000)
        self.store.set_hero("2")
        self.assertEqual(self.store.snapshot()["band"], "high")
        self.assertEqual(self.store.snapshot()["confirmed_augments"], [])
        self.assertIsNone(self.store.snapshot()["gold"])
        self.store.confirm_augment("1097")
        old = self.store.snapshot()["session_id"]
        new = self.store.reset()
        self.assertNotEqual(old, new)
        self.assertEqual(self.store.snapshot()["champion_id"], "2")
        self.assertEqual(self.store.snapshot()["confirmed_augments"], [])

    def test_live_item_shapes_and_economy(self):
        self.store.update_live({"items": [{"itemID": 3115}, {"id": 0}, {"item_id": 3089}],
                                "gold": 1234.5, "level": 9, "game_time": 567})
        value = self.store.snapshot()
        self.assertEqual(value["items"], ["3115", "3089"])
        self.assertEqual(value["gold"], 1234.5)
        self.assertEqual(value["game_time"], 567)

    def test_concurrent_duplicate_confirmation_is_once(self):
        before = self.store.snapshot()["revision"]
        with ThreadPoolExecutor(max_workers=8) as executor:
            changes = list(executor.map(self.store.confirm_augment, ["1030"] * 100))
        self.assertEqual(sum(changes), 1)
        self.assertEqual(self.store.snapshot()["confirmed_augments"], ["1030"])
        self.assertEqual(self.store.snapshot()["revision"], before + 1)


if __name__ == "__main__":
    unittest.main()
