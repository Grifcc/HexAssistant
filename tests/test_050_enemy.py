"""Synthetic public rosters, real bundled equipment rows and offscreen HUD."""
from copy import deepcopy
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from haidou.catalog import Catalog
from haidou.controller import Controller
from haidou.offer_context import enemy_profile
from haidou.overlay import EquipmentPanel
from haidou.providers import normalize_live
from haidou.recommendation import recommend_items
from haidou.ui import MainWindow


@pytest.fixture(scope="module")
def catalog(tmp_path_factory):
    return Catalog(tmp_path_factory.mktemp("enemy"))


def roster(*enemies):
    return [{"team": "100", "side": "self", "id": "me"}] + [
        {"team": "200", "champion_id": hid, "items": list(items)} for hid, *items in enemies]


AP = roster(("103",), ("45",), ("34",), ("22",), ("33",))
AD = roster(("22",), ("11",), ("202",))
TANKS = roster(("12", "3068"), ("33", "3084", "3075"))


def test_requires_two_distinct_visible_opponents_with_known_side(catalog):
    seen = [*AP[:2], AP[1], {**AP[2], "hidden": True}, {**AP[3], "team": "100"},
            {**AP[4], "side": "unknown"}, {**AP[5], "champion_id": "99999"}]
    assert enemy_profile(catalog, {"participants": seen}) is None
    assert enemy_profile(catalog, {"participants": AP[1:]}) is None
    assert enemy_profile(catalog, {"participants": [*AP, {"side": "self"}]}) is None
    profile = enemy_profile(catalog, {"participants": AP})
    assert profile["known_enemies"] == 5
    assert profile["traits"] == ["heavy_ap"] and "偏法术" in profile["summary"]
    explicit = [{"side": "enemy", "champion_id": hid} for hid in ("1", "22")]
    assert enemy_profile(catalog, {"participants": explicit})["traits"] == []


def test_live_gear_overrides_ambiguous_roles_and_never_counts_allies(catalog):
    raw = {"activePlayer": {"riotId": "Myself#1"}, "allPlayers": [
        {"riotId": "Myself#1", "team": "ORDER", "championName": "安妮"},
        {"riotId": "Ally#2", "team": "ORDER", "championName": "拉莫斯"},
        {"riotId": "Other#3", "team": "CHAOS", "championName": "萨科", "items": [{"itemID": 3089}]},
        {"riotId": "Other#4", "team": "CHAOS", "championName": "艾希", "items": [{"itemID": 3118}]},
    ]}
    ctx = normalize_live(raw)
    assert enemy_profile(catalog, ctx)["traits"] == ["heavy_ap"]
    for row in raw["allPlayers"][2:]:
        row["items"] = [{"itemID": 3153}]
    profile = enemy_profile(catalog, normalize_live(raw))
    assert profile["traits"] == ["heavy_ad"]
    assert "偏物理" in profile["summary"] and "续航" in profile["summary"]


@pytest.mark.parametrize("enemies,boot,stat,reason", [
    (AP, "3111", "SpellBlock", "多 AP"), (AD, "3047", "Armor", "多 AD")])
def test_boot_and_resist_nudges_preserve_holding_statistics(catalog, enemies, boot, stat, reason):
    for hero in ("1", "31"):
        ctx = {"champion_id": hero, "participants": enemies}
        original = deepcopy(ctx)
        rows = recommend_items(catalog, ctx)
        assert ctx == original
        stats = {r["id"]: r for r in catalog.equipment(hero)}
        assert [r["id"] for r in rows if "Boots" in stats[r["id"]]["tags"]] == [boot]
        targeted = [r for r in rows if stat in stats[r["id"]]["tags"]]
        assert len(targeted) >= (2 if hero == "31" else 1)
        for row in targeted:
            assert reason in row["reason"] and "针对敌方" in row["short_reason"]
            for key in ("win_rate", "games"):
                assert row[key] == stats[row["id"]][key]
        assert next(r for r in rows if r["id"] == boot)["priority"] == 33
        owned = recommend_items(catalog, {**ctx, "items": ["3020"]})
        assert not any("鞋类" in r["source"] for r in owned)
        stale = recommend_items(catalog, {**ctx, "patch": "99.0"})
        assert not any("针对敌方" in r["reason"] for r in stale)


@pytest.mark.parametrize("hero,pen,hp", [("1", "3135", "6653"), ("11", "3036", "3153")])
def test_tanks_health_resist_and_penetration(catalog, hero, pen, hp):
    ctx = {"champion_id": hero, "participants": TANKS}
    profile = enemy_profile(catalog, ctx)
    assert profile["known_enemies"] == 2
    assert set(profile["traits"]) == {"multi_tank", "heavy_health", "heavy_resist"}
    assert "护甲" in profile["summary"]
    rows = {r["id"]: r for r in recommend_items(catalog, ctx)}
    stats = {r["id"]: r for r in catalog.equipment(hero)}
    assert "百分比穿透" in rows[pen]["reason"]
    assert "多前排堆血" in rows[hp]["reason"]
    for iid in (pen, hp):
        assert rows[iid]["win_rate"] == stats[iid]["win_rate"]
        assert rows[iid]["games"] == stats[iid]["games"]
    # Two simultaneous signals (tank + resists) must still be a single nudge.
    core = hp if hero == "1" else pen
    baseline = next(r for r in recommend_items(catalog, {"champion_id": hero}) if r["id"] == core)
    assert rows[core]["priority"] == baseline["priority"] + 2


def test_upgrade_quest_and_destiny_order_preserved(catalog, monkeypatch):
    ctx = {"champion_id": "1", "participants": AD}
    upgrade = recommend_items(catalog, {**ctx, "confirmed_augments": ["1318"]})[0]
    assert (upgrade["id"], upgrade["priority"]) == ("3157", 80)
    quest = recommend_items(catalog, {**ctx, "confirmed_augments": ["1156"]})
    assert {r["id"]: r["priority"] for r in quest[:2]} == {"3089": 75, "3157": 75}
    monkeypatch.setattr(catalog.store, "augment_items", lambda *_: {
        "source": "stats", "items": [{"item": "3089", "win": .49, "games": 2000},
                                    {"item": "3157", "win": .59, "games": 1000}]})
    destiny = recommend_items(catalog, {**ctx, "confirmed_augments": ["3081"]})
    assert [(r["id"], r["priority"], r["win_rate"]) for r in destiny[:2]] == [
        ("3089", 100, .49), ("3157", 99, .59)]


def test_dashboard_and_both_hud_tabs_track_roster_and_enemy_item_changes(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path / "recognition"))
    monkeypatch.setattr("haidou.engine.PersonalEngine._prefetch_hero", lambda *_: None)
    monkeypatch.setattr("requests.Session.request", lambda *_a, **_kw: pytest.fail("unexpected network"))
    controller = Controller(tmp_path, offline=True)
    controller.timer.stop()
    window = MainWindow(controller)
    panel = EquipmentPanel(controller)
    try:
        window.show()
        panel.show()
        app.processEvents()
        assert window.enemy_profile_label.isHidden() and panel.enemy_profile_label.isHidden()
        controller.session.update_live({"phase": "ingame", "champion_id": "1"})
        for participants, expected in ((AP, "偏法术"), (roster(("12",), ("33",)), "前排"),
                                       (TANKS, "堆血"), ([], "")):
            controller.session.update_live({"participants": participants})
            controller.changed.emit()
            snapshot = controller.snapshot()
            panel.update_from(snapshot)
            for tab in (panel.build_tab, panel.opponent_tab):
                tab.click()
                for label in (window.enemy_profile_label, panel.enemy_profile_label):
                    assert label.isVisible() == bool(expected)
                    assert label.text() == (snapshot["enemy_profile"] or {}).get("summary", "")
                    assert expected in label.text()
            if expected:
                snapshot["enemy_profile"]["traits"].clear()
                assert controller.snapshot()["enemy_profile"]["traits"]
    finally:
        panel.close()
        window.close()
        window.deleteLater()
        controller.close()
        controller.executor.shutdown(wait=True, cancel_futures=True)
        controller.repo.close()
        app.processEvents()
