"""Synthetic public-roster and per-player history checks. No client access."""
from __future__ import annotations

import pytest

from haidou.history import Repository, normalize_match
from haidou.match_data import match_roster, merge_roster
from haidou.providers import LcuProvider, ProviderError, normalize_live


@pytest.fixture
def repo(tmp_path):
    db = Repository(tmp_path / "synthetic.sqlite")
    yield db
    db.close()


@pytest.fixture
def api(monkeypatch):
    p = LcuProvider()
    p.identity = {"id": "mine", "name": "本人#CN"}
    p.region = "CN"
    p.calls, p.routes = [], {}

    def read(path, **kwargs):
        p.calls.append((path, kwargs))
        return p.routes[path]

    monkeypatch.setattr(p, "_get", read)
    return p


def game(mid, *, region="CN", player="target", name="对面#TAG", result=False):
    return {"gameId": mid, "region": region, "queueId": 450, "gameCreation": 1700000000000 + mid * 1000,
            "participantIdentities": [
                {"participantId": 1, "player": {"puuid": "mine", "gameName": "本人", "tagLine": "CN"}},
                {"participantId": 2, "player": {"puuid": player, "summonerName": name}}],
            "participants": [
                {"participantId": 1, "teamId": 100, "championId": 22, "stats": {"kills": 1, "win": True}},
                {"participantId": 2, "teamId": 200, "championId": 11,
                 "stats": {"kills": 7, "deaths": 4, "assists": 3, "win": result}}]}


def test_live_only_tagged_roster_does_not_use_nicknames_as_ids():
    live = normalize_live({"activePlayer": {"summonerName": "本人"}, "allPlayers": [
        {"riotIdGameName": "本人", "riotIdTagLine": "CN", "summonerName": "本人",
         "championName": "Ashe", "team": "CHAOS", "items": [{"itemID": 3020}]},
        {"riotId": "同伴#XY", "team": "CHAOS"},
        {"riotId": "对面#TAG", "team": "ORDER"},
        {"summonerName": "重名", "team": "ORDER"},
        {"riotId": "机器人#BOT", "isBot": True, "team": "ORDER"},
        {"riotId": "不可见#CN", "isAnonymous": True, "team": "ORDER"},
    ]})
    rows = live["participants"]
    assert [p["side"] for p in rows] == ["self", "ally", "enemy", "enemy", "enemy"]
    assert [p["queryable"] for p in rows] == [True, True, True, False, False]
    assert all(not p["id"] for p in rows)
    assert "不可见" not in str(live)
    assert live["items"] == ["3020"] and live["champion_name"] == "Ashe"


def test_ambiguous_active_player_does_not_assign_sides_or_items():
    live = normalize_live({"activePlayer": {"summonerName": "同名"}, "allPlayers": [
        {"summonerName": "同名", "team": "ORDER", "items": [{"itemID": 123}]},
        {"summonerName": "同名", "team": "CHAOS"}]})
    assert "items" not in live
    assert [r["side"] for r in live["participants"]] == ["unknown", "unknown"]


def test_gameflow_partial_and_live_only_opponents_merge_without_matching_by_champion(api):
    api.routes.update({"/lol-gameflow/v1/phase": "InProgress", "/lol-gameflow/v1/session": {"gameData": {
        "queue": {"id": 0}, "gameId": 100,
        "teamOne": [{"puuid": "mine", "championId": 22}],
        "teamTwo": [{"puuid": "target", "gameName": "对面", "tagLine": "TAG", "championId": 11},
                    {"puuid": "redacted", "nameVisibilityType": "HIDDEN"},
                    {"puuid": "00000000-0000-0000-0000-000000000000"}]}}})
    ctx = api.current_state()
    assert ctx["queue_id"] == "0" and "redacted" not in str(ctx)
    live = normalize_live({"activePlayer": {"riotId": "本人#CN"}, "allPlayers": [
        {"riotId": "本人#CN", "team": "ORDER"}, {"riotId": "对面#TAG", "championName": "Yi", "team": "CHAOS"},
        {"riotId": "对面#另一个", "championName": "Yi", "team": "CHAOS"}]})
    rows = merge_roster(ctx, live)
    assert [(p["id"], p["side"]) for p in rows] == [("mine", "self"), ("target", "enemy"), ("", "enemy")]
    assert rows[1]["champion_name"] == "Yi" and rows[1]["champion_id"] == "11"
    assert all(p["region"] == "CN" for p in rows)
    assert "champion_name" not in ctx["participants"][1]


def test_live_nickname_does_not_duplicate_known_lcu_member_or_overwrite_data():
    lcu = {"identity": {"id": "mine", "name": "本人"}, "region": "CN",
           "participants": [{"id": "mine", "name": "本人", "team": "100"},
                            {"id": "target", "name": "对面", "team": "200"}]}
    live = {"participants": [{"name": "本人"}, {"name": "对面#TAG", "team": "CHAOS", "items": ["123"]},
                             {"name": "另一位#TAG", "team": "CHAOS"}]}
    rows = merge_roster(lcu, live)
    assert [(r.get("id"), r["side"]) for r in rows] == [("mine", "self"), ("target", "enemy"), (None, "enemy")]
    assert rows[1]["name"] == "对面" and "items" not in rows[1]


def test_explicit_active_player_join_and_no_false_match_for_conflicting_ids_or_tags():
    lcu = {"identity": {"id": "mine", "name": "我的旧名"}, "region": "CN",
           "participants": [{"id": "mine", "team": "100"}, {"id": "p1", "name": "同名#AA", "team": "200"}]}
    live = {"participants": [{"name": "本人", "team": "ORDER", "is_self": True, "level": 10},
                             {"id": "p2", "name": "同名#AA", "team": "CHAOS"},
                             {"name": "同名#BB", "team": "CHAOS"},
                             {"name": "同名", "team": "ORDER"}]}
    rows = merge_roster(lcu, live)
    assert rows[0]["id"] == "mine" and rows[0]["side"] == "self" and rows[0]["level"] == 10
    assert [(p.get("id"), p["side"]) for p in rows[1:]] == [
        ("p1", "enemy"), ("p2", "enemy"), (None, "enemy"), (None, "ally")]


def test_champ_select_ignores_gameflow_roster_and_hidden_slots(api):
    api.routes.update({"/lol-gameflow/v1/phase": "ChampSelect",
        "/lol-gameflow/v1/session": {"gameData": {"teamTwo": [{"puuid": "invisible"}]}},
        "/lol-champ-select/v1/session": {"myTeam": [{"puuid": "hidden", "nameVisibilityType": "HIDDEN"}],
                                        "theirTeam": [{"puuid": "never-in-select"}]}})
    assert api.current_state()["participants"] == []


@pytest.mark.parametrize("query", [
    {"name": "同名"}, {"isAnonymous": True, "id": "opaque"}, {"name": "匿名#TAG", "queryable": False},
    {"id": "0"}, {"id": "00000000-0000-0000-0000-000000000000"}, {"id": "match:1:participant:1"},
    {"id": "account:123"}, {"id": "summoner:567"}, {"id": "../bad"}, {"id": "player", "region": "EUW"},
    {"name": "机器人#TXT", "isBot": True}, "", "玩家#", "#TAG", "玩家##TAG",
])
def test_rejected_queries_never_call_endpoint(api, query):
    if query == "":
        query = {"id": "", "name": ""}
    with pytest.raises(ProviderError):
        api.recent_matches(query)
    assert api.calls == []


@pytest.mark.parametrize("target", ["对面#TAG", {"name": "对面#TAG", "id": "", "region": "CN"}])
def test_exact_riot_id_query_and_preserved_my_perspective(api, repo, target):
    api.routes.update({"/lol-summoner/v1/summoners": [
        {"puuid": "doppelganger", "gameName": "对面", "tagLine": "other"},
        {"puuid": "target", "gameName": "对面", "tagLine": "TAG"}],
        "/lol-match-history/v1/products/lol/target/matches": {"games": {"games": [game(42), game(42)]}}})
    matches = api.recent_matches(target, 10)
    assert api.calls[0][1]["params"] == {"name": "对面#TAG"}
    assert len(api.calls) == 2 and len(matches) == 1  # full detail included, no redundant reads
    match = matches[0]
    assert match["queried_player_id"] == "target" and match["self_player_id"] == "mine"
    assert match["queue"] == "450" and match["id"] == "42"
    repo.upsert_match(match)
    assert repo.list_matches()[0]["player_id"] == "mine"
    assert repo.list_matches("对面#TAG")[0]["kda"] == "7/4/3"
    assert not repo.list_matches("对面#TA")
    opponents = match_roster(repo.get_match(repo.list_matches()[0]["key"]))
    assert [row["side"] for row in opponents] == ["self", "enemy"]
    assert opponents[1]["queryable"] and opponents[1]["region"] == "CN"
    assert repo.player_summary(opponents[1])["matches"] == repo.list_matches("target")


def test_exact_tag_mismatch_and_ambiguous_names_are_not_used(api):
    route = "/lol-summoner/v1/summoners"
    api.routes[route] = [{"puuid": "a", "gameName": "重名", "tagLine": "ONE"},
                         {"puuid": "b", "gameName": "重名", "tagLine": "TWO"}]
    for query in ["重名#BAD", "重名", {"name": "重名#BAD"}]:
        with pytest.raises(ProviderError):
            api.recent_matches(query)
    assert all(path == route for path, _ in api.calls)


def test_direct_id_queries_do_not_resolve_nicknames_or_assign_target_to_login(api, repo):
    raw = game(1)
    raw["participantIdentities"][0]["player"]["puuid"] = "another"
    api.routes["/lol-match-history/v1/products/lol/target/matches"] = [raw]
    result = api.recent_matches({"name": "旧昵称", "id": "target"})[0]
    assert len(api.calls) == 1 and "self_player_id" not in result
    assert all(p["side"] == "unknown" for p in match_roster(result))
    repo.upsert_match(result)
    assert repo.list_matches()[0]["player_id"] == "target"


def test_incomplete_history_must_not_be_attached_to_first_participant(api):
    api.routes["/lol-match-history/v1/products/lol/target/matches"] = [{"gameId": 42}]
    api.routes["/lol-match-history/v1/games/42"] = game(42, player="other")
    with pytest.raises(ProviderError, match="身份"):
        api.recent_matches({"id": "target"})


def test_single_projection_cannot_destroy_full_history(repo):
    repo.upsert_match({**game(8), "self_player_id": "mine"})
    short = {**game(8), "queried_player_id": "target"}
    short["participants"] = short["participants"][1:]
    assert not repo.upsert_match(short)
    saved = repo.get_match("8")
    assert saved["self_player_id"] == "mine" and len(saved["participants"]) == 2


def test_summaries_by_region_stable_id_latest_limit_and_missing_outcomes(repo):
    for raw in (game(1), game(2, result=True), game(3, result=None), game(4, region="EUW")):
        repo.upsert_match(raw)
    summaries = repo.roster_summaries([{"id": "target", "region": "CN"}, {"name": "对面#TAG", "region": "CN"},
                                       {"name": "对面", "region": "CN"}], limit=2)
    assert summaries[0] == summaries[1]
    assert summaries[0]["games"] == 2 and summaries[0]["wins"] == 1 and summaries[0]["losses"] == 0
    assert summaries[0]["win_rate"] == 1 and summaries[0]["kda"] == 2.5
    assert [m["match_id"] for m in summaries[0]["matches"]] == ["3", "2"]
    assert summaries[2]["games"] == 0 and summaries[2]["win_rate"] is None and summaries[2]["kda"] is None
    repo.upsert_match(game(5, player="different"))
    assert repo.player_summary({"name": "对面#TAG", "region": "CN"})["games"] == 0
    assert repo.player_summary({"id": "target", "region": "CN"})["games"] == 3


def test_hidden_history_and_sentinel_ids_never_gain_cross_match_identity():
    m = normalize_match({"gameId": 1, "queue": {"id": 0}, "participants": [
        {"puuid": "00000000-0000-0000-0000-000000000000"},
        {"isHidden": True, "gameName": "隐藏", "tagLine": "TAG", "puuid": "redacted", "summonerId": 123}]})
    assert "redacted" not in str(m) and "隐藏" not in str(m)
    assert not any(p["identity_stable"] or p["queryable"] for p in match_roster(m))
    assert m["queue"] == "0"
