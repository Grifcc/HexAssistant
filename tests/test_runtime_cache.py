"""Exercise the real dashboard / shop / card evaluation paths without client IO."""
import os
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
import requests
from PySide6.QtWidgets import QApplication

from haidou import overlay, recommendation
from haidou.controller import Controller
from haidou.engine import PersonalEngine


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path / "recognition"))
    monkeypatch.setattr(requests.Session, "request", lambda *_a, **_k: pytest.fail("unexpected request"))
    monkeypatch.setattr(PersonalEngine, "_prefetch_hero", lambda *_: None)
    monkeypatch.setattr(overlay, "_native_available", lambda: False)
    win = overlay.win
    monkeypatch.setattr(win, "find_game_window", lambda: 123)
    monkeypatch.setattr(win, "client_rect", lambda _: win.Rect(0, 0, 1920, 1080))
    monkeypatch.setattr(win, "is_foreground", lambda _: True)
    c = Controller(tmp_path, offline=True)
    c.timer.stop()
    hud = overlay.GameOverlay(c)
    hud.timer.stop()
    hud.badges.update_from = Mock()
    hud.champ.update_from = Mock()
    evaluate = Mock(wraps=recommendation.evaluate_offer)
    monkeypatch.setattr(recommendation, "evaluate_offer", evaluate)
    c.engine.observing = True
    c.engine._set(phase="ingame", hero_id="1", offer={"slots": ["1097", "1136", "1044"]})
    yield c, hud, evaluate
    hud.close()
    c.close()
    c.executor.shutdown(wait=True, cancel_futures=True)
    c.repo.close()
    app.processEvents()


def test_one_rating_pass_for_all_surfaces_and_no_idle_rebuilds(runtime, monkeypatch):
    c, hud, evaluate = runtime
    refresh = Mock(wraps=c.snapshot)
    monkeypatch.setattr(c, "snapshot", refresh)
    c.changed.connect(refresh)
    hud._tick()
    c._tick()
    hud._tick()
    assert evaluate.call_count == 1
    assert "★" in hud.panel.offer_buttons[1].text()
    refresh.reset_mock()
    monkeypatch.setattr(c.executor, "submit", lambda run: run())
    for _ in range(6):
        hud._tick()
        c._tick()
        c._job("poll", dict)
    assert evaluate.call_count == 1 and not refresh.called
    c.add_extra_augment("1030")
    hud._tick()
    assert "★" in hud.panel.offer_buttons[0].text() and evaluate.call_count == 2
    c.remove_augment("1030")
    hud._tick()
    assert "★" in hud.panel.offer_buttons[1].text() and evaluate.call_count == 3


def test_cached_results_are_private_and_masked_rerolls_cannot_leak_old_rows(runtime):
    c, hud, evaluate = runtime
    e = c.engine
    first = e.snapshot()["evaluation"]["slots"][0]
    first["reasons"].append("fake")
    assert "fake" not in c.snapshot()["evaluation"]["slots"][0]["reasons"]
    assert "fake" not in e.snapshot()["evaluation"]["slots"][0]["reasons"]
    assert evaluate.call_count == 1
    e._set(offer={"slots": ["1097", "1136", "1044"], "pending_columns": [True, False, False]},
           evaluation={"slots": [{"item_hint": {"note": "old"}}]})
    hud._tick()
    masked = hud.badges.update_from.call_args.args[0]["evaluation"]["slots"][0]
    assert masked["id"] is None and "item_hint" not in masked
    assert not hud.panel.offer_buttons[0].isEnabled()
    assert evaluate.call_count == 2
    e._set(offer={"slots": ["1030", "1136", "1044"]})
    hud._tick()
    assert hud.panel.offer_buttons[0].property("augmentId") == "1030"
    e._set(offer=None, evaluation=None)
    hud._tick()
    assert hud.badges.update_from.call_args.args[0]["evaluation"] is None
    assert "最近" in hud.panel.offer_heading.text()
    e.sync_offer(reroll=True)
    hud._tick()
    assert not hud.panel.offer_heading.isVisible()


def test_geometry_and_foreground_refresh_even_when_ratings_unchanged(runtime, monkeypatch):
    c, hud, evaluate = runtime
    hud._tick()
    rect = overlay.win.Rect(-1600, 50, 1600, 900)
    monkeypatch.setattr(overlay.win, "client_rect", lambda _: rect)
    c.engine._set(offer={"slots": ["1097", "1136", "1044"], "boxes": [(1, 2, 3, 4)] * 3})
    hud._tick()
    assert hud.panel._target == rect
    assert hud.badges.update_from.call_args.args[0]["offer"]["boxes"][0] == (1, 2, 3, 4)
    monkeypatch.setattr(overlay.win, "is_foreground", lambda _: False)
    hud._tick()
    assert not hud.panel.isVisible()
    monkeypatch.setattr(overlay.win, "is_foreground", lambda _: True)
    hud._tick()
    assert hud.panel.isVisible() and evaluate.call_count == 1


def test_clock_gold_band_and_data_activation_invalidate_via_session_or_store(runtime, monkeypatch):
    c, hud, evaluate = runtime
    c.add_extra_augment("1030")
    c.session.update_live({"gold": 1000, "game_time": 50})
    hud._tick()
    estimate = c.snapshot()["equipment"][0]["wait_seconds"]
    c.session.update_live({"gold": 1200, "game_time": 60})
    hud._tick()
    assert c.snapshot()["equipment"][0]["wait_seconds"] < estimate
    c.set_band("high")
    hud._tick()
    assert evaluate.call_count == 3
    store = c.catalog.store
    monkeypatch.setattr(store.dataset, "revision", "other")
    hud._tick()
    assert evaluate.call_count == 4 and "尤里卡" in hud.panel.offer_buttons[0].toolTip()
    monkeypatch.setattr(store, "_personal_static", {**store.static, "patch": "16.25"})
    hud._tick()
    assert evaluate.call_count == 5 and "尤里卡" not in hud.panel.offer_buttons[0].toolTip()
    assert not c.snapshot()["evaluation"]["rule_coverage"]["enabled"]
