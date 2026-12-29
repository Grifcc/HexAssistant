"""Privacy, OCR and Win32 regressions without a real client or screen capture."""
import json
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from haidou.context import SessionStore
from haidou.engine import PersonalEngine
from lolhex.config import Settings
from lolhex.engine import Engine
from lolhex.vision import matcher, window


@pytest.fixture
def engine(tmp_path, monkeypatch):
    home = tmp_path / "recognition"
    monkeypatch.setenv("ARAMHEX_HOME", str(home))
    monkeypatch.setattr(PersonalEngine, "_prefetch_hero", lambda *args: None)
    store = SimpleNamespace(resolve_hero=str)
    return PersonalEngine(SimpleNamespace(store=store), SessionStore(), home)


def test_personal_settings_are_ephemeral_and_stop_wakes_all_workers(engine):
    engine.set_hero("1")
    engine.stop()
    assert all(event.is_set() for event in (engine._stop, engine._data_wake, engine._rescan))
    assert not engine.settings.install_id and not engine.settings.send_usage
    assert not engine.settings.check_data_updates and not engine.settings.debug_mode
    assert engine.settings.overlay_on_demand
    assert not (engine.home / "config.json").exists()


def test_debug_flag_and_disabled_usage_id_are_never_serialized(tmp_path):
    path = tmp_path / "config.json"
    settings = Settings(debug_mode=True)
    assert settings.debug_mode and settings.save(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert not data["send_usage"] and "install_id" not in data and "debug_mode" not in data
    restored = Settings.load(path)
    assert not restored.install_id and not restored.debug_mode


def test_legacy_telemetry_defaults_cannot_reenable_usage_or_recreate_an_id(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"send_usage":true,"install_id":"0123456789abcdef","debug_mode":true}', encoding="utf-8")
    settings = Settings.load(path)
    assert not settings.send_usage and not settings.install_id and not settings.debug_mode
    assert settings.save(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["send_usage"] is False and "install_id" not in data and "debug_mode" not in data


def test_non_debug_shots_skip_capture_and_personal_override(engine, monkeypatch):
    rect = window.Rect(0, 0, 100, 100)
    grab = Mock(side_effect=AssertionError("unexpected capture"))
    monkeypatch.setattr("lolhex.vision.capture.grab", grab)
    Engine._save_offer_shot(engine, rect)
    grab.assert_not_called()
    assert not (engine.home / "shots").exists()
    save = Mock()
    monkeypatch.setattr(Engine, "_save_offer_shot", save)
    engine._save_offer_shot(rect)
    save.assert_not_called()
    engine.settings.debug_mode = True
    engine._save_offer_shot(rect)
    save.assert_called_once_with(rect)


@pytest.mark.parametrize("debug", [False, True])
def test_vision_only_requests_shot_for_debug_offer(engine, monkeypatch, debug):
    rect = window.Rect(0, 0, 1280, 720)
    monkeypatch.setattr("cv2.setNumThreads", lambda count: None)
    monkeypatch.setattr(window, "find_game_window", lambda: 7)
    monkeypatch.setattr(window, "client_rect", lambda _: rect)
    monkeypatch.setattr(window, "is_foreground", lambda _: True)
    engine.settings.debug_mode = debug
    engine._set(phase="ingame")
    engine._sync_vision_thread = Mock()
    engine._sync_augment_tables = Mock()
    engine._detector = Mock()
    engine._detector.calibrated_for.return_value = False
    engine._rescan.set()
    engine._stop = Mock()
    engine._stop.is_set.side_effect = [False, True]
    engine._observed_scan = Mock(return_value=object())
    engine._on_offer = Mock()
    engine._save_offer_shot = Mock()
    engine._vision_run()
    engine._on_offer.assert_called_once_with(engine._observed_scan.return_value)
    assert engine._save_offer_shot.call_count == int(debug)


def test_rescan_invalidates_tracking_under_detector_lock(engine):
    class Detector:
        _track_lock = threading.Lock()

        def __setattr__(self, key, value):
            assert self._track_lock.locked()
            super().__setattr__(key, value)

    engine._detector = Detector()
    engine.rescan()
    assert engine._detector._last_fp is None and engine._rescan.is_set()


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("strict", [False, True])
def test_bang_pair_is_independent_of_table_order(monkeypatch, reverse, strict):
    monkeypatch.setattr(matcher, "_feature", lambda key: strict)
    names = [("1322", ["罪恶快感", "罪恶 快感"]), ("3004", "罪恶快感！")]
    m = matcher.NameMatcher(dict(reversed(names) if reverse else names))
    for title, aid in [("罪恶快感", "1322"), ("罪恶快感!", "3004"), ("罪恶快感！", "3004")]:
        assert m.match(title) == (aid, 100.0)
        assert m.exact(title) == aid
    assert m.match("罪误快感")[0] == (None if strict else "1322")
    assert m.match("罪误快感！")[0] == "3004"


@pytest.fixture
def user32(monkeypatch):
    api = Mock()
    monkeypatch.setattr(window, "IS_WINDOWS", True)
    monkeypatch.setattr(window.ctypes, "windll", SimpleNamespace(user32=api), raising=False)
    return api


def test_rclient_requires_verified_league_ux_image(monkeypatch, user32):
    def identify(hwnd, ref):
        ref._obj.value = hwnd + 1
        return 1

    images = {11: "RiotClientUx.exe", 21: None, 31: r"C:\游戏\LeagueClientUX.EXE"}
    monkeypatch.setattr("haidou.providers._process_image_path", images.get)
    user32.GetWindowThreadProcessId.side_effect = identify
    user32.FindWindowExW.side_effect = [10, 20, 30]
    assert window.find_client_window() == 30
    user32.FindWindowExW.assert_called_with(None, 20, "RCLIENT", None)
    user32.FindWindowExW.side_effect = [10, 20, 0]
    assert window.find_client_window() == 0


def test_dead_companions_are_pruned_on_access(monkeypatch, user32):
    alive = {2, 3, 4}
    user32.IsWindow.side_effect = alive.__contains__
    monkeypatch.setattr(window, "_companions", {1, 2, 3})
    monkeypatch.setattr(window, "_last_other", 0)
    window.add_companion(4)
    assert window._companions == {2, 3, 4}
    alive.remove(2)
    user32.GetForegroundWindow.return_value = 9
    assert window.is_foreground(9)
    assert window._companions == {3, 4}
    alive.remove(3)
    other = window.TopWindow(3, 12, window.Rect(0, 0, 100, 100))
    assert window.covering([other], 50, 50, 10, 11) == other
    assert window._companions == {4}
