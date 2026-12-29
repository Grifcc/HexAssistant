from datetime import datetime, timedelta, timezone
import pytest
from haidou.history import HistoryError, Repository, normalize_match, opponent_summary, unpack_matches


def player(pid, team="100", name="同名", **extra):
    return {"id": pid, "name": name, "team": team, "champion_id": "1", "kills": 4,
            "deaths": 2, "assists": 9, "win": True, **extra}


def match(mid="42", region="NA", players=None, days=0):
    return {"id": mid, "region": region, "started_at": (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(),
            "participants": players if players is not None else [player("a"), player("b")], "duration": 900}


@pytest.fixture
def repo():
    return Repository()


def test_lcu_identity_stats_and_millisecond_timestamp():
    m = normalize_match({"gameId": 42, "gameCreation": 1700000000000, "queueId": 450,
        "participantIdentities": [{"participantId": 1, "player": {"puuid": "p-1", "gameName": "测试", "tagLine": "CN"}}],
        "participants": [{"participantId": 1, "teamId": 100, "championId": 22,
                          "stats": {"win": True, "kills": 9, "deaths": 3, "assists": 2, "item0": 3006, "item1": 0, "playerAugment1": 123}}]}, "CN")
    assert m["started_at"] == "2023-11-14T22:13:20+00:00"
    assert m["region"] == "CN"
    assert m["participants"][0] == {"id": "p-1", "name": "测试#CN", "identity_stable": True,
        "team": "100", "champion_id": "22", "win": True, "kills": 9, "deaths": 3,
        "assists": 2, "items": ["3006"], "augments": ["123"]}


@pytest.mark.parametrize("listed, stats, fields, expected", [
    ([], {"playerAugment1": 1238, "playerAugment5": 1318}, {}, ["1238", "1318"]),
    ([1030, "1097", 1002, 1238], {"playerAugment1": 9999, "playerAugment5": 1318},
     {"playerAugment5": "1318", "playerAugment6": 1243}, ["1030", "1097", "1002", "1238", "1318", "1243"]),
    ([1030, 1097, 1002, 1238], {"playerAugment5": "0", "playerAugment6": 1238},
     {"playerAugment5": 1318}, ["1030", "1097", "1002", "1238", "1318"]),
    ([1030, 1097, 1002, 1238, 1318], {"playerAugment5": 9999, "playerAugment6": False},
     {"playerAugment6": -1}, ["1030", "1097", "1002", "1238", "1318"]),
])
def test_extra_augments_preserve_list_and_fill_only_missing_tail(listed, stats, fields, expected):
    raw = match(players=[player("a", augments=listed, items=[1052, 1052], stats=stats, **fields)])
    normalized = normalize_match(raw)
    member = normalized["participants"][0]
    assert member["augments"] == expected
    assert member["items"] == ["1052", "1052"]
    assert normalize_match(normalized)["participants"][0]["augments"] == expected


def test_match_v5_and_utc_timezone():
    m = normalize_match({"metadata": {"matchId": "NA1_45"}, "info": {"started_at": "2026-12-01T12:00:00+08:00",
        "participants": [{"puuid": "p1", "summonerName": "名字", "teamId": 100}]}})
    assert m["id"] == "NA1_45"
    assert m["started_at"] == "2026-12-01T04:00:00+00:00"
    assert m["participants"][0]["win"] is None


@pytest.mark.parametrize("bad", [None, [], {}, {"id": "x", "participants": []},
    {"id": "x", "participants": [None]}, {"id": "x", "participants": [player("p"), player("p")]},
    {"id": "x", "started_at": "yesterday", "participants": [player("p")]}])
def test_rejects_malformed_matches(bad):
    with pytest.raises(HistoryError):
        normalize_match(bad)


def test_anonymous_participants_do_not_become_stable_by_name():
    m = normalize_match({"id": "x", "participantIdentities": None, "participants": [
        {"name": "same", "teamId": 100}, {"puuid": "0", "name": "same", "teamId": 100}]})
    assert len({p["id"] for p in m["participants"]}) == 2
    assert all(not p["identity_stable"] for p in m["participants"])
    assert not normalize_match(m)["participants"][0]["identity_stable"]


def test_batch_dedup_region_and_query_identity(repo):
    m = match()
    repo.set_matches([m, normalize_match(m), {**m, "region": "EUW"}])
    assert len(repo.list_matches()) == 2
    assert repo.get_match("42") == {}
    row = repo.list_matches(filter_text="b")[0]
    assert repo.get_match(row["id"])["id"] == "42"
    assert row["kda"] == "4/2/9"
    assert not repo.list_matches("未知玩家")
    updated = {**m, "participants": [player("a", name="改名"), player("b")]}
    repo.set_matches([updated])
    assert len(repo.list_matches()) == 1
    assert repo.list_matches("改名")[0]["region"] == "NA"
    assert repo.get_match("42")["region"] == "NA"


def test_invalid_client_response_never_publishes_partial_batch(repo):
    with pytest.raises(HistoryError):
        repo.set_matches(unpack_matches({"matches": [match("1"), {"id": "bad"}]}))
    assert repo.list_matches() == []
    repo.set_matches(unpack_matches({"games": {"games": [match("1", days=1), match("2")]}}))
    assert [row["match_id"] for row in repo.list_matches()] == ["2", "1"]
    repo.set_matches([])
    assert repo.list_matches() == []


def test_same_team_evidence_is_recent_region_scoped_and_not_transitive(repo):
    recent = [match(str(i), players=[player("a"), player("b"), player("c", "200")]) for i in range(3)]
    repo.set_matches([*recent, match("foreign", "EUW"), match("old", days=60),
                      match("bc", players=[player("b"), player("c")])])
    pairs = repo.premade_pairs(min_games=3)
    assert len(pairs) == 1
    assert pairs[0]["ids"] == ["a", "b"]
    assert pairs[0]["games"] == 3
    assert len(pairs[0]["evidence"]) == 3
    assert pairs[0]["region"] == "NA"
    assert "不代表" in pairs[0]["note"]
    assert repo.premade_pairs(players=[]) == []
    assert repo.premade_pairs(players=[{"id": "a", "team": "100"}, {"id": "b", "team": "200"}]) == []
    assert repo.premade_pairs(players=[{"id": "a", "region": "EUW"}, {"id": "b", "region": "EUW"}]) == []
    repo.set_matches([match("new")])
    assert not repo.premade_pairs(min_games=3)


def test_unknown_identity_or_team_is_not_premade_evidence(repo):
    repo.set_matches([match("anon", players=[{"name": "A", "team": 100}, {"name": "B", "team": 100}]),
                      match("team0", players=[player("a", "0"), player("b", "0")])])
    assert repo.premade_pairs(min_games=1) == []


def test_queries_are_isolated_from_mutable_detail_views(repo):
    raw = match()
    repo.set_matches([raw])
    raw["participants"].clear()
    repo.list_matches()[0]["participants"].clear()
    repo.get_match("42")["participants"].clear()
    assert len(repo.get_match("42")["participants"]) == 2
    repo.clear()
    assert repo.list_matches() == [] and repo.get_match("42") == {}


def test_opponent_without_explicit_query_marker_requires_a_known_public_id():
    batch = [match(players=[player("a"), player("b", name="同名#NA", win=None)])]
    stats = opponent_summary(batch, {"id": "b", "region": "na"})
    assert stats["games"] == 1 and stats["kda"] == 6.5
    assert stats["matches"][0]["player_id"] == "b"
    assert not stats["wins"] and not stats["losses"] and stats["win_rate"] is None
    assert not opponent_summary(batch, {"id": "b", "isHidden": True})["games"]
    assert not opponent_summary(batch, {"name": "同名#NA"})["games"]
