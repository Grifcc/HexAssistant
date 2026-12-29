"""Real bundled-data integration, with no client, OCR or external requests."""
from __future__ import annotations

from copy import deepcopy
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from PySide6.QtWidgets import QApplication

from haidou.controller import Controller
from haidou.engine import PersonalEngine
from haidou.recommendation import evaluate_offer, recommend_items


class LockOrderRecorder:
    """Fail promptly on the former store -> catalog lock inversion."""
    def __init__(self, name, state):
        self.name, self.state = name, state
        self.lock = threading.RLock()

    def acquire(self, *args, **kwargs):
        depths = getattr(self.state, "depths", {})
        if self.name == "catalog" and depths.get("store", 0) and not depths.get("catalog", 0):
            raise AssertionError("store -> catalog creates a refresh/evaluation deadlock")
        acquired = self.lock.acquire(*args, **kwargs)
        if acquired:
            depths[self.name] = depths.get(self.name, 0) + 1
            self.state.depths = depths
        return acquired

    def release(self):
        self.state.depths[self.name] -= 1
        self.lock.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *args):
        self.release()


class AssistantIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.home = Path(self.folder.name)
        self.environment = patch.dict(os.environ, {"ARAMHEX_HOME": str(self.home / "recognition")})
        self.environment.start()
        # The source uses an asynchronous hero prefetch on every selection.
        # No prefetch or client IO is necessary for the bundled-data cases.
        self.prefetch = patch.object(PersonalEngine, "_prefetch_hero", return_value=None)
        self.prefetch.start()
        self.controller = Controller(self.home, offline=True)
        self.controller.timer.stop()
        self.controller.set_hero("1")

    def tearDown(self):
        self.controller.close()
        self.controller.executor.shutdown(wait=True, cancel_futures=True)
        self.controller.repo.close()
        self.prefetch.stop()
        self.environment.stop()
        self.folder.cleanup()

    def _observe_offer(self, slots):
        engine = self.controller.engine
        engine.observing = True
        engine._set(phase="ingame", hero_id="1", offer={"slots": list(slots)}, evaluation=None)
        return engine.snapshot()

    def _lcu(self, game_id="game1", champion_id="1"):
        return {"game_id": game_id, "champion_id": champion_id, "phase": "ingame",
                "client_phase": "InProgress", "source": "lcu"}

    def test_real_catalog_snapshot_and_rules_preserve_observations(self):
        c = self.controller
        c.set_offer(["1097", "1318", None])
        before = c.snapshot()
        c.confirm_augment("1030")
        after = c.snapshot()
        self.assertEqual(after["data"]["patch"], "16.24")
        self.assertGreater(len(after["heroes"]), 150)
        self.assertEqual(after["selected"], [{"id": "1030", "name": "尤里卡"}])
        for previous, current in zip(before["evaluation"]["slots"], after["evaluation"]["slots"]):
            self.assertEqual((previous["score"], previous["win"], previous["games"]),
                             (current["score"], current["win"], current["games"]))
            self.assertIn("index", current)
            self.assertIn("augment_id", current)
            self.assertIn("basis", current)
        self.assertGreater(after["evaluation"]["slots"][0]["rule_priority"], 0)
        self.assertIn("不代表组合胜率", after["evaluation"]["advice"])

    def test_real_item_rows_use_single_item_population(self):
        c = self.controller
        c.confirm_augment("1030")
        c.set_items(["3118"])
        c.set_gold(1500)
        result = c.snapshot()["equipment"]
        observed = {row["id"]: row for row in c.catalog.equipment("1")}
        self.assertLessEqual(len(result), 6)
        self.assertNotIn("3118", [r["id"] for r in result])
        self.assertEqual(result[0]["id"], "3089")
        for row in result:
            self.assertEqual(row["win_rate"], observed[row["id"]]["win_rate"])
            self.assertEqual(row["games"], observed[row["id"]]["games"])
        self.assertIn("未计算已有组件抵扣", result[0]["reason"])

    def test_real_destiny_rows_use_only_published_conditional_rates(self):
        c = self.controller
        c.confirm_augment("3081")
        result = c.snapshot()["equipment"]
        hint = c.catalog.store.augment_items("1", "3081")
        self.assertEqual(hint["source"], "stats")
        self.assertGreater(len(hint["items"]), 0)
        for actual, expected in zip(result, hint["items"]):
            self.assertEqual(actual["id"], expected["item"])
            self.assertEqual(actual["win_rate"], expected["win"])
            self.assertEqual(actual["games"], expected["games"])
            self.assertEqual(actual["conditional_augment_id"], "3081")
            self.assertIn("非真实绑定状态", actual["stat_scope"])

    def test_destiny_table_excluded_coexisting_upgrade_falls_back(self):
        c = self.controller
        c.confirm_augment("3081")
        c.confirm_augment("1318")
        result = c.snapshot()["equipment"]
        self.assertTrue(result)
        self.assertEqual(result[0]["id"], "3157")
        self.assertFalse(any(r.get("conditional_augment_id") for r in result))
        self.assertTrue(all("不用于该组合" in r["reason"] for r in result))
        c.remove_augment("3081")
        c.set_offer(["3081", "1097", None])
        offer = c.snapshot()["evaluation"]["slots"][0]
        self.assertNotIn("item_hint", offer)
        self.assertTrue(any("不用于该组合" in reason for reason in offer["reasons"]))

    def test_real_viego_display_combo_is_not_labeled_purchase_sequence(self):
        c = self.controller
        c.set_hero("234")
        builds = c.catalog.builds("234")
        self.assertTrue(builds)
        self.assertEqual(builds[0]["ordering_semantics"], "display_order_only")
        rows = c.snapshot()["equipment"]
        self.assertTrue(any("不代表购买顺序" in row["reason"] for row in rows))

    def test_selected_band_raw_rates_and_equipment_scope_remain_distinct(self):
        c = self.controller
        c.set_band("high")
        c.set_offer(["1097", "1318", None])
        snap = c.snapshot()
        stats = {row["id"]: row for row in c.catalog.augments("1", "high")}
        for row in snap["evaluation"]["slots"]:
            if row["id"] and row["id"] in stats:
                self.assertAlmostEqual(row["win"], stats[row["id"]]["win_rate"], places=5)
                self.assertEqual(row["games"], stats[row["id"]]["games"])
        self.assertTrue(all(row["actual_band"] == "all" for row in c.catalog.equipment("1")))
        self.assertTrue(any("全体分段" in row["source"] for row in snap["equipment"]))

    def test_engine_offer_disappearance_does_not_confirm_augment(self):
        c = self.controller
        self._observe_offer(["1030", "1097", None])
        self.assertEqual(c.session.snapshot()["offer"], ["1030", "1097", None])
        c.engine._set(offer=None, evaluation=None)
        c.engine.snapshot()
        self.assertEqual(c.session.snapshot()["offer"], [])
        self.assertEqual(c.session.snapshot()["confirmed_augments"], [])

    def test_manual_confirmation_survives_same_game_offer_disappearance(self):
        c = self.controller
        self._observe_offer(["1030", "1097", None])
        c.confirm_augment("1030")
        c.engine._set(offer=None, evaluation=None)
        c.engine.snapshot()
        self.assertEqual(c.session.snapshot()["confirmed_augments"], ["1030"])

    def test_manual_reset_cannot_resurrect_previous_engine_offer(self):
        c = self.controller
        self._observe_offer(["1030", "1097", None])
        c.confirm_augment("1030")
        previous = c.session.snapshot()["session_id"]
        c.reset_session()
        c.engine.snapshot()
        after = c.session.snapshot()
        self.assertNotEqual(after["session_id"], previous)
        self.assertEqual(after["offer"], [])
        self.assertEqual(after["confirmed_augments"], [])

    def test_manual_reset_rejects_inflight_first_offer_evaluation(self):
        from lolhex import recommend as upstream
        c = self.controller
        engine = c.engine
        engine._set(phase="ingame", hero_id="1", offer=None, evaluation=None)
        entered, release = threading.Event(), threading.Event()
        evaluate = upstream.evaluate
        errors = []

        def paused_evaluate(*args, **kwargs):
            result = evaluate(*args, **kwargs)
            entered.set()
            if not release.wait(3):
                raise AssertionError("test evaluation barrier timed out")
            return result

        def evaluate_first_offer():
            try:
                engine._reevaluate({"slots": ["1097", "1318", None]})
            except Exception as error:
                errors.append(error)

        with patch.object(upstream, "evaluate", side_effect=paused_evaluate):
            worker = threading.Thread(target=evaluate_first_offer, daemon=True)
            worker.start()
            try:
                self.assertTrue(entered.wait(3))
                c.reset_session()
            finally:
                release.set()
                worker.join(timeout=3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        self.assertIsNone(engine.state["offer"])
        self.assertEqual(c.session.snapshot()["offer"], [])

    def test_ocr_only_game_exit_clears_session(self):
        c = self.controller
        self._observe_offer(["1030", "1097", None])
        c.confirm_augment("1030")
        c.set_items(["3118"])
        previous = c.session.snapshot()["session_id"]
        c.engine._set(phase="client", hero_id=None, offer=None, evaluation=None)
        c.engine.snapshot()
        after = c.session.snapshot()
        self.assertNotEqual(after["session_id"], previous)
        self.assertEqual(after["confirmed_augments"], [])
        self.assertEqual(after["items"], [])

    def test_true_game_id_change_clears_prior_context(self):
        c = self.controller
        c._apply_live_state(self._lcu(), {"game_time": 600, "items": ["3118"], "gold": 10})
        c.confirm_augment("1030")
        c.set_offer(["1097", None, "1318"])
        previous = c.session.snapshot()["session_id"]
        c._apply_live_state(self._lcu("game2"), {"game_time": 20, "items": [], "gold": 1400})
        after = c.session.snapshot()
        self.assertNotEqual(after["session_id"], previous)
        self.assertEqual(after["game_id"], "game2")
        self.assertEqual(after["confirmed_augments"], [])
        self.assertEqual(after["offer"], [])
        self.assertEqual(after["items"], [])
        self.assertEqual(after["gold"], 1400)

    def test_live_roster_keeps_stable_client_identity(self):
        c = self.controller
        lcu = self._lcu()
        lcu.update(region="test-region", identity={"id": "puuid-1", "name": "本人"},
                   participants=[{"id": "puuid-1", "name": "本人", "team": "100"}])
        c._apply_live_state(lcu, {"game_time": 30, "participants": [{"name": "本人"}]})
        after = c.session.snapshot()
        self.assertEqual(after["participants"][0]["id"], "puuid-1")
        self.assertEqual(after["participants"][0]["region"], "test-region")
        self.assertEqual(after["player_identity"]["id"], "puuid-1")

    def test_old_poll_result_after_reset_is_ignored(self):
        c = self.controller
        jobs = []
        c.lcu = object()
        with patch.object(c, "_job", side_effect=lambda key, work, done: jobs.append(done)):
            c._poll_clients()
        c.reset_session()
        before = c.session.snapshot()
        jobs[0]({"lcu": self._lcu(), "live": {"gold": 9999}}, None)
        self.assertEqual(c.session.snapshot(), before)

    def test_old_image_result_after_manual_edit_is_ignored(self):
        c = self.controller
        c.set_offer(["1030", None, "1097"])
        jobs = []
        with patch.object(c, "_job", side_effect=lambda key, work, done: jobs.append(done)):
            c.scan_image("unused-test-image.png")
        c.set_offer(["1318", "1030", None])
        jobs[0](["1097", "1318", "1030"], None)
        self.assertEqual(c.session.snapshot()["offer"], ["1318", "1030", None])

    def test_live_only_match_holds_data_version(self):
        c = self.controller
        self.assertFalse(c.engine.observing)
        c._apply_live_state(self._lcu(), {"game_time": 30})
        self.assertTrue(c.catalog.store.hold())

    def test_manual_refresh_uses_manual_data_update_path(self):
        c = self.controller
        with patch.object(c.catalog.store, "sync_data", return_value=False) as sync:
            c.catalog.refresh()
        sync.assert_called_once_with(force=True, manual=True)

    def test_controller_and_engine_evaluation_share_refresh_lock_order(self):
        c = self.controller
        state = threading.local()
        c.catalog.lock = LockOrderRecorder("catalog", state)
        c.catalog.store._lock = LockOrderRecorder("store", state)
        c.set_offer(["1097", "1318", None])
        c.snapshot()
        self._observe_offer(["1097", "1318", None])
        # Exercise the same activation lock path without a network request.
        def activate(**kwargs):
            with c.catalog.store.activation_guard():
                return False
        with patch.object(c.catalog.store, "sync_data", side_effect=activate):
            c.catalog.refresh()


if __name__ == "__main__":
    unittest.main()
