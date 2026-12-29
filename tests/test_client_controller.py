"""Connection controls with fake local providers and deterministic job ordering."""
import os
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
import requests
from PySide6.QtWidgets import QApplication, QFileDialog

from haidou.controller import Controller
from haidou.providers import ProviderError
from haidou.ui import MainWindow


def client():
    provider = Mock()
    provider.connect.return_value = {"status": "connected", "message": "已连接本机客户端"}
    provider.current_state.return_value = {
        "client_phase": "Lobby", "phase": "client", "identity": {"id": "synthetic"},
        "participants": [{"id": "synthetic"}],
    }
    return provider


@pytest.fixture
def harness(tmp_path, monkeypatch, request):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path / "recognition"))
    monkeypatch.setattr(requests.Session, "request", lambda *a, **k: pytest.fail("unexpected network"))
    factory = Mock(return_value=client())
    monkeypatch.setattr("haidou.controller.LcuProvider", factory)
    c = Controller(tmp_path, offline=getattr(request, "param", False))
    c.timer.stop()
    monkeypatch.setattr(c.live, "read", Mock(side_effect=ProviderError("等待进入对局")))
    # Keep the actual pending keys and completion callbacks, but choose which
    # background operation finishes first without sleeps or real threads.
    jobs = []
    monkeypatch.setattr(c.executor, "submit", jobs.append)
    win = MainWindow(c)
    yield c, win, factory, jobs
    win.close()
    win.deleteLater()
    c.close()
    c.executor.shutdown(wait=True, cancel_futures=True)
    c.repo.close()
    app.processEvents()


def test_poll_does_not_block_connect_and_failed_attempt_allows_retry(harness, monkeypatch):
    c, win, factory, jobs = harness
    c.engine.observing = True
    c._poll_clients()
    assert c.snapshot()["busy"] and win.connect_button.isEnabled()
    path = "D:/游戏 目录/英雄联盟"
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: path)
    win.choose_dir.click()
    first, second = client(), client()
    first.connect.return_value = {"status": "unavailable", "message": "客户端连接信息不可读"}
    factory.side_effect = [first, second]
    win.connect_button.click()
    c.connect_client()
    factory.assert_called_once_with(path)
    assert not win.connect_button.isEnabled() and not win.lockfile_edit.isEnabled()
    assert "正在连接" in win.connection_detail.text()
    jobs.pop(1)()
    first.close.assert_called_once()
    assert win.connect_button.isEnabled() and win.lockfile_edit.isEnabled()
    assert win.toast.text() == win.sidebar_status.text() == c.connection["lcu"] == "客户端连接信息不可读"
    jobs.pop(0)()
    assert "不可读" in win.connection_detail.text()
    win.lockfile_edit.clear()
    win.lockfile_edit.returnPressed.emit()
    factory.assert_called_with("")
    jobs.pop(0)()
    assert c.lcu is second and win.connect_button.isEnabled()
    jobs.pop(0)()
    assert "Lobby" in win.connection_detail.text()
    assert "等待进入对局" in win.connection_detail.text()
    assert "已连接" in win.toast.text()


def test_retry_recovers_and_repeated_failure_drops_only_lcu(harness):
    c, win, factory, jobs = harness
    provider = factory.return_value
    c.connect_client()
    jobs.pop(0)()
    jobs.pop(0)()
    assert c.session.snapshot()["player_identity"]
    provider.current_state.side_effect = ProviderError("客户端超时")
    c._poll_clients()
    jobs.pop(0)()
    assert not c.snapshot()["connected"] and win.connect_button.isEnabled()
    assert not win.history_sync.isEnabled() and win.history_query.isEnabled()
    assert "正在重试" in win.sidebar_status.text() and "已连接" not in win.sidebar_status.text()
    c.refresh_history()
    assert not jobs
    provider.current_state.side_effect = None
    c._last_poll = -1e10
    c._tick()
    jobs.pop(0)()
    assert c.snapshot()["connected"] and "已恢复" in win.sidebar_status.text()
    assert win.history_sync.isEnabled()
    c.engine.observing = True
    c.live.read.side_effect = None
    c.live.read.return_value = {"phase": "ingame", "gold": 1300, "source": "live"}
    provider.current_state.side_effect = ProviderError("客户端超时")
    for _ in range(c.MAX_POLL_FAILURES):
        assert c.lcu is provider
        c._poll_clients()
        jobs.pop(0)()
    provider.close.assert_called_once()
    assert c.lcu is None and not c.snapshot()["connected"]
    assert c.session.snapshot()["player_identity"] is None
    assert c.session.snapshot()["participants"] == []
    assert c.session.snapshot()["gold"] == 1300 and "已连接" in c.connection["live"]
    assert "已断开" in win.sidebar_status.text() and win.connect_button.isEnabled()
    c._poll_clients()
    jobs.pop(0)()
    assert "已断开" in c.connection["lcu"]
    factory.assert_called_once()
    factory.return_value = client()
    win.connect_button.click()
    jobs.pop(0)()
    assert c.snapshot()["connected"]


def test_old_poll_and_history_cannot_restore_previous_identity(harness, monkeypatch):
    c, win, factory, jobs = harness
    old = factory.return_value
    old.recent_matches.return_value = [{"id": "stale"}]
    write = Mock(return_value=True)
    monkeypatch.setattr(c.repo, "upsert_match", write)
    c.connect_client()
    jobs.pop(0)()
    jobs.pop(0)()
    c._poll_clients()
    c.refresh_history()
    assert win.connect_button.isEnabled()
    factory.return_value = client()
    win.connect_button.click()
    old.close.assert_called_once()
    assert c.session.snapshot()["player_identity"] is None
    jobs.pop(0)()
    assert "正在连接" in win.connection_detail.text()
    jobs.pop(1)()
    jobs.pop(0)()
    write.assert_not_called()
    assert c.lcu is factory.return_value and c.session.snapshot()["player_identity"] is None
    assert win.toast.text() == "已连接本机客户端"


@pytest.mark.parametrize("harness", [True], indirect=True)
def test_offline_disables_client_actions_without_blocking_local_search(harness):
    c, win, factory, jobs = harness
    assert "离线模式" in win.connection_detail.text()
    assert not any(control.isEnabled() for control in (
        win.lockfile_edit, win.choose_dir, win.choose_file, win.connect_button, win.history_sync,
    ))
    assert win.history_query.isEnabled()
    c.connect_client()
    factory.assert_not_called()
    assert not jobs


def test_close_cancels_pending_connect_and_ignores_its_result(harness):
    c, _, factory, jobs = harness
    c.connect_client()
    c.close()
    factory.return_value.close.assert_called_once()
    jobs.pop(0)()
    assert not jobs and c.lcu is None


def test_unexpected_errors_do_not_show_raw_client_exceptions(harness):
    c, win, factory, jobs = harness
    factory.return_value.connect.side_effect = RuntimeError("sensitive-input")
    c.connect_client()
    jobs.pop(0)()
    assert "sensitive-input" not in win.toast.text() + win.connection_detail.text() + win.sidebar_status.text()
    assert win.connect_button.isEnabled()
