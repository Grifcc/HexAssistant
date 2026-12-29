"""Offline current-pick and bench comparisons using synthetic LCU sessions."""
from unittest.mock import Mock

import pytest

from haidou.catalog import Catalog
from haidou.champ_select import compare_champ_select
from haidou.context import SessionStore
from haidou.providers import LcuProvider


def _selection(payload):
    provider = LcuProvider()
    provider.identity = {"id": "self", "name": "本人"}
    provider._game_info = {
        "/lol-gameflow/v1/phase": "ChampSelect",
        "/lol-gameflow/v1/session": {},
        "/lol-champ-select/v1/session": payload,
    }.__getitem__
    return provider.current_state()


def test_lcu_bench_and_team_preserve_order_without_hidden_identities():
    context = _selection({
        "localPlayerCellId": 0, "benchEnabled": True,
        "benchChampions": [{"championId": 11}, 22, "11", {"championId": "003"},
                           {}, True, 0, "00", -1, None, 1.5, "bad", {"championId": 0}],
        "myTeam": [None, {"cellId": 0, "championId": 1},
                   {"championId": 22, "puuid": "hidden", "nameVisibilityType": "HIDDEN"},
                   {"championId": 4}, {"championPickIntent": 5}],
        "theirTeam": [{"championId": 6, "puuid": "enemy"}],
    })
    assert context["phase"] == "champ_select"
    assert context["champion_id"] == "1"
    assert context["bench_champion_ids"] == ["11", "22", "3", "1", "4"]
    assert context["participants"] == []
    assert "hidden" not in str(context) and "enemy" not in str(context)


@pytest.mark.parametrize("payload, expected", [
    ({"myTeam": [{"championId": 2}]}, ["2"]),
    ({"benchChampions": [1, 1, *range(2, 30)]}, [str(n) for n in range(1, 17)]),
    ({"benchEnabled": True, "myTeam": "bad", "benchChampions": "123"}, []),
    ({"localPlayerCellId": 1, "myTeam": [{"cellId": 1, "championId": "0"}]}, []),
    (None, []),
])
def test_selection_missing_or_large_bench(payload, expected):
    context = _selection(payload)
    assert context["bench_champion_ids"] == expected
    assert "champion_id" not in context


def test_store_handles_partial_updates_swaps_and_stale_bench():
    store = SessionStore()
    context = _selection({"benchChampions": [1, 2, 3]})
    assert store.update_live({**context, "champion_id": "1"})
    before = store.snapshot()
    context["bench_champion_ids"].append("4")
    assert not store.update_live({"bench_champion_ids": ["1", 2, 3, 3, 0, -1]})
    assert store.snapshot()["bench_champion_ids"] == ["1", "2", "3"]
    assert store.update_live({**context, "champion_id": "2"})
    assert store.snapshot()["bench_champion_ids"] == ["1", "2", "3", "4"]
    assert not store.update_live({"phase": "client"}, session_id=before["session_id"])
    assert store.update_live({"phase": "ingame", "bench_champion_ids": [1, 2, 3]})
    assert store.snapshot()["bench_champion_ids"] == []
    store.update_live(context)
    store.update_live({"phase": "client"})
    assert store.snapshot()["bench_champion_ids"] == []
    store.update_live(context)
    store.reset()
    assert store.snapshot()["bench_champion_ids"] == []


def test_compare_pins_current_filters_by_band_sample_and_uses_wilson_grades():
    catalog = Mock()
    catalog.heroes.return_value = [
        {"id": str(i), "name": f"英雄{i}", "title": f"称号{i}",
         "win_rate": rate, "games": games, "rank": i}
        for i, (rate, games) in enumerate([
            (.9, 3), (.56, 10000), (.52, 10000), (.48, 10000), (.44, 10000)
        ], 1)
    ]
    catalog.augments.return_value = [
        {"name": "样本不足", "win_rate": .99, "rarity": "gold", "games": 249},
        {"name": "第三", "win_rate": .55, "rarity": "gold", "games": 250},
        {"name": "第四", "win_rate": .54, "rarity": "gold", "games": 5000},
        {"name": "第一", "win_rate": .72, "rarity": "prismatic", "games": 300},
        {"name": "第二", "win_rate": .64, "rarity": "silver", "games": 850},
    ]
    rows = compare_champ_select(catalog, {"champion_id": 5, "band": "high",
                                         "bench_champion_ids": [4, "2", 3, "5", 1, 2, 99]})
    assert [r["id"] for r in rows] == ["5", "1", "2", "3", "4"]
    assert [r["is_current"] for r in rows] == [True, False, False, False, False]
    assert [r["tier_grade"] for r in rows] == ["D", "B", "S", "A", "C"]
    assert rows[0]["rank"] == 5 and rows[0]["title"] == "称号5"
    assert rows[0]["top_augments"] == [
        {"name": "第一", "win_rate": .72, "rarity": "prismatic"},
        {"name": "第二", "win_rate": .64, "rarity": "silver"},
        {"name": "第三", "win_rate": .55, "rarity": "gold"},
    ]
    catalog.heroes.assert_called_once_with("high")
    assert {call.args for call in catalog.augments.call_args_list} == {
        (str(i), "high") for i in range(1, 6)
    }
    catalog.augments.return_value = []
    only = compare_champ_select(catalog, {"bench_champion_ids": [1]})
    assert not only[0]["is_current"] and only[0]["top_augments"] == []
    assert compare_champ_select(catalog, {}) == []


def test_compare_bundled_band_matches_catalog(tmp_path, monkeypatch):
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path / "recognition"))
    catalog = Catalog(tmp_path)
    rows = compare_champ_select(catalog, {"champion_id": "1", "bench_champion_ids": ["10", "22"],
                                         "band": "mid"})
    assert len(rows) == 3 and rows[0]["id"] == "1"
    assert rows[1]["win_rate"] >= rows[2]["win_rate"]
    heroes = {h["id"]: h for h in catalog.heroes("mid")}
    for row in rows:
        for field in ("win_rate", "name", "games", "rank", "title"):
            assert row[field] == heroes[row["id"]][field]
        top = [a for a in catalog.augments(row["id"], "mid") if a["games"] >= 250][:3]
        assert [a["name"] for a in row["top_augments"]] == [a["name"] for a in top]


@pytest.mark.parametrize("transition", ["lcu", "game_window_first", "loading", "swap", "disconnect", "dodge"])
def test_local_hero_preview_survives_only_unchanged_selection(tmp_path, monkeypatch, transition):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path / "recognition"))
    from PySide6.QtWidgets import QApplication
    from haidou.controller import Controller

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr("requests.Session.request", lambda *a, **k: pytest.fail("unexpected network"))
    monkeypatch.setattr("haidou.engine.PersonalEngine._prefetch_hero", Mock())
    c = Controller(tmp_path, offline=True)
    c.timer.stop()
    try:
        c.engine.observing = True
        c.engine._set(phase="client")
        selection = _selection({"localPlayerCellId": 0, "myTeam": [{"cellId": 0, "championId": 1}],
                                "benchChampions": [22, 10]})
        c._apply_live_state(selection, {})
        c.set_hero("22")
        c.engine.snapshot()
        c._apply_live_state(selection, {})
        preview = c.session.snapshot()
        assert preview["phase"] == "champ_select"
        assert preview["champion_id"] == "22"
        assert preview["bench_champion_ids"] == ["22", "10", "1"]
        if transition == "swap":
            c._apply_live_state({**selection, "champion_id": "10"}, {})
            assert c.session.snapshot()["champion_id"] == "10"
            assert c.session.snapshot()["bench_champion_ids"] == ["22", "10", "1"]
            return
        if transition in ("disconnect", "dodge"):
            if transition == "disconnect":
                c.lcu = Mock()
                c._disconnect_lcu()
            else:
                c._apply_live_state({"phase": "client", "client_phase": "Lobby"}, {})
            assert c.session.snapshot()["phase"] != "champ_select"
            assert c.session.snapshot()["bench_champion_ids"] == []
            assert c.session.snapshot()["champion_id"] is None
            return
        if transition == "game_window_first":
            c.engine._set(phase="ingame")
            c.engine.snapshot()
        c._apply_live_state({"phase": "ingame", "champion_id": None if transition == "loading" else "1",
                             "source": "lcu"}, {})
        playing = c.session.snapshot()
        assert playing["champion_id"] == "1"
        assert playing["bench_champion_ids"] == []
    finally:
        c.close()
        app.processEvents()
