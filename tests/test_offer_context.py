"""Local, synthetic observations against the 16.24 data included in the app."""
from copy import deepcopy

import pytest

from haidou.catalog import Catalog
from haidou.match_data import merge_roster
from haidou.offer_context import _FIELD, _GEAR, _GROWTH, _QUEST, offer_adjustments
from haidou.providers import normalize_live


@pytest.fixture(scope="module")
def catalog(tmp_path_factory):
    return Catalog(tmp_path_factory.mktemp("context"))


def adjust(catalog, aid, **context):
    context.setdefault("champion_id", "1")
    before = deepcopy(context)
    result = offer_adjustments(catalog, context, aid)
    assert context == before
    assert all(0 < abs(score) <= .5 and 0 < len(reason) <= 18 for score, reason in result)
    return result


def test_rule_names_match_pinned_table_and_missing_inputs_are_neutral(catalog):
    for table in (_FIELD, _GEAR, _GROWTH, _QUEST):
        for aid, rule in table.items():
            assert catalog.static_augment(aid)["name"] == (rule if isinstance(rule, str) else rule[0])
            assert not adjust(catalog, aid)
    assert not adjust(catalog, "1390", game_time=30, champion_id=None)
    assert not adjust(catalog, "999999", game_time=25, items=["3089"])


def test_timing_uses_elapsed_and_excludes_other_rewards(catalog):
    ordinary = ["1238", "1002", "1034"]
    extras = {"1030": "1238", "1097": None}
    assert adjust(catalog, "1390", game_time=30, confirmed_augments=["1238", *extras],
                  extra_augments=extras)[0][0] > 0
    assert not adjust(catalog, "1390", game_time=650, confirmed_augments=["1238", *extras],
                      extra_augments=extras)
    assert adjust(catalog, "1390", game_time=650, confirmed_augments=ordinary)[0][0] < 0
    assert adjust(catalog, "1390", game_time=650, confirmed_augments=ordinary + [*extras, "1328"],
                  extra_augments=extras)[0][0] < 0
    assert adjust(catalog, "1154", game_time=920)[0][0] < 0
    assert not adjust(catalog, "1390", confirmed_augments=ordinary)
    assert not adjust(catalog, "1384", game_time=0)


def test_known_items_conversion_exclusions_and_no_double_upgrade(catalog):
    assert not adjust(catalog, "1030", items=["1052"])
    assert not adjust(catalog, "1030", items=["3089"], confirmed_augments=["1206"])
    assert adjust(catalog, "1030", items=["3089"])[0][0] > 0
    assert adjust(catalog, "1056", items=["3040"])[0][0] > 0
    assert not adjust(catalog, "1056", items=["3040"], confirmed_augments=["3059"])
    assert not adjust(catalog, "1318", items=["3157"])
    assert adjust(catalog, "1152", items=["3084"])[0][0] > 0
    assert adjust(catalog, "1361", items=["3068"])[0][0] > 0
    assert not adjust(catalog, "1361", items=["3084"])


def test_live_names_enemy_items_and_allied_roles(catalog):
    def player(label, team, champion, *items):
        return {"riotId": label, "team": team, "championName": champion,
                "items": [{"itemID": iid} for iid in items]}
    live = normalize_live({
        "activePlayer": {"riotId": "Player#1"},
        "allPlayers": [
            player("Player#1", "CHAOS", "安妮"),
            player("Player#2", "ORDER", "阿利斯塔", 3068),
            player("Player#3", "ORDER", "拉莫斯", 3075),
            player("Player#4", "CHAOS", "阿狸"),
            player("Player#5", "CHAOS", "艾希"),
        ],
    })
    assert "堆血" in adjust(catalog, "1133", **live)[0][1]
    assert "抗性装" in adjust(catalog, "1084", **live)[0][1]
    assert "队友" in adjust(catalog, "1072", **live)[0][1]
    assert not adjust(catalog, "2102", **live)


def test_participant_side_is_never_guessed_by_same_hero_or_order(catalog):
    roster = [{"id": "a", "team": "200", "champion_id": "1"},
              {"id": "b", "team": "100", "champion_id": "31"},
              {"id": "c", "team": "100", "champion_id": "33"}]
    assert not adjust(catalog, "1133", participants=roster)
    roster = merge_roster({"participants": roster, "identity": {"id": "a"}}, {})
    assert "多坦" in adjust(catalog, "1133", participants=roster)[0][1]
    for change in ({"isHidden": True}, {"side": "self"}, {"side": "unknown"},
                   {"id": "b"}, {"team": "200"}, {"champion_id": "31"}):
        altered = [*roster[:-1], {**roster[-1], **change}]
        assert not adjust(catalog, "1133", participants=altered)


def test_own_resists_and_enemy_builds_are_independent_evidence(catalog):
    roster = [{"id": "a", "team": "100", "champion_id": "33"},
              {"id": "b", "team": "200", "champion_id": "1", "items": ["3089"]},
              {"id": "c", "team": "200", "champion_id": "103", "items": ["3157"]}]
    result = adjust(catalog, "3264", champion_id="33", participants=roster, player_identity={"id": "a"},
                    items=["3065"])
    assert len(result) == 2 and sum(score for score, _ in result) <= .6
    assert not adjust(catalog, "3265", participants=roster, player_identity={"id": "a"})
