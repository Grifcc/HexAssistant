"""Exercise the real controller and native event filter without registering OS keys."""
import ctypes
from ctypes import wintypes
import json
import os
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QByteArray, Qt
from PySide6.QtWidgets import QApplication

from haidou import hotkeys
from haidou.controller import Controller
from haidou.overlay import EquipmentPanel
from haidou.ui import MainWindow


SLOTS = ["1097", "1136", "1044", "1030"]


@pytest.fixture
def control(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path / "recognition"))
    c = Controller(tmp_path, offline=True)
    c.timer.stop()
    monkeypatch.setattr(c.engine, "start", lambda: setattr(c.engine, "observing", True))
    monkeypatch.setattr(hotkeys, "_windows_api", lambda: pytest.fail("unexpected native registration"))
    c.session.set_hero("1")
    c.set_offer(SLOTS)
    yield c
    c.close()
    app.processEvents()


@pytest.mark.parametrize("index", range(4))
def test_slot_and_undo_use_one_offer_even_after_cards_disappear(control, index):
    c = control
    trigger = c.hotkeys.trigger
    trigger("1")
    assert not c.session.snapshot()["confirmed_augments"]
    c.start_observation()
    assert not c.hotkeys._registered
    if index % 2:
        c.session.set_offer([], source="ocr")
    trigger(str(index + 1))
    trigger(str((index + 1) % 4 + 1))
    state = c.session.snapshot()
    assert state["confirmed_augments"] == [SLOTS[index]]
    assert state["last_offer"]["choice"] == SLOTS[index]
    assert state["selection_events"][-1]["offer_id"] == state["last_offer"]["id"]
    c.add_extra_augment("1318")
    trigger("Z")
    assert c.session.snapshot()["confirmed_augments"] == [SLOTS[index]]
    trigger("Z")
    trigger("Z")
    assert not c.session.snapshot()["confirmed_augments"]
    assert not c.session.snapshot()["last_offer"]["choice"]
    trigger("2")
    assert c.session.snapshot()["confirmed_augments"] == [SLOTS[1]]


def test_no_pick_for_blank_missing_already_recorded_or_rerolled_slots(control):
    c = control
    c.start_observation()
    c.set_offer([])
    c.hotkeys.trigger("1")
    c.add_extra_augment("1097")
    c.set_offer(["1097", None, "1044"])
    before = c.session.snapshot()
    for key in ("1", "2", "4", "5"):
        c.hotkeys.trigger(key)
    assert c.session.snapshot() == before
    c.engine._set(offer={"slots": SLOTS, "pending_columns": [False, False, True, False]})
    errors = []
    c.message.connect(errors.append)
    c.hotkeys.trigger("3")
    assert errors and "刷新" in errors[-1]
    assert c.session.snapshot()["confirmed_augments"] == ["1097"]
    assert c.session.snapshot()["offer"][2] is None
    c.reset_session()
    c.hotkeys.trigger("Z")
    c.hotkeys.trigger("1")
    assert c.session.snapshot()["confirmed_augments"] == []


def test_settings_guards_hud_toggle_and_hints(control):
    c = control
    w = MainWindow(c)
    panel = EquipmentPanel(c)
    try:
        assert w.hotkeys_enabled.isChecked()
        c.hotkeys.trigger("H")
        assert panel.expanded
        c.start_observation()
        panel.update_from(c.snapshot())
        assert panel.windowFlags() & Qt.WindowDoesNotAcceptFocus
        assert all(f"[Alt+{i + 1}]" in btn.text() for i, btn in enumerate(panel.offer_buttons))
        c.hotkeys.trigger("H")
        assert not panel.expanded
        c.hotkeys.trigger("1")
        w.hotkeys_enabled.click()
        assert not json.loads((c.home / "preferences.json").read_text("utf-8"))["hotkeys_enabled"]
        panel.update_from(c.snapshot())
        assert all("Alt+" not in btn.text() for btn in panel.offer_buttons)
        c.hotkeys.trigger("H")
        c.hotkeys.trigger("Z")
        assert not panel.expanded and c.session.snapshot()["confirmed_augments"] == ["1097"]
        c.remove_augment("1097")
        c.hotkeys.trigger("1")
        assert not c.session.snapshot()["confirmed_augments"]
        w.hotkeys_enabled.click()
        panel.update_from(c.snapshot())
        assert "[Alt+1]" in panel.offer_buttons[0].text()
        c.hotkeys.trigger("H")
        assert panel.expanded
        c.stop_observation()
        c.hotkeys.trigger("H")
        c.hotkeys.trigger("1")
        assert panel.expanded and not c.session.snapshot()["confirmed_augments"]
    finally:
        w.close()
        w.deleteLater()
        panel.close()


def test_disabled_preference_survives_other_saves_and_restart(control):
    c = control
    c.set_hotkeys_enabled(False)
    c.set_auto_options(False, True)
    c.close()
    other = Controller(c.home, offline=True)
    other.timer.stop()
    try:
        assert not other.hotkeys_enabled and not other.auto_connect and other.auto_opponents
        other.engine.observing = True
        other.set_offer(SLOTS)
        other.hotkeys.trigger("4")
        assert not other.session.snapshot()["confirmed_augments"]
    finally:
        other.close()


def test_win32_registration_conflict_dispatch_and_immediate_release(control, monkeypatch):
    c = control
    api = Mock()
    api.RegisterHotKey.side_effect = lambda hwnd, ident, mods, vk: vk != ord("2")
    monkeypatch.setattr(hotkeys, "_windows_api", lambda: api)
    monkeypatch.setattr(hotkeys, "sys", Mock(platform="win32"))
    monkeypatch.setattr(hotkeys.QGuiApplication, "platformName", staticmethod(lambda: "windows"))
    c.set_hotkeys_enabled(False)
    c.start_observation()
    api.RegisterHotKey.assert_not_called()
    c.set_hotkeys_enabled(True)
    c.start_observation()
    calls = api.RegisterHotKey.call_args_list
    assert len(calls) == 6
    assert [call.args[3] for call in calls] == list(map(ord, "1234ZH"))
    assert all(call.args[0] is None and call.args[2] == 0x4001 for call in calls)
    assert c.hotkeys.unavailable == ("2",)

    def dispatch(ident, key="1", mods=1):
        msg = wintypes.MSG()
        msg.message, msg.wParam = hotkeys.WM_HOTKEY, ident
        msg.lParam = (ord(key) << 16) | mods
        return c.hotkeys.nativeEventFilter(QByteArray(b"windows_dispatcher_MSG"), ctypes.addressof(msg))[0]

    ident = calls[0].args[1]
    assert not dispatch(calls[1].args[1], "2")
    assert not dispatch(ident, "H")
    assert not dispatch(ident, mods=2)
    assert dispatch(ident)
    assert c.session.snapshot()["confirmed_augments"] == ["1097"]
    c.set_hotkeys_enabled(False)
    assert not dispatch(ident)
    assert {call.args for call in api.UnregisterHotKey.call_args_list} == {
        (None, call.args[1]) for call in calls if call.args[3] != ord("2")}
    c.set_hotkeys_enabled(True)
    assert not dispatch(ident)
    c.stop_observation()
    assert api.UnregisterHotKey.call_count == 10
    c.start_observation()
    c.close()
    assert api.UnregisterHotKey.call_count == 15
    c.hotkeys.trigger("Z")
    assert c.session.snapshot()["confirmed_augments"] == ["1097"]
