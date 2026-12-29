import json
import ssl
from types import SimpleNamespace
from urllib.parse import urlparse
import pytest
import requests
from haidou import providers
from haidou.providers import LcuProvider, LiveProvider, ProviderError, normalize_live, read_lockfile


class Response:
    def __init__(self, data=None, status=200):
        self.data, self.status_code = data, status
        self.content = json.dumps(data).encode()

    def json(self):
        return self.data


class FakeSession:
    def __init__(self, responses):
        self.responses, self.calls, self.trust_env = responses, [], True

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        value = self.responses[urlparse(url).path]
        if isinstance(value, Exception):
            raise value
        return value if isinstance(value, Response) else Response(value)


@pytest.fixture
def lockfile(tmp_path):
    f = tmp_path / "lockfile"
    f.write_text("LeagueClient:123:54321:secret-password:https", encoding="utf-8")
    return f


def connected(lockfile, **responses):
    session = FakeSession({"/lol-summoner/v1/current-summoner": {"puuid": "self", "gameName": "玩家", "tagLine": "CN"},
        "/riotclient/region-locale": {"region": "CN"}, **responses})
    provider = LcuProvider(lockfile, session=session)
    result = provider.connect()
    assert result["status"] == "connected"
    assert result["capabilities"] == {"history": "待查询验证"}
    return provider, session


def test_credentials_and_local_transport(lockfile):
    cred = read_lockfile(lockfile)
    assert "secret-password" not in repr(cred)
    p, session = connected(lockfile)
    assert p.identity["name"] == "玩家#CN"
    assert p.region == "CN"
    assert session.trust_env is False
    for url, options in session.calls:
        assert urlparse(url).hostname == "127.0.0.1"
        assert urlparse(url).scheme == "https"
        assert urlparse(url).port == 54321
        assert options["allow_redirects"] is False
        assert options["verify"] == str(providers.RIOT_CA)
        assert options["auth"] == ("riot", "secret-password")


@pytest.mark.parametrize("body", ["bad", "Other:1:2:secret:https", "LeagueClient:1:2:secret:http",
    "LeagueClient:1:0:secret:https", "LeagueClient:1:65536:secret:https", "LeagueClient:1:2::https"])
def test_malformed_lockfile_is_safe(lockfile, body):
    lockfile.write_text(body, encoding="utf-8")
    with pytest.raises(ProviderError) as error:
        read_lockfile(lockfile)
    assert "secret" not in str(error.value)


def test_discovery_only_uses_running_client_paths(tmp_path, monkeypatch):
    folder = tmp_path / "client"
    folder.mkdir()
    lockfile = folder / "lockfile"
    lockfile.write_text("LeagueClient:1:54321:test:https")
    calls = []
    def run(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(stdout=json.dumps({"Name": "LeagueClientUx.exe", "ProcessId": 123,
                               "ExecutablePath": str(folder / "LeagueClientUx.exe")}), returncode=0)
    monkeypatch.setattr(providers.subprocess, "run", run)
    assert providers.discover_lockfile() == lockfile
    assert "LeagueClientUx.exe" in calls[0][0][-1]
    assert "CommandLine" not in calls[0][0][-1]


def test_no_client_fails_without_network(tmp_path):
    p = LcuProvider(tmp_path / "absent")
    result = p.connect()
    assert result["status"] == "unavailable"
    assert result["identity"] == {}
    with pytest.raises(ProviderError):
        p.current_state()


@pytest.mark.parametrize("failure", [requests.ConnectionError("secret-password"), requests.Timeout("secret-password"), requests.exceptions.SSLError("secret-password")])
def test_network_errors_never_expose_token(lockfile, failure, monkeypatch):
    monkeypatch.setattr(providers, "_query_client_processes", lambda **kwargs: [])
    p = LcuProvider(lockfile, session=FakeSession({"/lol-summoner/v1/current-summoner": failure}))
    status = p.connect()
    assert status["status"] == "unavailable"
    assert "secret-password" not in str(status)


def test_endpoints_are_fixed_and_redirects_stopped():
    client = providers._LocalHTTPS(2999, session=FakeSession({"/liveclientdata/allgamedata": Response(status=302)}))
    with pytest.raises(ProviderError, match="重定向"):
        client.get("/liveclientdata/allgamedata")
    for endpoint in ("https://example.com/", "/lol-match-history/v1/games/../../private", "/lol-gameflow/v1/session?token=foo"):
        with pytest.raises(ProviderError, match="不支持"):
            client.get(endpoint)


def test_current_state_preserves_real_match_id_and_hidden_identity(lockfile):
    p, session = connected(lockfile, **{"/lol-gameflow/v1/phase": "InProgress", "/lol-gameflow/v1/session": {
        "gameData": {"gameId": 42, "queue": {"id": 450}, "teamOne": [
            {"puuid": "self", "championId": 22}, {"puuid": "0", "summonerName": "Hidden", "championId": 1}],
            "teamTwo": [{"puuid": "enemy", "championId": 2}]}}})
    context = p.current_state()
    assert context["game_id"] == "42"
    assert context["session_id"] == "lcu:CN:42"
    assert context["champion_id"] == "22"
    assert [r["id"] for r in context["participants"]] == ["self", "enemy"]
    assert len(session.calls) == 4


def test_champ_select_uses_local_cell_without_resolving_hidden_players(lockfile):
    p, _ = connected(lockfile, **{"/lol-gameflow/v1/phase": "ChampSelect", "/lol-gameflow/v1/session": {"gameData": {"teamOne": None}},
        "/lol-champ-select/v1/session": {"localPlayerCellId": 0, "myTeam": [{"cellId": 0, "championId": 11}, {"cellId": 1, "puuid": "0"}]}})
    context = p.current_state()
    assert context["phase"] == "champ_select"
    assert context["champion_id"] == "11"
    assert context["participants"] == []
    assert "game_id" not in context


def test_recent_matches_normalizes_lcu_detail(lockfile):
    p, session = connected(lockfile, **{
        "/lol-match-history/v1/products/lol/self/matches": {"games": {"games": [{"gameId": 42}]}},
        "/lol-match-history/v1/games/42": {"gameId": 42, "gameCreation": 1700000000000,
            "participantIdentities": [{"participantId": 1, "player": {"puuid": "self", "summonerName": "玩家"}}],
            "participants": [{"participantId": 1, "championId": 22, "teamId": 100, "stats": {"win": True}}]}})
    matches = p.recent_matches(limit=20)
    assert len(matches) == 1
    assert matches[0]["provider"] == "lcu"
    assert matches[0]["region"] == "CN"
    assert matches[0]["self_player_id"] == "self"
    assert matches[0]["started_at"] == "2023-11-14T22:13:20+00:00"
    assert session.calls[-2][1]["params"] == {"begIndex": 0, "endIndex": 19}


def test_live_normalization_does_not_turn_names_into_ids():
    raw = {"activePlayer": {"summonerName": "本人", "currentGold": 1234.5, "level": 12}, "gameData": {"gameTime": 90.25},
        "allPlayers": [{"summonerName": "本人", "championName": "Ashe", "team": "ORDER", "level": 12,
            "items": [{"itemID": 3006}, {"itemID": 0}]}, {"summonerName": "其他", "items": None}]}
    live = LiveProvider(session=FakeSession({"/liveclientdata/allgamedata": raw})).read()
    assert live["gold"] == 1234.5
    assert live["items"] == ["3006"]
    assert live["champion_name"] == "Ashe"
    assert all(not p["id"] for p in live["participants"])
    assert "gold" not in normalize_live({"allPlayers": []})
    assert "game_id" not in live


@pytest.mark.parametrize("raw", [None, [], {}, {"allPlayers": {}}, {"allPlayers": [], "activePlayer": "bad"}])
def test_live_rejects_malformed_root(raw):
    with pytest.raises(ProviderError):
        normalize_live(raw)


def test_close_cancels_history_before_the_next_request(lockfile):
    p, session = connected(lockfile, **{
        "/lol-match-history/v1/products/lol/self/matches": [{"gameId": 1}, {"gameId": 2}],
        "/lol-match-history/v1/games/1": {"gameId": 1, "participants": [{"puuid": "self"}]}})
    original_get = session.get
    def get(url, **kwargs):
        result = original_get(url, **kwargs)
        if urlparse(url).path.endswith("/games/1"):
            p.close()
        return result
    session.get = get
    with pytest.raises(ProviderError, match="已取消"):
        p.recent_matches()
    assert len(session.calls) == 4
    assert not any(url.endswith("/games/2") for url, _ in session.calls)


def test_history_budget_does_not_return_partial_success(lockfile, monkeypatch):
    elapsed = [0.0]
    monkeypatch.setattr(providers.time, "monotonic", lambda: elapsed[0])
    p, session = connected(lockfile, **{
        "/lol-match-history/v1/products/lol/self/matches": [{"gameId": i} for i in (1, 2, 3)],
        "/lol-match-history/v1/games/1": {"gameId": 1, "participants": [{"puuid": "self"}]},
        "/lol-match-history/v1/games/2": {"gameId": 2, "participants": [{"puuid": "self"}]}})
    original_get = session.get
    def get(url, **kwargs):
        result = original_get(url, **kwargs)
        if "/games/" in url:
            elapsed[0] += 8
        return result
    session.get = get
    with pytest.raises(ProviderError, match="15 秒预算"):
        p.recent_matches()
    assert not any(url.endswith("/games/3") for url, _ in session.calls)


def test_closed_live_provider_never_queries():
    session = FakeSession({})
    p = LiveProvider(session=session)
    p.close()
    with pytest.raises(ProviderError, match="已取消"):
        p.read()
    assert session.calls == []


@pytest.mark.parametrize("first", [Response(status=401), requests.ConnectionError("closed"),
                                   requests.ConnectTimeout("unavailable")])
def test_stale_credentials_fall_back_once_per_distinct_source(monkeypatch, first):
    stale = providers.Credentials(12345, "expired")
    valid = providers.Credentials(45678, "fresh")
    monkeypatch.setattr(providers, "_credential_candidates", lambda path: iter([stale, stale, valid]))
    session = FakeSession({"/lol-summoner/v1/current-summoner": {"puuid": "self"},
                           "/riotclient/region-locale": Response(status=404)})
    attempts = []
    original = session.get
    def get(url, **kw):
        attempts.append(urlparse(url).port)
        if urlparse(url).port == stale.port:
            if isinstance(first, Exception):
                raise first
            return first
        return original(url, **kw)
    session.get = get
    info = LcuProvider(session=session).connect()
    assert info["status"] == "connected" and info["region"] == "local"
    assert attempts == [12345, 45678, 45678]
    assert "expired" not in str(info) and "fresh" not in str(info)


@pytest.mark.parametrize("failure", [Response(status=403), Response(status=302),
                                     requests.exceptions.SSLError("sensitive")])
def test_no_other_source_after_refusal_or_tls_error(lockfile, monkeypatch, failure):
    monkeypatch.setattr(providers, "_query_client_processes", lambda **kw: pytest.fail("unexpected fallback"))
    session = FakeSession({"/lol-summoner/v1/current-summoner": failure})
    result = LcuProvider(lockfile, session=session).connect()
    assert result["status"] == "unavailable" and len(session.calls) == 1
    assert "sensitive" not in str(result)


def test_loading_lobby_rechecks_identity_and_rejects_placeholder(lockfile, monkeypatch):
    replies = iter([Response(status=404), Response({"puuid": "00000000-0000-0000-0000-000000000000"}),
                    Response({"puuid": "valid"}), Response({"region": "CN"})])
    session = FakeSession({})
    session.get = lambda *args, **kwargs: next(replies)
    p = LcuProvider(lockfile, session=session)
    delays = []
    monkeypatch.setattr(p._closed, "wait", delays.append)
    assert p.connect()["identity"]["id"] == "valid"
    assert delays == [0.4, 0.8]
    for invalid in [None, False, {}, [], 123, ".", "0", "  ", "../private"]:
        assert not providers._identity({"puuid": invalid})


def test_no_gameflow_uses_identity_but_does_not_claim_another_login(lockfile):
    p, session = connected(lockfile, **{"/lol-gameflow/v1/phase": Response(status=404),
                                       "/lol-gameflow/v1/session": Response(status=403)})
    state = p.current_state()
    assert state["phase"] == "client" and state["identity"]["id"] == "self"
    session.responses["/lol-summoner/v1/current-summoner"] = {"puuid": "new-account"}
    with pytest.raises(ProviderError, match="身份已变化"):
        p.current_state()


def test_optional_gameflow_failure_does_not_hide_authentication_failure(lockfile):
    p, session = connected(lockfile, **{"/lol-gameflow/v1/phase": "Lobby",
                                       "/lol-gameflow/v1/session": Response(status=503)})
    assert p.current_state()["client_phase"] == "Lobby"
    session.responses["/lol-gameflow/v1/session"] = Response(status=401)
    with pytest.raises(ProviderError, match="401"):
        p.current_state()


@pytest.mark.parametrize("error, label", [(requests.ConnectTimeout(), "等待进入对局"),
                                          (requests.ConnectionError(), "等待进入对局"),
                                          (requests.ReadTimeout(), "响应超时"),
                                          (requests.exceptions.SSLError(), "证书")])
def test_live_lobby_wait_distinguishes_timeouts_and_tls(error, label):
    live = LiveProvider(session=FakeSession({"/liveclientdata/allgamedata": error}))
    with pytest.raises(ProviderError, match=label):
        live.read()


def test_riot_ca_profile_keeps_verification_scoped_to_local_origin():
    client = providers._LocalHTTPS(54321)
    with client._session as session:
        adapter = session.get_adapter("https://127.0.0.1:54321/")
        assert isinstance(adapter, providers._RiotAdapter)
        ctx = adapter.poolmanager.connection_pool_kw["ssl_context"]
        assert ctx.check_hostname and ctx.verify_mode == ssl.CERT_REQUIRED
        assert ctx.cert_store_stats()["x509"] == 0  # only verify= supplies roots
        assert session.get_adapter("https://localhost:54321/") is not adapter
        assert session.get_adapter("https://127.0.0.1:54322/") is not adapter


def test_client_check_report_never_contains_identity_or_secrets(tmp_path, monkeypatch):
    from haidou.__main__ import main
    result = {"status": "connected", "message": "已连接", "identity": {"id": "private-id", "name": "private-name"},
              "unexpected": "sensitive"}
    monkeypatch.setattr(LcuProvider, "connect", lambda self: result)
    report = tmp_path / "client.json"
    assert main(["--check-client", str(report)]) == 0
    saved = json.loads(report.read_text(encoding="utf-8"))
    assert set(saved) == {"status", "message", "identity_available", "version"}
    assert saved["identity_available"] and "private" not in str(saved) and "sensitive" not in str(saved)
    with pytest.raises(SystemExit):
        main(["--offline", "--check-client", str(report)])
