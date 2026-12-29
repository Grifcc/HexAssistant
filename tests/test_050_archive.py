"""Personal statistics from synthetic local history only."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from haidou.controller import Controller
from haidou.history import Repository
from haidou.ui import MainWindow


ME = {"id": "me", "name": "测试玩家#CN1", "region": "CN"}
OTHER = {"id": "other", "name": ME["name"], "champion_id": "11", "win": False}


def game(mid, hero="1", win=True, augments=("1030",), **fields):
    member = {**ME, "champion_id": hero, "win": win, "augments": list(augments),
              "kills": 3, "deaths": 2, "assists": 5}
    return {"id": mid, "region": "CN", "queue": 2400, "self_player_id": ME["id"],
            "participants": [OTHER, member], **fields}


@pytest.fixture
def repo(tmp_path):
    repository = Repository(tmp_path / "archive.db")
    yield repository
    repository.close()


def test_personal_archive_filters_identity_region_and_queue_without_inventing_losses(repo):
    first = game("a", augments=("1030", "1030", "1004"))
    first["participants"][1]["deaths"] = 0
    for row in (first, {**first, "provider": "lcu"}, game("a", region="EU"),
                game("b", win=False, queue=3270), game("c", hero="22", win=None, augments=("1002",), queue=""),
                game("d", hero="11", augments=("1097",), queue=0), game("classic", queue=450),
                game("foreign", participants=[OTHER]), game("hidden", participants=[{**ME, "isHidden": True}])):
        repo.upsert_match(row)
    stats = repo.personal_archive({**ME, "region": "cn"})
    assert (stats["total_games"], stats["wins"], stats["losses"]) == (4, 2, 1)
    assert stats["win_rate"] == 2 / 3 and stats["avg_kda"] == 32 / 6
    assert stats["hero_stats"] == [
        {"champion_id": "1", "games": 2, "wins": 1, "losses": 1, "win_rate": .5, "kda": 8},
        {"champion_id": "11", "games": 1, "wins": 1, "losses": 0, "win_rate": 1, "kda": 4},
        {"champion_id": "22", "games": 1, "wins": 0, "losses": 0, "win_rate": None, "kda": 4},
    ]
    assert stats["augment_stats"] == [
        {"augment_id": "1030", "games": 2, "wins": 1, "win_rate": .5},
        {"augment_id": "1004", "games": 1, "wins": 1, "win_rate": 1},
        {"augment_id": "1097", "games": 1, "wins": 1, "win_rate": 1},
        {"augment_id": "1002", "games": 1, "wins": 0, "win_rate": None},
    ]
    assert repo.personal_archive({**ME, "id": "different"})["total_games"] == 0


def test_offline_uses_one_history_perspective_per_game_and_all_local_adds_other_queues(repo):
    assert repo.personal_archive() == {"total_games": 0, "wins": 0, "losses": 0, "win_rate": None,
                                       "avg_kda": None, "hero_stats": [], "augment_stats": []}
    repo.upsert_match(game("a", queried_player_id="other"))
    repo.upsert_match(game("b", self_player_id="", queried_player_id="me"))
    repo.upsert_match(game("c", participants=[OTHER]))
    repo.upsert_match(game("d", participants=[OTHER], queue=450))
    assert repo.personal_archive(ME)["total_games"] == 2
    assert repo.personal_archive()["total_games"] == 3
    assert repo.personal_archive()["wins"] == 2
    combined = repo.personal_archive(ME, all_local=True)
    assert combined == repo.personal_archive(all_local=True)
    assert combined["total_games"] == 4 and combined["win_rate"] == .5
    assert [row["games"] for row in combined["hero_stats"]] == [2, 2]


def test_archive_is_not_limited_to_the_recent_100_games(repo):
    for i in range(105):
        repo.upsert_match(game(str(i), win=i < 50))
    assert repo.personal_archive(ME)["win_rate"] == 50 / 105


def test_duplicate_sources_prefer_settled_stats_for_same_verified_player(repo):
    settled = game("one", region="local")
    settled["participants"][1]["deaths"] = 0
    repo.upsert_match(game("one", region="local", win=None, provider="lcu", queried_player_id="me"))
    repo.upsert_match(settled)
    archive = repo.personal_archive("me")
    assert archive["wins"] == archive["total_games"] == 1
    assert archive["avg_kda"] == 8


def test_import_without_queue_cannot_reintroduce_a_known_non_mayhem_match(repo):
    repo.upsert_match(game("classic", provider="lcu", queue=450))
    repo.upsert_match(game("classic", provider="import", queue=""))
    assert repo.personal_archive(ME)["total_games"] == 0
    assert repo.personal_archive()["total_games"] == 0
    assert repo.personal_archive(all_local=True)["total_games"] == 1


def test_archive_tab_lazy_population_account_and_all_local_toggle(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path / "recognition"))
    controller = Controller(tmp_path, offline=True)
    controller.timer.stop()
    controller.repo.upsert_match(game("win"))
    controller.repo.upsert_match(game("loss", queue=450, participants=[OTHER]))
    controller.account = dict(ME)
    controller._connected = True
    window = MainWindow(controller)
    try:
        window.show()
        window.navigation.setCurrentRow(1)
        archive = window.archive
        assert archive.hero_table.rowCount() == 0
        assert window.history_tabs[3].text() == "个人档案"
        window.history_tabs[3].click()
        app.processEvents()
        assert window.history_stack.currentWidget() is archive
        assert "个人样本" in archive.scope.text() and "当前账号" in archive.scope.text()
        assert "1 场" in archive.summary.text() and "100.0%" in archive.summary.text()
        assert "平均 KDA 4.00" in archive.summary.text()
        hero, augment = archive.hero_table, archive.augment_table
        assert hero.rowCount() == 1 and hero.item(0, 0).text() == "安妮" and not hero.item(0, 0).icon().isNull()
        assert hero.item(0, 2).text() == "1 / 0"
        assert augment.rowCount() == 1 and augment.item(0, 0).text() == "棱彩"
        assert augment.item(0, 1).text() == "尤里卡" and augment.item(0, 2).text() == "1"
        controller.changed.emit()
        assert hero.refresh_count == augment.refresh_count == 1
        archive.all_local.click()
        assert "全部队列" in archive.scope.text() and "50.0%" in archive.summary.text()
        assert hero.rowCount() == 2 and augment.rowCount() == 1
        archive.all_local.click()
        controller.account = {**ME, "id": "elsewhere"}
        controller.changed.emit()
        assert not hero.rowCount() and not augment.rowCount()
        assert "暂无" in archive.note.text()
        controller._connected = False
        controller.changed.emit()
        assert hero.rowCount() == 1 and "当前账号" not in archive.scope.text()
    finally:
        window.close()
        window.deleteLater()
        controller.close()
        controller.executor.shutdown(wait=True, cancel_futures=True)
        controller.repo.close()
        app.processEvents()
