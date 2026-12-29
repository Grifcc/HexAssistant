"""Live 2999 polling must not depend on readable LCU credentials."""
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
import requests
from PySide6.QtWidgets import QApplication

from haidou.controller import Controller
from haidou.engine import PersonalEngine
from haidou.providers import ProviderError


@pytest.fixture
def controller(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path / "recognition"))
    monkeypatch.setattr(PersonalEngine, "_prefetch_hero", lambda *args: None)

    def no_network(*args, **kwargs):
        raise AssertionError("This test must not contact a real client")

    monkeypatch.setattr(requests.Session, "request", no_network)
    c = Controller(tmp_path, offline=False)
    c.timer.stop()
    c._last_poll = -1e12
    monkeypatch.setattr(c.engine, "snapshot", lambda: {"vision": {}, "game_window": False})
    jobs = []

    def immediate(key, work, done=None):
        jobs.append(key)
        result = work()
        if done:
            done(result, None)

    monkeypatch.setattr(c, "_job", immediate)
    yield c, jobs
    c.close()
    c.executor.shutdown(wait=True, cancel_futures=True)
    c.repo.close()
    assert app is QApplication.instance()


def test_observing_without_lcu_reads_live_inventory_and_keeps_lcu_error(controller, monkeypatch):
    c, jobs = controller
    c.engine.observing = True
    assert c.lcu is None and not c._connected
    lcu_error = "检测到客户端，但连接信息不可读"
    c.connection["lcu"] = lcu_error
    reads = []

    def read_live():
        reads.append(True)
        return {"phase": "ingame", "source": "live", "champion_id": "1",
                "items": ["3020", "3089"], "gold": 1234.5, "level": 11,
                "game_time": 267.0, "participants": []}

    monkeypatch.setattr(c.live, "read", read_live)
    c._tick()
    state = c.session.snapshot()
    assert reads == [True] and jobs == ["poll"]
    assert state["items"] == ["3020", "3089"]
    assert state["gold"] == 1234.5 and state["level"] == 11
    assert state["game_time"] == 267.0 and state["phase"] == "ingame"
    assert c.connection["lcu"] == lcu_error
    assert "已连接" in c.connection["live"]


def test_stopped_observation_without_lcu_does_not_poll(controller, monkeypatch):
    c, jobs = controller
    c.engine.observing = False
    assert c.lcu is None and not c._connected

    def unexpected_read():
        raise AssertionError("Stopped observation must not poll Live")

    monkeypatch.setattr(c.live, "read", unexpected_read)
    c._tick()
    assert jobs == []


def test_offline_mode_blocks_auto_poll_even_when_observing(controller, monkeypatch):
    c, jobs = controller
    c.offline = True
    c.engine.observing = True
    c._connected = True

    def unexpected_read():
        raise AssertionError("Offline mode must not poll any provider")

    c.lcu = SimpleNamespace(current_state=unexpected_read)
    monkeypatch.setattr(c.live, "read", unexpected_read)
    c._tick()
    assert jobs == []


def test_live_unavailable_does_not_erase_lcu_failure_or_invent_inventory(controller, monkeypatch):
    c, jobs = controller
    c.engine.observing = True
    c.connection["lcu"] = "检测到客户端，但连接信息不可读"
    c.session.set_items(["3020"])
    c.session.set_gold(800)

    def unavailable():
        raise ProviderError("本局接口暂不可用")

    monkeypatch.setattr(c.live, "read", unavailable)
    c._tick()
    state = c.session.snapshot()
    assert jobs == ["poll"]
    assert c.connection["lcu"] == "检测到客户端，但连接信息不可读"
    assert c.connection["live"] == "本局接口暂不可用"
    assert state["items"] == ["3020"] and state["gold"] == 800


def test_connected_client_still_polls_when_observation_is_stopped(controller, monkeypatch):
    c, jobs = controller
    c.engine.observing = False
    c._connected = True
    c.lcu = SimpleNamespace(current_state=lambda: {"phase": "client", "client_phase": "Lobby"})
    reads = []

    def no_current_game():
        reads.append(True)
        raise ProviderError("等待进入对局")

    monkeypatch.setattr(c.live, "read", no_current_game)
    c._tick()
    assert jobs == ["poll"] and reads == [True]
    assert "Lobby" in c.connection["lcu"]
