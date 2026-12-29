"""Exercise the real LCU parser, controller jobs and widgets with synthetic HTTP replies."""
import ast
import os
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import urlsplit

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
import requests
from PySide6.QtWidgets import QApplication, QCheckBox, QPushButton

from haidou.controller import Controller
from haidou.providers import LcuProvider, RIOT_CA, _LocalHTTPS
from haidou.ui import MainWindow


ME = {"id": "owner", "name": "当前玩家#CN1", "region": "CN"}
RIVAL = {"id": "opponent", "name": "对手甲#CN2", "region": "CN"}
GAME = {"phase": "ingame", "client_phase": "InProgress", "game_id": "active",
        "identity": ME, "region": "CN", "participants": [
            {**ME, "team": "100", "champion_id": "1"},
            {**RIVAL, "team": "200", "champion_id": "22"}]}


def reply(url, **options):
    route = urlsplit(url)
    assert (route.scheme, route.netloc) == ("https", "127.0.0.1:51123")
    assert options["verify"] == str(RIOT_CA) and not options["allow_redirects"]
    if route.path == "/lol-summoner/v1/summoners":
        assert options["params"] == {"name": RIVAL["name"]}
        body = [{"puuid": RIVAL["id"], "gameName": "对手甲", "tagLine": "CN2"}]
    else:
        target = route.path.split("/")[-2]
        assert route.path == f"/lol-match-history/v1/products/lol/{target}/matches"
        count = options["params"]["endIndex"] + 1
        marker = f"sample-{target}-{count}"
        body = {"games": {"games": [{"gameId": marker, "queueId": 2400, "participants": [
            {"puuid": ME["id"], "name": ME["name"], "championId": 1, "teamId": 100, "win": False},
            {"puuid": RIVAL["id"], "name": RIVAL["name"], "championId": 22, "teamId": 200,
             "win": True, "kills": 5, "deaths": 2, "assists": 9}]}]}}
    return SimpleNamespace(status_code=200, content=b"", json=lambda: body)


@pytest.fixture
def client(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path / "recognition"))
    monkeypatch.setattr(requests.Session, "request", lambda *a, **kw: pytest.fail("unexpected network"))
    monkeypatch.setattr("haidou.engine.PersonalEngine._prefetch_hero", Mock())
    c = Controller(tmp_path)
    c.timer.stop()
    jobs = []
    monkeypatch.setattr(c.executor, "submit", jobs.append)
    provider = LcuProvider()
    provider.identity = dict(ME)
    provider.region = ME["region"]
    http = Mock()
    http.get.side_effect = reply
    provider._client = _LocalHTTPS(51123, session=http)
    provider.recent_matches = Mock(wraps=provider.recent_matches)
    c.lcu, c._connected, c.account = provider, True, dict(ME)
    c._apply_live_state(GAME, {})
    yield c, jobs, http
    c.close()
    app.processEvents()


def assert_no_storage(home):
    for path in home.rglob("*"):
        if path.is_file():
            assert path.suffix.lower() not in (".sqlite", ".sqlite3", ".db")
            if path.suffix.lower() == ".json":
                assert path.name == "preferences.json"
            data = path.read_bytes()
            for marker in (b"sample-owner", b"sample-opponent", RIVAL["name"].encode()):
                assert marker not in data


def populate(c, jobs):
    c.refresh_history()
    jobs.pop(0)()
    assert c.repo.get_match("sample-owner-20")
    live = c.snapshot()["opponents"][0]["key"]
    selected = c.saved_opponents(c.history_rows()[0]["key"])[0]["key"]
    for key in (live, selected):
        c.query_opponent(key)
        jobs.pop(0)()
        assert c.opponent_matches(key)[0]["match_id"] == "sample-opponent-10"
    return live, selected


def test_history_and_opponents_are_read_only_and_never_mix(client, tmp_path):
    c, jobs, http = client
    assert_no_storage(tmp_path)
    populate(c, jobs)
    assert [call.kwargs["params"] for call in http.get.call_args_list] == [
        {"begIndex": 0, "endIndex": 19}, {"begIndex": 0, "endIndex": 9}, {"begIndex": 0, "endIndex": 9}]
    assert [m["match_id"] for m in c.history_rows()] == ["sample-owner-20"]
    assert c.personal_archive()["losses"] == 1 and not c.repo.get_match("sample-opponent-10")
    row = c.snapshot()["opponents"][0]
    assert (row["wins"], row["losses"], row["win_rate"], row["kda"]) == (1, 0, 1.0, 7.0)
    assert_no_storage(tmp_path)
    c.close()
    assert_no_storage(tmp_path)


def test_new_search_replaces_batch_and_failure_does_not_restore_it(client):
    c, jobs, _ = client
    live, selected = populate(c, jobs)
    revision = c.history_revision
    c.refresh_history(RIVAL["name"])
    assert not c.history_rows() and not c.opponent_matches(selected)
    jobs.pop(0)()
    c.lcu.recent_matches.assert_called_with(RIVAL["name"], limit=20)
    assert c.history_revision == revision + 1
    assert c.status_text == "实时获取完成：客户端接口返回 1 场战绩（仅当前会话展示，不落盘缓存）"
    assert [m["match_id"] for m in c.history_rows()] == ["sample-opponent-20"]
    assert not c.repo.get_match("sample-owner-20") and not c.opponent_history.saved
    assert c.personal_archive()["wins"] == 1 and c.opponent_matches(live)
    c.lcu.recent_matches.side_effect = RuntimeError("sensitive-input")
    c.refresh_history()
    jobs.pop(0)()
    assert not c.history_rows() and not c.personal_archive()["total_games"]
    assert "sensitive-input" not in c.status_text


@pytest.mark.parametrize("boundary", ["reset", "disconnect", "timeout", "switch", "end", "next", "close"])
def test_lifetime_boundaries_clear_all_history(client, boundary):
    c, jobs, _ = client
    keys = populate(c, jobs)
    if boundary == "reset":
        c.reset_session()
    elif boundary == "disconnect":
        c._disconnect_lcu()
    elif boundary == "timeout":
        c._update_lcu_status({}, "超时")
    elif boundary == "switch":
        c._update_lcu_status({"identity": {"id": "second"}, "region": "CN"}, None)
    elif boundary == "end":
        c._apply_live_state({**GAME, "client_phase": "EndOfGame"}, {"phase": "ingame", "game_time": 400})
    elif boundary == "next":
        c._apply_live_state({**GAME, "game_id": "next", "participants": []}, {})
    else:
        c.close()
    assert not c.repo.list_matches() and not c.repo.get_match("sample-owner-20")
    assert not c.opponent_history.live and not c.opponent_history.saved and not c.opponent_history._queue
    assert not any(c.opponent_matches(key) for key in keys)
    assert not c.personal_archive()["total_games"] and not c.premade_rows()


def test_released_replies_cannot_repopulate_or_unblock_a_new_query(client):
    c, jobs, _ = client
    c.refresh_history()
    c.query_opponent(c.snapshot()["opponents"][0]["key"])
    # Finish both workers without delivering their queued Qt signals yet.
    while jobs:
        thread = Thread(target=jobs.pop(0))
        thread.start()
        thread.join()
    assert c.lcu.recent_matches.call_count == 2 and not c.history_rows()
    c.reset_session()
    c.refresh_history(RIVAL["name"])
    QApplication.processEvents()
    assert c.snapshot()["history_busy"] and not c.history_rows() and not c.opponent_history.live
    jobs.pop(0)()
    assert [m["match_id"] for m in c.history_rows()] == ["sample-opponent-20"]


def test_reset_during_lcu_list_read_cancels_remaining_detail_requests(client):
    c, jobs, http = client

    def reset_during_read(*args, **kwargs):
        c.reset_session()
        return SimpleNamespace(status_code=200, content=b"", json=lambda: [{"gameId": "old"}])

    http.get.side_effect = reset_during_read
    c.refresh_history()
    jobs.pop(0)()
    assert http.get.call_count == 1 and not c.history_rows() and c._connected
    http.get.side_effect = reply
    c.refresh_history()
    jobs.pop(0)()
    assert c.repo.get_match("sample-owner-20")


@pytest.mark.parametrize("kind", ["history", "opponent"])
def test_expired_lcu_credentials_release_both_views_without_waiting_for_poll(client, kind):
    c, jobs, http = client
    live, _ = populate(c, jobs)
    http.get.side_effect = None
    http.get.return_value = SimpleNamespace(status_code=401)
    if kind == "history":
        c.refresh_history()
    else:
        c.query_opponent(live)
    jobs.pop(0)()
    assert not c._connected and "401" in c.status_text
    assert not c.history_rows() and not c.opponent_history.saved and not c.opponent_history.live


def test_leaving_page_discards_batch_and_pending_query_but_preserves_current_game(client):
    c, jobs, _ = client
    w = MainWindow(c)
    try:
        w.navigation.setCurrentRow(1)
        live, _ = populate(c, jobs)
        w.history_tabs[2].click()
        assert w.rival_matches.rowCount() == 1
        w.navigation.setCurrentRow(0)
        assert not c.history_rows() and not c.opponent_history.saved
        assert c.opponent_matches(live) and not w.history_details._players
        assert not w.rival_matches.rowCount() and not w.history_table.rowCount()
        w.navigation.setCurrentRow(1)
        w.history_sync.click()
        w.navigation.setCurrentRow(2)
        jobs.pop(0)()
        assert not c.history_rows() and not c.snapshot()["history_busy"] and c.opponent_matches(live)
    finally:
        w.close()
        w.deleteLater()


def test_query_controls_filter_without_network_and_release_hidden_widgets(client):
    c, jobs, _ = client
    w = MainWindow(c)
    try:
        assert not hasattr(c, "import_history") and not hasattr(c.repo, "import_file")
        assert not hasattr(w, "_import_history") and not hasattr(w, "all_local")
        assert all("导入 JSON" not in b.text() for b in w.findChildren(QPushButton))
        assert all("全部本地记录" not in b.text() for b in w.findChildren(QCheckBox))
        w.navigation.setCurrentRow(1)
        assert w.history_sync.text() == "实时查询战绩" and not jobs
        w.history_sync.click()
        jobs.pop(0)()
        assert w.history_table.rowCount() == 1 and w.history_details._players
        w.history_query.setText("不存在")
        w._refresh_history()
        assert not w.history_table.rowCount() and not jobs
        w.history_query.setText(RIVAL["name"])
        w.history_query.returnPressed.emit()
        jobs.pop(0)()
        assert c.lcu.recent_matches.call_count == 2 and w.history_table.rowCount() == 1
        w.history_tabs[3].click()
        assert w.archive.hero_table.rowCount() == 1
        w.history_tabs[2].click()
        w.rival_single.click()
        jobs.pop(0)()
        assert w.rival_matches.rowCount() == 1
        c._disconnect_lcu()
        for table in (w.history_table, w.rival_table, w.rival_matches, w.premade_table,
                      w.archive.hero_table, w.archive.augment_table):
            assert not table.rowCount() and "sample-" not in str(table._signature)
        assert not w.history_details._players and not w.history_details.toPlainText()
        assert not w.history_query.text() and not w.history_query.isUndoAvailable()
        assert not w._history_player and not w._last_snapshot["opponents"]
    finally:
        w.close()
        w.deleteLater()


@pytest.mark.parametrize("state", ["offline", "disconnected", "no_provider"])
def test_connection_required(client, state):
    c, jobs, _ = client
    if state == "offline":
        c.offline = True
    elif state == "disconnected":
        c._connected = False
    else:
        c.lcu = None
    messages = []
    c.message.connect(messages.append)
    c.refresh_history()
    assert messages == ["历史战绩仅通过已连接的本机英雄联盟客户端官方接口实时获取（不保存本地缓存）"]
    assert not jobs


def test_no_sqlite_imports_or_history_database_path():
    for path in Path(__file__).resolve().parents[1].joinpath("app", "haidou").rglob("*.py"):
        source = path.read_text("utf-8")
        assert "history.sqlite3" not in source, path
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                assert not any(a.name.split(".")[0] == "sqlite3" for a in node.names), path
            elif isinstance(node, ast.ImportFrom):
                assert (node.module or "").split(".")[0] != "sqlite3", path
