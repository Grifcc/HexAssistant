"""End-to-end UI state transitions using an in-memory job queue and fictional players."""
import os
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
import requests
from PySide6.QtWidgets import QApplication

from haidou.controller import Controller
from haidou.history import normalize_match
from haidou.providers import LcuProvider, LoginChanged
from haidou.skill import SkillError, score_from_text
from haidou.ui import MainWindow


ME = {"id": "mine", "name": "蓝色方#CN1", "region": "TENCENT", "level": 99}
ROSTER = [{**ME, "team": "100", "champion_id": "1"},
          {"id": "op1", "name": "红方一#CN2", "team": "200", "champion_id": "22"},
          {"id": "op2", "name": "红方二#CN2", "team": "200", "champion_id": "11"}]


def match(mid="125", pid="mine"):
    return normalize_match(dict(id=mid, region="TENCENT", self_player_id="mine", queried_player_id=pid,
                                queue="2400", participants=ROSTER, started_at=1775000000))


def playing(*members):
    return {"participants": list(members) or ROSTER, "game_id": "125", "client_phase": "InProgress",
            "phase": "ingame", "identity": ME, "region": ME["region"]}


@pytest.fixture
def ui(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path / "recognition"))
    monkeypatch.setattr(requests.Session, "request", lambda *a, **k: pytest.fail("unexpected network"))
    monkeypatch.setattr("haidou.engine.PersonalEngine._prefetch_hero", Mock())
    c = Controller(tmp_path)
    c.timer.stop()
    jobs = []
    monkeypatch.setattr(c.executor, "submit", jobs.append)
    c.account = dict(ME)
    c._connected = True
    c.lcu = Mock(lockfile_path="")
    c.lcu.recent_matches.side_effect = lambda p, limit: [match(pid=p["id"])]
    w = MainWindow(c)
    yield c, w, jobs
    w.close()
    w.deleteLater()
    c.close()
    c.executor.shutdown(wait=True, cancel_futures=True)
    c.repo.close()
    app.processEvents()


def test_linked_preview_isolated_from_real_game_and_network(ui):
    c, w, jobs = ui
    before = c.session.snapshot()
    w.demo_button.click()
    assert w.demo_cards.evaluation["best_index"] == 0
    assert "尤里卡" in w.demo_cards.evaluation["slots"][0]["context_hint"]
    w.demo_apply.click()
    assert w.demo_cards.evaluation["best_index"] == 1
    w.demo_example.setCurrentIndex(2)
    assert [r["grade"] for r in w.demo_cards.evaluation["slots"]] == ["顶级"] * 3
    w.demo_example.setCurrentIndex(1)
    w.demo_apply.click()
    assert w.demo_cards.evaluation["slots"][0]["disabled_by_selection"]
    w.demo_button.click()
    assert w.demo.isHidden() and before == c.session.snapshot() and not jobs


def test_preview_changes_gear_without_writing_live_picks_or_querying_players(ui):
    c, w, jobs = ui
    c.repo.upsert_match(match())
    saved = c.session.snapshot()
    w._preview_overlay()
    panel = w._preview
    assert panel.controller.snapshot()["equipment"][0]["id"] != "3157"
    panel.offer_buttons[2].click()
    assert panel.controller.snapshot()["equipment"][0]["id"] == "3157"
    panel.opponent_tab.click()
    assert "最近一局" in panel.opponent_help.text()
    assert len(panel.opponent_rows) == 2
    assert panel.opponent_rows[0].query.isHidden()
    panel.opponent_rows[0].expand.click()
    assert "0/0/0" in panel.opponent_rows[0].history.text()
    w._close_preview()
    assert c.session.snapshot() == saved and not jobs


def test_preview_copies_build_and_chosen_group_gets_fresh_candidates(ui):
    c, w, jobs = ui
    c.session.set_hero("22")
    c.session.set_band("high")
    c.session.set_items(["1058", "1058"])
    c.session.set_gold(2450)
    c.session.set_offer(["1030", "1097", "1318"])
    c.session.confirm_augment("1030")
    c.session.confirm_augment("1237")
    c.session.confirm_augment("1002", extra=True, granted_by="1237")
    before = c.session.snapshot()
    w._preview_overlay()
    panel = w._preview
    state = panel.controller.session.snapshot()
    for key in ("champion_id", "band", "items", "gold", "confirmed_augments", "extra_augments"):
        assert state[key] == before[key]
    assert "2,450" in w.toast.text()
    assert state["session_id"] != before["session_id"]
    assert len(state["offer"]) == 3 and not set(state["offer"]).intersection(state["confirmed_augments"])
    assert not state["last_offer"]["choice"] and panel.offer_buttons[0].isEnabled()
    panel.offer_buttons[0].click()
    panel.controller.remove_augment("1237")
    assert panel.controller.session.snapshot()["confirmed_augments"] == ["1030", state["offer"][0]]
    w._close_preview()
    assert c.session.snapshot() == before and not jobs


@pytest.mark.parametrize("active", [True, False])
def test_preview_can_use_open_current_or_recent_offer(ui, active):
    c, w, _ = ui
    c.session.set_gold(0)
    slots = ["1097", "1318", "1002", "1030"]
    c.session.set_offer(slots)
    if not active:
        c.session.set_offer([])
    w.refresh()
    w._preview_overlay()
    state = w._preview.controller.session.snapshot()
    assert state["offer"] == slots and state["gold"] == 1400
    assert state["last_offer"]["id"] != c.session.snapshot()["last_offer"]["id"]


def test_start_auto_query_only_when_observing_and_one_at_a_time(ui):
    c, w, jobs = ui
    c._apply_live_state(playing(), {})
    assert len(c.snapshot()["opponents"]) == 2 and not jobs
    c.engine.observing = True
    c._apply_live_state(playing(), {})
    assert [r["status"] for r in c.snapshot()["opponents"]] == ["查询中", "排队中"]
    assert len(jobs) == 1
    reordered = playing(ROSTER[0], ROSTER[2], {**ROSTER[1], "champion_name": "寒冰射手"})
    c._apply_live_state(reordered, {})
    assert len(jobs) == 1
    jobs.pop(0)()
    assert len(jobs) == 1
    jobs.pop(0)()
    c._apply_live_state(playing(), {})
    assert not jobs
    assert all(row["games"] == 1 and row["status"] == "已同步" for row in c.snapshot()["opponents"])
    assert c.lcu.recent_matches.call_count == 2
    w.navigation.setCurrentRow(1)
    w.history_tabs[1].click()
    assert w.rival_table.rowCount() == 2 and w.rival_matches.rowCount() == 1


def test_saved_player_and_obsolete_query_are_isolated(ui):
    c, w, jobs = ui
    c.repo.upsert_match(match())
    w.navigation.setCurrentRow(1)
    assert w.history_tabs[2].isEnabled()
    w.history_tabs[2].click()
    assert w.rival_table.rowCount() == 2
    w.rival_single.click()
    assert len(jobs) == 1
    c._disconnect_lcu()
    jobs.pop(0)()
    assert not c.snapshot()["account"]
    assert w.history_mode == 0
    assert not c.opponent_history.saved
    assert c.repo.get_match("125").get("queried_player_id") == "mine"


def test_account_scoping_and_imported_records(ui):
    c, w, jobs = ui
    c.repo.upsert_match(match())
    c.repo.upsert_match(normalize_match({"id": "foreign", "region": "another", "self_player_id": "mine",
                                         "participants": ROSTER}))
    w.navigation.setCurrentRow(1)
    assert w.history_table.rowCount() == 1
    w.all_local.click()
    assert w.history_table.rowCount() == 2
    assert not c.saved_opponents("foreign")
    c.account = {**ME, "id": "op2"}
    assert [p["name"] for p in c.saved_opponents("125")] == [ME["name"]]


def test_sidebar_switch_closes_preview_without_starting_in_background(ui, monkeypatch):
    c, w, jobs = ui
    monkeypatch.setattr(c.engine, "start", lambda: setattr(c.engine, "observing", True))
    w._preview_overlay()
    assert w._preview and not c.engine.observing
    w.overlay_switch.click()
    assert w._preview is None and c.engine.observing and w.stop_button.isEnabled()
    w.overlay_switch.click()
    assert not c.engine.observing and w.start_button.isEnabled()


def test_reconnect_keeps_pick_but_real_end_clears_it(ui):
    c, w, jobs = ui
    c.auto_opponents = False
    c.engine.observing = True
    c.engine._set(phase="ingame")
    c.engine.snapshot()
    c.confirm_augment("1318")
    c._apply_live_state({**playing(), "client_phase": "Reconnect"}, {})
    c.engine._set(phase="client", offer=None)
    c.engine.snapshot()
    assert c.session.snapshot()["confirmed_augments"] == ["1318"]
    c._apply_live_state({"client_phase": "Lobby", "phase": "client", "participants": []}, {})
    assert c.session.snapshot()["confirmed_augments"] == []
    assert not jobs


@pytest.mark.parametrize("phase", ["Lobby", "None", "Matchmaking"])
def test_lobby_revalidates_login_and_level(phase, monkeypatch):
    p = LcuProvider()
    p.identity = dict(ME)
    replies = {"/lol-gameflow/v1/phase": phase, "/lol-gameflow/v1/session": {},
               "/lol-summoner/v1/current-summoner": {"puuid": "mine", "summonerLevel": 100}}
    monkeypatch.setattr(p, "_get", lambda path, **kw: replies[path])
    assert p.current_state()["identity"]["level"] == 100
    replies["/lol-summoner/v1/current-summoner"]["puuid"] = "second"
    with pytest.raises(LoginChanged):
        p.current_state()


def test_switch_login_clears_score_draft_and_reconnects(ui, monkeypatch):
    c, w, jobs = ui
    assert w.account_name.toolTip() == ME["name"] and "99" in w.account_meta.text()
    c.confirm_augment("1030")
    w.account_button.click()
    w.score_edit.setText("1721")
    w.save_score.click()
    assert w.score_value.text() == "1721" and c.snapshot()["score"]["source"] == "HexBox"
    w.score_edit.setText("1711")
    old = c.lcu
    old.current_state.side_effect = LoginChanged("当前玩家身份已变化")
    new = Mock()
    new.connect.return_value = {"status": "connected", "identity": {"id": "second", "name": "新玩家#CN2"},
                                "region": ME["region"]}
    monkeypatch.setattr("haidou.controller.LcuProvider", Mock(return_value=new))
    c._poll_clients()
    jobs.pop(0)()
    old.close.assert_called_once()
    jobs.pop(0)()
    assert c.lcu is new and c.account["id"] == "second"
    assert not c.session.snapshot()["confirmed_augments"]
    assert not w.score_edit.text() and w.score_value.text() == "—" and c.snapshot()["score"] is None


def test_score_paste_does_not_save_or_cross_accounts(ui, monkeypatch):
    c, w, jobs = ui
    monkeypatch.setattr("haidou.controller.score_from_image", lambda b: 1234)
    c.read_score_image(b"test")
    jobs.pop(0)()
    assert w.score_edit.text() == "1234" and not c.skill_rows()
    c.read_score_image(b"test")
    c.account["id"] = "second"
    jobs.pop(0)()
    assert not w.score_edit.text() and not c.skill_rows()


def test_labelled_score_only():
    assert score_from_text("隐藏分\n1580") == 1580
    assert score_from_text("预估海斗分：1890") == 1890
    for text in ["战绩 10/3/9", "玩家#4567", "隐藏分 1200  隐藏分 1300", "隐藏分 45.8%", "海斗分 51％"]:
        with pytest.raises(SkillError):
            score_from_text(text)


@pytest.fixture
def ingame(ui, monkeypatch):
    """Run the real foreground HUD refresh path, not the preview controller."""
    from haidou import overlay
    from lolhex.vision import window
    c, w, jobs = ui
    c.engine.observing = True
    c.engine._set(phase="ingame", hero_id="1")
    monkeypatch.setattr(overlay, "_native_available", lambda: False)
    monkeypatch.setattr(window, "find_game_window", lambda: 123)
    monkeypatch.setattr(window, "client_rect", lambda _: window.Rect(0, 0, 1920, 1080))
    monkeypatch.setattr(window, "is_foreground", lambda h: h == 123)
    monkeypatch.setattr(window, "give_focus", lambda *_: pytest.fail("normal picks must not request focus"))
    hud = overlay.GameOverlay(c)
    hud.timer.stop()
    monkeypatch.setattr(hud.badges, "update_from", Mock())
    monkeypatch.setattr(hud.champ, "update_from", Mock())
    yield c, w, hud, hud.panel
    hud.close()


def test_hud_recomputes_above_card_and_shop_together_after_extra_pick_and_undo(ingame):
    c, w, hud, panel = ingame
    c.engine._set(offer={"slots": ["1097", "1136", "1044"]})
    hud._tick()
    assert "★" in panel.offer_buttons[1].text()
    c.add_extra_augment("1030")
    hud._tick()
    above = hud.badges.update_from.call_args.args[0]["evaluation"]
    assert above["best_index"] == 0
    assert "尤里卡联动" in above["slots"][0]["context_hint"]
    assert "★" in panel.offer_buttons[0].text() and "★" not in panel.offer_buttons[1].text()
    assert above["slots"][0]["grade"] in panel.offer_buttons[0].text()
    assert "尤里卡联动" in panel.offer_buttons[0].toolTip()
    c.remove_augment("1030")
    hud._tick()
    assert "★" in panel.offer_buttons[1].text()
    assert "尤里卡" not in panel.offer_buttons[0].toolTip()


@pytest.mark.parametrize("count", [3, 4])
def test_equipment_hud_records_one_of_final_cards_after_disappearance(ingame, count):
    c, w, hud, panel = ingame
    ids = ["1030", "1097", "1318", "1002"][:count]
    c.engine._set(offer={"slots": ids})
    hud._tick()
    assert panel.isVisible() and panel.build_tab.isChecked() and panel.build_tab.text() == "出装"
    assert not panel._preview and not panel.picker.isVisible()
    assert [b.property("augmentId") for b in panel.offer_buttons if b.isVisible()] == ids
    before = c.session.snapshot()["offer_id"]
    c.engine._set(offer=None)
    hud._tick()
    assert not c.session.snapshot()["offer"] and not c.snapshot()["selected"]
    assert panel.offer_heading.isVisible() and "最近" in panel.offer_heading.text()
    assert panel.equipment[0].text() != "中娅沙漏"
    panel.offer_buttons[2].click()
    assert c.session.snapshot()["confirmed_augments"] == ["1318"]
    assert c.session.snapshot()["selection_events"][-1]["offer_id"] == before
    assert panel.equipment[0].text() == "中娅沙漏" and not panel.picker.isVisible()
    assert not any(b.isVisible() or b.isEnabled() for b in panel.offer_buttons)
    assert not w.cards[0].confirm_button.isEnabled()
    panel.offer_buttons[0].click()
    assert len(c.snapshot()["selected"]) == 1
    panel.selected_buttons[0].click()
    assert all(b.isVisible() for b in panel.offer_buttons[:count])
    panel.offer_buttons[0].click()
    assert c.session.snapshot()["confirmed_augments"] == ["1030"]
    c.reset_session()
    hud._tick()
    assert not panel.offer_heading.isVisible() and not c.session.snapshot()["last_offer"]


def test_gold_wait_refreshes_across_shop_and_dashboard(ingame):
    c, w, hud, panel = ingame
    c.session.update_live({"items": ["3802"], "game_time": 70, "gold": 1491.5, "queue_id": "2400"})
    c._tick()  # Read the observed champion before refreshing the dashboard.
    hud._tick()
    assert panel.rows[0].cost.text() == "差 9 金"
    assert panel.rows[0].wait_label.isVisible()
    assert panel.rows[0].wait_label.text() == "静等约 1 秒"
    assert "静等约 1 秒" in w.next_item.text()
    assert w.equipment_table.item(0, 2).text() == "约 1 秒"
    c.session.update_live({"game_time": 71, "gold": 1500})
    c._tick()
    hud._tick()
    assert "可买" in panel.rows[0].cost.text()
    assert panel.rows[0].wait_label.isHidden() and panel.rows[0].rate.isVisible()
    assert "静等" not in w.next_item.text() and w.equipment_table.item(0, 2).text() == "—"
    assert any(row.wait_label.isVisible() for row in panel.rows[1:])


def test_reroll_masks_old_column_and_rejects_an_inflight_click(ingame):
    from types import SimpleNamespace
    c, w, hud, panel = ingame
    c.engine._set(offer={"slots": ["1030", "1097", "1318"]})
    hud._tick()
    c.engine._mask_offer_columns([False, True, False])
    panel.offer_buttons[1].click()  # no UI tick yet
    assert not c.snapshot()["selected"]
    assert [b.isEnabled() for b in panel.offer_buttons[:3]] == [True, False, True]
    assert panel.offer_buttons[2].property("augmentId") == "1318"
    c.engine._set(offer={"slots": ["1030", "1002", "1318"]})
    hud._tick()
    assert panel.offer_buttons[1].property("augmentId") == "1002"
    # Press on a card, reroll the same column and release on the new label.
    panel.offer_buttons[1].pressed.emit()
    c.engine._set(offer={"slots": ["1030", "1097", "1318"]})
    hud._tick()
    panel._quick_pick(1)
    assert not c.snapshot()["selected"]
    c.engine._on_offer(SimpleNamespace(group_changed=True, trace=None))
    hud._tick()
    assert not panel.offer_heading.isVisible() and not c.session.snapshot()["last_offer"]


def test_confirm_without_waiting_for_cards_to_vanish(ingame):
    c, w, hud, panel = ingame
    c.engine._set(offer={"slots": ["1030", "1097", "1318"]})
    hud._tick()
    panel.offer_buttons[1].click()
    assert not panel.offer_heading.isVisible()
    c.engine._mask_offer_columns([True, False, False])
    hud._tick()
    assert not panel.offer_heading.isVisible()
    c.engine._set(offer=None)
    hud._tick()
    c.engine._set(offer={"slots": ["1030", "1002", "1318", "3081"]})
    hud._tick()
    assert "四选一" in panel.offer_heading.text() and panel.offer_buttons[3].isEnabled()
    panel.offer_buttons[3].click()
    assert c.session.snapshot()["confirmed_augments"] == ["1097", "3081"]


def _pick_bonus(panel, name):
    assert panel.picker.isVisible()
    panel.picker.search.setText(name)
    assert panel.picker.results.count() == 1
    panel.picker._enter()
    assert not panel.picker.isVisible()


@pytest.mark.parametrize("count", [3, 4])
def test_band_bonus_does_not_claim_the_fourth_round_or_prevent_fifth_pick(ingame, count):
    c, w, hud, panel = ingame
    for aid in ["1097", "1002", "1034"]:
        c.engine._set(offer={"slots": [aid, "3081", "1030"]})
        hud._tick()
        panel.offer_buttons[0].click()
        c.engine._set(offer=None)
        hud._tick()
    # An extra K/DA reward can be recorded before, during or after a new offer.
    c.engine._set(offer={"slots": ["1030", "1318", "3081", "1337"][:count]})
    hud._tick()
    group = c.session.snapshot()["last_offer"]
    panel.extra_button.click()
    _pick_bonus(panel, "升级：中娅")
    assert panel.equipment[0].text() == "中娅沙漏"
    assert c.session.snapshot()["last_offer"] == group
    assert sum(b.isVisible() for b in panel.offer_buttons) == count
    assert not panel.offer_buttons[1].isEnabled()
    panel.offer_buttons[0].click()
    state = c.session.snapshot()
    assert state["confirmed_augments"] == ["1097", "1002", "1034", "1318", "1030"]
    assert state["last_offer"]["choice"] == "1030" and not panel.offer_heading.isVisible()
    assert "已确认 5 个强化" in w.session_label.text()
    panel.selected_buttons[3].click()
    assert not panel.offer_heading.isVisible() and panel.equipment[0].text() != "中娅沙漏"
    panel.extra_button.click()
    _pick_bonus(panel, "升级：中娅")
    assert panel.selected_buttons[4].isVisible() and "中娅" in panel.selected_buttons[4].text()
    assert c.session.snapshot()["selection_events"][-1]["offer_id"] is None
    assert c.session.snapshot()["last_offer"]["choice"] == "1030"
    assert panel.equipment[0].text() == "中娅沙漏"


@pytest.mark.parametrize("count", [3, 4])
def test_fifth_normal_offer_can_be_recorded_after_disappearing(ingame, count):
    c, w, hud, panel = ingame
    for aid in ["1097", "1002", "1034", "1036", "1318"]:
        c.engine._set(offer={"slots": [aid, "1030", "3081", "1337"][:count]})
        hud._tick()
        c.engine._set(offer=None)
        hud._tick()
        assert panel.offer_buttons[0].isVisible() and panel.offer_buttons[0].isEnabled()
        panel.offer_buttons[0].click()
    state = c.session.snapshot()
    assert state["confirmed_augments"] == ["1097", "1002", "1034", "1036", "1318"]
    assert len({e["offer_id"] for e in state["selection_events"]}) == 5
    assert panel.equipment[0].text() == "中娅沙漏"
    panel.selected_buttons[4].click()
    assert sum(b.isVisible() for b in panel.offer_buttons) == count
    assert len(c.snapshot()["selected"]) == 4


def test_transmute_prismatic_fifth_outcome_undo_and_rerecord(ingame):
    c, w, hud, panel = ingame
    for aid in ["1097", "1002", "1034"]:
        c.confirm_augment(aid)
    c.engine._set(offer={"slots": ["1238", "3081", "1030"]})
    hud._tick()
    panel.offer_buttons[0].click()
    c.engine._set(offer=None)
    hud._tick()
    assert panel.roll_button.isVisible() and "棱彩" in panel.roll_button.text()
    assert not panel.picker.isVisible()
    panel.roll_button.click()
    assert panel.picker.rarity == "prismatic"
    _pick_bonus(panel, "尤里卡")
    state = c.session.snapshot()
    assert state["confirmed_augments"] == ["1097", "1002", "1034", "1238", "1030"]
    assert state["extra_augments"] == {"1030": "1238"} and state["last_offer"]["choice"] == "1238"
    assert "尤里卡" in panel.rows[0].reason.text()
    assert panel.roll_button.isHidden() and panel.offer_heading.isHidden()
    panel.selected_buttons[4].click()
    assert panel.roll_button.isVisible() and panel.offer_heading.isHidden()
    w.add_augment.setCurrentIndex(w.add_augment.findData("1030"))
    w.roll_button.click()
    hud._tick()
    assert c.session.snapshot()["extra_augments"] == {"1030": "1238"}
    w.add_augment.setCurrentIndex(w.add_augment.findData("1318"))
    w.extra_button.click()
    hud._tick()
    assert panel.selected_buttons[5].isVisible()
    panel.selected_buttons[3].click()
    assert c.session.snapshot()["confirmed_augments"] == ["1097", "1002", "1034", "1318"]
    assert panel.offer_heading.isVisible() and panel.roll_button.isHidden()
    c.reset_session()
    hud._tick()
    assert not c.session.snapshot()["extra_augments"]
    assert not any(b.isVisible() for b in panel.selected_buttons)


def test_extra_in_preview_keeps_pending_offer_and_live_state_separate(ui):
    c, w, jobs = ui
    before = c.session.snapshot()
    w._preview_overlay()
    panel = w._preview
    panel.extra_button.click()
    _pick_bonus(panel, "升级：中娅")
    assert panel.offer_heading.isVisible()
    panel.offer_buttons[0].click()
    assert panel.controller.snapshot()["context"]["confirmed_augments"] == ["1318", "1030"]
    assert c.session.snapshot() == before and not jobs
