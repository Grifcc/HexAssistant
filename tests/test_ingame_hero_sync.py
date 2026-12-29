"""Synthetic selection, client and Live observations. Never contact a real game."""
import json
import os
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
import requests
from PySide6.QtWidgets import QApplication

from haidou import overlay
from haidou.controller import Controller
from haidou.engine import PersonalEngine


@pytest.fixture
def control(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path / "recognition"))
    monkeypatch.setattr(requests.Session, "request", lambda *_a, **_k: pytest.fail("unexpected network"))
    monkeypatch.setattr(PersonalEngine, "_prefetch_hero", Mock())
    (tmp_path / "preferences.json").write_text(json.dumps({"hero_id": "800"}), encoding="utf-8")
    c = Controller(tmp_path, offline=True)
    c.timer.stop()
    c.engine.observing = True
    yield c
    c.close()
    c.executor.shutdown(wait=True, cancel_futures=True)
    c.repo.close()
    app.processEvents()


def game(hid="876", gid="first"):
    return {"phase": "ingame", "client_phase": "InProgress", "source": "lcu",
            "champion_id": hid, "game_id": gid}


def test_champ_select_retains_ratings_without_the_shop_overlay(control, monkeypatch):
    e = control.engine
    assert e.state["hero_id"] == "800" and not e._manual_hero
    e._set(phase="client", champ_select={"cards": [{"hero_id": "876"}]})
    rect = overlay.win.Rect(0, 0, 1024, 576)
    monkeypatch.setattr(overlay, "_native_available", lambda: False)
    monkeypatch.setattr(overlay.win, "find_game_window", lambda: 0)
    monkeypatch.setattr(overlay.win, "find_client_window", lambda: 7)
    monkeypatch.setattr(overlay.win, "client_rect", lambda h: rect)
    monkeypatch.setattr(overlay.win, "is_foreground", lambda h: h == 7)
    hud = overlay.GameOverlay(control)
    hud.timer.stop()
    champ = Mock()
    monkeypatch.setattr(hud.champ, "update_from", champ)
    monkeypatch.setattr(hud.badges, "update_from", Mock())
    try:
        hud._tick()
        assert champ.call_args.args[1:] == (rect, 7)
        assert not hud.panel.isVisible()
        assert control.session.snapshot()["champion_id"] is None
        e._apply_champ_select({"mine": "876", "bench": [], "team": []})
        hud._tick()
        assert not hud.panel.isVisible()
        assert control.session.snapshot()["champion_id"] == "876"
    finally:
        hud.close()


def test_lcu_beats_possession_and_repeated_polls_do_not_prefetch(control, monkeypatch):
    c = control
    spy = Mock(wraps=c.engine._set_hero_auto)
    monkeypatch.setattr(c.engine, "_set_hero_auto", spy)
    live = {"champion_id": "1", "gold": 1400, "phase": "ingame", "source": "live"}
    c._apply_live_state(game(), live)
    c.confirm_augment("1318")
    session = c.session.snapshot()["session_id"]
    for state in [game(), {}, game(None), game()]:
        c._apply_live_state(state, live)
        assert c.engine.snapshot()["hero_id"] == "876"
        s = c.session.snapshot()
        assert s["champion_id"] == "876" and s["sources"]["champion_id"]["source"] == "lcu"
        assert s["confirmed_augments"] == ["1318"] and s["session_id"] == session
    spy.assert_called_once_with("876", "lcu")
    assert not c.engine._manual_hero


def test_live_is_provisional_and_in_game_correction_keeps_the_pick(control):
    c = control
    c._apply_live_state({}, {"phase": "ingame", "champion_name": "Annie", "items": ["3118"]})
    assert c.session.snapshot()["champion_id"] == "1"
    c.set_offer(["1318", "1030", "1097"])
    c.confirm_augment("1318")
    before = c.session.snapshot()
    c._apply_live_state({}, {"phase": "ingame", "champion_name": "Mel"})
    assert c.session.snapshot()["champion_id"] == "1"
    c._apply_live_state(game(), {})
    after = c.session.snapshot()
    assert after["champion_id"] == "876"
    for key in ("session_id", "offer_id", "last_offer", "items", "confirmed_augments"):
        assert after[key] == before[key]
    c.set_hero("22")
    c._apply_live_state(game(), {"champion_name": "Lillia", "gold": 300})
    manual = c.session.snapshot()
    assert manual["champion_id"] == "22" and manual["gold"] == 300
    assert c.engine.snapshot()["hero_id"] == "22" and c.engine._manual_hero
    assert manual["confirmed_augments"] == ["1318"] and manual["session_id"] == before["session_id"]
    c._apply_live_state(game(gid="new"), {})
    assert c.session.snapshot()["session_id"] != before["session_id"]
    assert c.session.snapshot()["confirmed_augments"] == []
    assert c.engine.state["hero_id"] == "876" and not c.engine._manual_hero


def test_selection_swaps_remain_real_changes_and_exit_drops_old_hero(control):
    c = control
    selecting = {"client_phase": "ChampSelect", "phase": "champ_select"}
    c._apply_live_state({**selecting, "champion_id": "1"}, {})
    c.confirm_augment("1030")
    previous = c.session.snapshot()["session_id"]
    c._apply_live_state({**selecting, "champion_id": "876"}, {})
    assert c.session.snapshot()["session_id"] != previous and not c.session.snapshot()["confirmed_augments"]
    c._apply_live_state(game(), {})
    c._apply_live_state({"client_phase": "EndOfGame", "phase": "client", "champion_id": "876"}, {})
    assert c.session.snapshot()["champion_id"] is None and c.engine.state["hero_id"] is None


def test_missing_slot_clears_saved_champion_and_late_data_fills_it(control):
    c = control
    c._apply_live_state({"client_phase": "ChampSelect", "phase": "champ_select"}, {})
    assert c.session.snapshot()["champion_id"] is None
    c._apply_live_state({"phase": "ingame"}, {"champion_name": "含羞蓓蕾"})
    assert c.session.snapshot()["champion_id"] == "876"
    c._apply_live_state(game(), {})
    c.engine._apply_champ_select({"mine": "1", "bench": [], "team": []})
    assert c.engine.snapshot()["hero_id"] == "876"
