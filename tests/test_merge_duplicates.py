"""Two public views of a team need not share any player identifiers."""
from copy import deepcopy

from haidou.match_data import merge_roster
from haidou.providers import normalize_live


def rosters():
    lcu = {"identity": {"id": "me", "name": "我方#CN"}, "region": "CN", "participants": [
        {"id": "me", "team": "100"},
        *({"id": f"id{i}", "team": "200", "champion_id": str(i)} for i in range(1, 6))]}
    live = normalize_live({"activePlayer": {"riotId": "我方#CN"}, "allPlayers": [
        {"riotId": "我方#CN", "team": "ORDER"},
        *({"riotId": f"敌方{i}#CN", "team": "CHAOS", "championName": "同一英雄"}
          for i in range(5, 0, -1))]})
    return lcu, live


def enemies(lcu, live):
    return [p for p in merge_roster(lcu, live) if p["side"] == "enemy"]


def test_five_opaque_player_ids_and_five_riot_ids_produce_five_queries_without_guessing():
    lcu, live = rosters()
    before = deepcopy((lcu, live))
    opponents = enemies(lcu, live)
    assert len(opponents) == 5
    assert {p["name"] for p in opponents} == {f"敌方{i}#CN" for i in range(1, 6)}
    assert all(p["queryable"] and p["region"] == "CN" for p in opponents)
    assert all(not p["id"] and not p["champion_id"] for p in opponents)
    assert (lcu, live) == before


def test_only_verified_matches_keep_both_client_id_and_live_name():
    lcu, live = rosters()
    lcu["participants"][1]["name"] = "敌方1#CN"
    live["participants"][1]["id"] = "id5"
    opponents = enemies(lcu, live)
    assert len(opponents) == 5
    assert {p["id"]: p["name"] for p in opponents if p["id"]} == {
        "id1": "敌方1#CN", "id5": "敌方5#CN"}


def test_partial_live_data_and_short_names_keep_complete_client_ids():
    lcu, live = rosters()
    for players in (live["participants"][:-1],
                    [dict(p, name=p["name"].split("#")[0]) for p in live["participants"]],
                    [dict(p, name="重复#CN") for p in live["participants"]]):
        opponents = enemies(lcu, {"participants": players})
        assert len(opponents) == 5
        assert {p["id"] for p in opponents} == {f"id{i}" for i in range(1, 6)}
        assert all(p["queryable"] and not p.get("name") for p in opponents)


def test_unrelated_allies_and_explicitly_different_public_ids_are_preserved():
    lcu, live = rosters()
    lcu["participants"].append({"id": "ally", "team": "100"})
    live["participants"].append({"id": "other", "team": "CHAOS", "name": "另一名#CN"})
    rows = merge_roster(lcu, live)
    assert {r["id"] for r in rows if r.get("id")} == {"me", "ally", "other"}
    assert sum(r["side"] == "enemy" for r in rows) == 6
