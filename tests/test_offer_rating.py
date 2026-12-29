"""End-to-end checks on the packaged 16.24 data and corner cases of the ranking."""
import pytest

from haidou.catalog import Catalog
from haidou.offer_rating import combined_bonus, rank_offer, rate
from haidou.recommendation import evaluate_offer


@pytest.fixture(scope="module")
def catalog(tmp_path_factory):
    home = tmp_path_factory.mktemp("rating")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("ARAMHEX_HOME", str(home))
        yield Catalog(home)


def offer(catalog, selected=(), cards=("1097", "1136", "1044"), hero="1", **context):
    return evaluate_offer(catalog, dict(champion_id=hero, offer=cards,
                                       confirmed_augments=selected, **context))


def test_ashe_three_top_cards_stay_top_after_reorder_or_extra_card(catalog):
    choices = ["2103", "3131", "1328"]
    for cards in (choices, choices[::-1], [None, *choices]):
        result = offer(catalog, cards=cards, hero="22")
        rows = [r for r in result["slots"] if r["id"]]
        assert [r["grade"] for r in rows] == ["顶级"] * 3
        assert not any(r["refresh_recommended"] for r in rows)
        assert [r["id"] for r in rows if r["verdict"] == "best"] == ["2103"]
        assert result["best_index"] == cards.index("2103")


def test_annie_ap_haste_changes_choice_without_inventing_win_rate(catalog):
    plain = offer(catalog)
    linked = offer(catalog, ["1030"])
    assert (plain["best_index"], linked["best_index"]) == (1, 0)
    row = linked["slots"][0]
    assert row["rule_priority"] == .75
    assert "尤里卡联动" in row["context_hint"]
    for key in ("score", "win", "games", "rank"):
        assert plain["slots"][0][key] == row[key]
    reverse = offer(catalog, ["1097"], ["1030", "1136", "1044"])["slots"][0]
    assert reverse["rule_priority"] == .75
    assert "巫师式思考联动" in reverse["context_hint"]


def test_multiple_effects_including_extra_fifth_augment(catalog):
    picked = ["1388", "1048", "1047", "1030", "1129"]
    for order in (picked, picked[::-1], picked + ["1030"]):
        row = offer(catalog, order, extra_augments={"1129": None})["slots"][0]
        assert row["rule_priority"] == 1.125
        assert len(row["rule_reasons"]) == 2
    assert not offer(catalog, picked + ["1206"])["slots"][0]["rule_reasons"]
    assert not offer(catalog, picked, patch="16.25")["slots"][0]["rule_reasons"]
    assert combined_bonus([(1.5, "")] * 5) == 2.5
    assert combined_bonus([(-3, "")] * 3) == -3.5


def test_already_sealed_ultimate_can_never_be_recommended(catalog):
    result = offer(catalog, ["1004"], ["1088", "1344", "2134"])
    assert result["best_index"] is None and "刷新" in result["advice"]
    for row in result["slots"]:
        assert row["grade"] == "拉完了" and row["disabled_by_selection"]
        assert row["priority"] is None and "回归基本功冲突" in row["context_hint"]
    reverse = offer(catalog, ["1088"], ["1004", "1045", "1388"])["slots"][0]
    assert reverse["rule_priority"] < 0 and not reverse["disabled_by_selection"]
    assert reverse["priority"] is not None
    assert not offer(catalog, ["1004"], ["1088"], patch="16.25")["slots"][0]["disabled_by_selection"]


def test_spell_on_hit_combo_and_late_game_growth(catalog):
    assert "注魔联动" in offer(catalog, ["2016"], ["1029"])["slots"][0]["context_hint"]
    early, late = (offer(catalog, cards=["1388"], game_time=t)["slots"][0] for t in (120, 960))
    assert early["priority"] > late["priority"]
    assert "前期" in early["context_hint"] and "后期" in late["context_hint"]


def rated(score, games=5000, index=0, basis="hero_win"):
    row = dict(id="1", name="测试", index=index, score=score, basis=basis,
               already_confirmed=False, games=games, reasons=[])
    rate(row, [], 0)
    return row


def test_absolute_scale_and_weak_best_are_independent():
    assert [rated(s)["grade"] for s in (4.8, 1.6, -.4, -2.4, -2.41)] == [
        "夯", "顶级", "人上人", "NPC", "拉完了"]
    result = {"slots": [rated(-2.5), rated(-1.0, index=1), rated(-3, index=2)]}
    rank_offer(result)
    assert result["best_index"] == 1 and "刷新" in result["advice"]
    assert all(r["refresh_recommended"] for r in result["slots"])


def test_sparse_evidence_does_not_outvote_better_supported_choice():
    result = {"slots": [rated(8, 249), rated(1, 250, 1), rated(-3, 0, 2, "rare")]}
    rank_offer(result)
    assert result["best_index"] == 1 and "仅供参考" in result["advice"]
    assert [r["grade"] for r in result["slots"]] == [None, "人上人", None]
    assert result["slots"][2]["priority"] is None
    result["slots"].append(rated(0, 1000, 3))
    rank_offer(result)
    assert result["best_index"] == 3
