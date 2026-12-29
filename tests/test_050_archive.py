"""Personal statistics from a single synthetic LCU reply."""
import os
from unittest.mock import Mock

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
def repo():
    return Repository()


def test_personal_archive_filters_identity_region_and_queue_without_inventing_losses(repo):
    first = game("a", augments=("1030", "1030", "1004"))
    first["participants"][1]["deaths"] = 0
    repo.set_matches([
        first, {**first, "provider": "lcu"}, game("a", region="EU"),
        game("b", win=False, queue=3270), game("c", hero="22", win=None, augments=("1002",), queue=2401),
        game("d", hero="11", augments=("1097",), queue=3240), game("classic", queue=450),
        game("foreign", participants=[OTHER]), game("hidden", participants=[{**ME, "isHidden": True}]),
    ])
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
    assert repo.personal_archive(ME, all_queues=True)["total_games"] == 5


def test_query_target_has_priority_and_changing_queue_filter_preserves_perspective(repo):
    assert repo.personal_archive() == {"total_games": 0, "wins": 0, "losses": 0, "win_rate": None,
                                       "avg_kda": None, "hero_stats": [], "augment_stats": []}
    repo.set_matches([game(str(i), queried_player_id="other", queue=queue)
                      for i, queue in enumerate((2400, 2410, 450, "", 0))])
    assert repo.personal_archive(ME)["wins"] == 2
    assert repo.personal_archive()["losses"] == 2
    assert repo.personal_archive(all_queues=True)["losses"] == 5
    assert repo.personal_archive(ME, all_queues=True)["wins"] == 5


def test_archive_only_covers_the_current_query(repo):
    repo.set_matches([game(str(i), win=i < 7) for i in range(20)])
    assert repo.personal_archive()["win_rate"] == 7 / 20
    repo.set_matches([game("new", queried_player_id="other")])
    assert repo.personal_archive()["total_games"] == repo.personal_archive()["losses"] == 1
    repo.clear()
    assert repo.personal_archive(all_queues=True)["total_games"] == 0


@pytest.mark.parametrize("reverse", [True, False])
def test_duplicate_entries_prefer_settled_stats_for_same_verified_player(repo, reverse):
    settled = game("one", region="local")
    settled["participants"][1]["deaths"] = 0
    batch = [game("one", region="local", win=None, queried_player_id="me"), settled]
    repo.set_matches(batch[::-1] if reverse else batch)
    archive = repo.personal_archive("me")
    assert archive["wins"] == archive["total_games"] == 1
    assert archive["avg_kda"] == 8


def test_incomplete_duplicate_cannot_reintroduce_a_known_non_mayhem_match(repo):
    repo.set_matches([game("classic", queue=450), game("classic", queue="")])
    assert repo.personal_archive(ME)["total_games"] == 0
    assert repo.personal_archive()["total_games"] == 0
    assert repo.personal_archive(all_queues=True)["total_games"] == 1
    assert repo.get_match("classic")["queue"] == "450"


def test_archive_tab_lazy_population_queue_filter_and_disconnect(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path / "recognition"))
    controller = Controller(tmp_path)
    controller.timer.stop()
    controller.lcu = Mock(lockfile_path="")
    controller.account = dict(ME)
    controller._connected = True
    controller.repo.set_matches([game("win"), game("loss", queue=450, hero="11", win=False, augments=())])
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
        assert "本次实时查询样本（不落盘缓存）" in archive.scope.text()
        assert archive.all_queues.text() == "包含全部模式队列"
        assert archive.hero_title.text() == "近期常用英雄表现"
        assert archive.augment_title.text() == "近期常用海克斯表现"
        assert "1 场" in archive.summary.text() and "100.0%" in archive.summary.text()
        assert "平均 KDA 4.00" in archive.summary.text()
        hero, augment = archive.hero_table, archive.augment_table
        assert hero.rowCount() == 1 and hero.item(0, 0).text() == "安妮" and not hero.item(0, 0).icon().isNull()
        assert hero.item(0, 2).text() == "1 / 0"
        assert augment.rowCount() == 1 and augment.item(0, 0).text() == "棱彩"
        assert augment.item(0, 1).text() == "尤里卡" and augment.item(0, 2).text() == "1"
        controller.changed.emit()
        assert hero.refresh_count == augment.refresh_count == 1
        archive.all_queues.click()
        assert "2 场" in archive.summary.text() and "50.0%" in archive.summary.text()
        assert hero.rowCount() == 2 and augment.rowCount() == 1
        archive.all_queues.click()
        assert hero.rowCount() == 1
        controller.lcu.recent_matches.assert_not_called()
        controller._disconnect_lcu()
        controller.changed.emit()
        assert not hero.rowCount() and not augment.rowCount()
        assert "尚未获取战绩，请连接客户端后在「历史战绩」点击「实时查询战绩」。" in archive.note.text()
    finally:
        window.close()
        window.deleteLater()
        controller.close()
        controller.executor.shutdown(wait=True, cancel_futures=True)
        app.processEvents()
