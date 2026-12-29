"""Discovery regressions use synthetic process rows, never the real client."""
import json
import subprocess
from types import SimpleNamespace

import pytest

from haidou import providers


@pytest.fixture(autouse=True)
def no_native_process_queries(monkeypatch):
    monkeypatch.setattr(providers, "_client_metadata", lambda *args, **kwargs: None)


def _process(pid=321, path=None, name="LeagueClientUx.exe"):
    return {"Name": name, "ProcessId": pid, "ExecutablePath": path}


def _query(monkeypatch, rows, *, returncode=0, stderr=""):
    calls = []

    def run(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(stdout=json.dumps(rows, ensure_ascii=False),
                               returncode=returncode, stderr=stderr)

    monkeypatch.setattr(providers.subprocess, "run", run)
    return calls


def _lock(folder):
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "lockfile"
    target.write_text("LeagueClient:321:54321:synthetic:https", encoding="utf-8")
    return target


def test_discover_chinese_space_path_sets_utf8_at_both_ends(tmp_path, monkeypatch):
    folder = tmp_path / "游戏 安装" / "英雄联盟" / "LeagueClient"
    target = _lock(folder)
    calls = _query(monkeypatch, [_process(path=str(folder / "LeagueClientUx.exe"))])
    assert providers.discover_lockfile() == target
    args, options = calls[0]
    assert options["encoding"].replace("_", "-").lower() == "utf-8"
    script = args[-1]
    assert "OutputEncoding" in script and "UTF8Encoding" in script
    assert "LeagueClientUx.exe" in script and "LeagueClient.exe" in script
    assert "CommandLine" not in script


def test_discover_falls_back_to_limited_process_image_query(tmp_path, monkeypatch):
    folder = tmp_path / "英雄联盟" / "LeagueClient"
    target = _lock(folder)
    _query(monkeypatch, [_process(pid=987, path=None)])
    seen = []

    def process_image(pid):
        seen.append(pid)
        return str(folder / "LeagueClientUx.exe")

    monkeypatch.setattr(providers, "_process_image_path", process_image)
    assert providers.discover_lockfile() == target
    assert seen == [987]


def test_failed_process_image_query_does_not_claim_client_is_absent(monkeypatch):
    _query(monkeypatch, [_process(pid=987, path=None)])
    monkeypatch.setattr(providers, "_process_image_path", lambda pid: None)
    with pytest.raises(providers.ProviderError) as caught:
        providers.discover_lockfile()
    message = str(caught.value)
    assert "检测到客户端" in message and "安装路径" in message
    assert "未找到已运行" not in message


def test_discover_parent_directory_lockfile(tmp_path, monkeypatch):
    folder = tmp_path / "client"
    target = _lock(folder)
    _query(monkeypatch, [_process(path=str(folder / "Ux" / "LeagueClientUx.exe"))])
    assert providers.discover_lockfile() == target


def test_discover_uses_main_client_when_ux_path_is_unavailable(tmp_path, monkeypatch):
    folder = tmp_path / "client"
    target = _lock(folder)
    _query(monkeypatch, [_process(pid=10),
        _process(pid=11, path=str(folder / "LeagueClient.exe"), name="LeagueClient.exe")])
    monkeypatch.setattr(providers, "_process_image_path", lambda pid: None)
    assert providers.discover_lockfile() == target


def test_discover_accepts_single_process_json_object(tmp_path, monkeypatch):
    folder = tmp_path / "client"
    target = _lock(folder)
    _query(monkeypatch, _process(path=str(folder / "LeagueClientUx.exe")))
    assert providers.discover_lockfile() == target


def test_discover_distinguishes_missing_lockfile_from_missing_process(tmp_path, monkeypatch):
    folder = tmp_path / "client"
    folder.mkdir()
    _query(monkeypatch, [_process(path=str(folder / "LeagueClientUx.exe"))])
    with pytest.raises(providers.ProviderError) as caught:
        providers.discover_lockfile()
    message = str(caught.value)
    assert "已找到客户端目录" in message and "lockfile" in message
    assert "未找到已运行" not in message


def test_discover_reports_no_running_process(monkeypatch):
    _query(monkeypatch, [])
    with pytest.raises(providers.ProviderError, match="未找到已运行"):
        providers.discover_lockfile()


def test_discover_query_failure_does_not_hide_behind_login_message(monkeypatch):
    _query(monkeypatch, [], returncode=1, stderr="synthetic-sensitive-detail")
    with pytest.raises(providers.ProviderError) as caught:
        providers.discover_lockfile()
    message = str(caught.value)
    assert "查询" in message and "失败" in message
    assert "未找到已运行" not in message
    assert "synthetic-sensitive-detail" not in message


def test_discover_query_timeout_is_explicit(monkeypatch):
    def timed_out(*args, **kwargs):
        raise subprocess.TimeoutExpired("powershell.exe", 6)
    monkeypatch.setattr(providers.subprocess, "run", timed_out)
    with pytest.raises(providers.ProviderError, match="超时"):
        providers.discover_lockfile()


def test_discover_invalid_json_is_explicit(monkeypatch):
    monkeypatch.setattr(providers.subprocess, "run", lambda *args, **kwargs:
        SimpleNamespace(stdout="not JSON", stderr="", returncode=0))
    with pytest.raises(providers.ProviderError, match="无效"):
        providers.discover_lockfile()


def test_discover_shell_start_failure_is_explicit(monkeypatch):
    def missing_shell(*args, **kwargs):
        raise FileNotFoundError("synthetic missing powershell")
    monkeypatch.setattr(providers.subprocess, "run", missing_shell)
    with pytest.raises(providers.ProviderError) as caught:
        providers.discover_lockfile()
    message = str(caught.value)
    assert "未找到已运行" not in message
    assert any(word in message for word in ("查询", "PowerShell", "启动"))


@pytest.mark.parametrize("arguments", [
    "--app-port=54321 --remoting-auth-token=synthetic-token",
    '"--app-port=54321" "--remoting-auth-token=synthetic-token"',
    '--app-port="54321" --remoting-auth-token="synthetic-token"',
])
def test_command_line_credentials_accept_standard_quoted_arguments(arguments):
    command = '"D:\\Synthetic Game\\LeagueClientUx.exe" ' + arguments
    credentials = providers._credentials_from_command_line(command, 987)
    assert credentials is not None
    assert credentials.port == 54321
    assert credentials.password == "synthetic-token"
    assert credentials.process_id == 987
    assert "synthetic-token" not in repr(credentials)


@pytest.mark.parametrize("port", ["0", "65536", "-1", "abc", "1.5"])
def test_command_line_credentials_reject_invalid_port(port):
    command = f"LeagueClientUx.exe --app-port={port} --remoting-auth-token=synthetic-token"
    assert providers._credentials_from_command_line(command, 987) is None


@pytest.mark.parametrize("arguments", [
    "--app-port=54321",
    "--remoting-auth-token=synthetic-token",
    "--app-port=54321 --remoting-auth-token=",
    '--app-port=54321 --remoting-auth-token=""',
    "--riotclient-app-port=54321 --remoting-auth-token=synthetic-token",
])
def test_command_line_credentials_require_exact_lcu_fields(arguments):
    assert providers._credentials_from_command_line("LeagueClientUx.exe " + arguments, 987) is None


@pytest.mark.parametrize("command", [None, "", [], {}])
def test_command_line_credentials_unreadable_or_invalid_type(command):
    assert providers._credentials_from_command_line(command, 987) is None


def test_command_line_credentials_do_not_confuse_riot_client_port():
    command = ("LeagueClientUx.exe --riotclient-app-port=54320 "
               "--app-port=54321 --remoting-auth-token=synthetic-token")
    credentials = providers._credentials_from_command_line(command, 987)
    assert credentials is not None and credentials.port == 54321


def test_discover_credentials_prefers_valid_lockfile(tmp_path, monkeypatch):
    path = _lock(tmp_path / "client")
    def only_paths(include_command_line=False):
        assert not include_command_line, "Valid lockfile must not require command-line discovery"
        return [_process(path=str(path.parent / "LeagueClientUx.exe"))]

    monkeypatch.setattr(providers, "_query_client_processes", only_paths)
    credentials = providers.discover_credentials()
    assert credentials.port == 54321
    assert credentials.process_id == 321
    assert credentials.password == "synthetic"


def test_empty_lockfile_uses_standard_command_line_fallback(tmp_path, monkeypatch):
    path = tmp_path / "lockfile"
    path.write_bytes(b"")
    requested = []

    def query(include_command_line=False):
        if not include_command_line:
            return [_process(pid=987, path=str(tmp_path / "LeagueClientUx.exe"))]
        requested.append(include_command_line)
        return [{**_process(pid=987), "CommandLine":
            '"D:\\Synthetic Game\\LeagueClientUx.exe" --app-port=54321 --remoting-auth-token=synthetic-token'}]

    monkeypatch.setattr(providers, "_query_client_processes", query)
    credentials = providers.discover_credentials()
    assert requested == [True]
    assert credentials.port == 54321 and credentials.process_id == 987


def test_command_line_discovery_prefers_ux_over_main_client(monkeypatch):
    rows = [
        {**_process(pid=1, name="LeagueClient.exe"), "CommandLine":
            "LeagueClient.exe --app-port=54320 --remoting-auth-token=synthetic-main"},
        {**_process(pid=2), "CommandLine":
            "LeagueClientUx.exe --app-port=54321 --remoting-auth-token=synthetic-ux"},
    ]
    monkeypatch.setattr(providers, "_query_client_processes", lambda **kwargs: rows)
    credentials = providers.discover_credentials()
    assert credentials.port == 54321 and credentials.process_id == 2


def test_command_line_discovery_falls_back_to_readable_main_client(monkeypatch):
    rows = [
        {**_process(pid=2), "CommandLine": None},
        {**_process(pid=1, name="LeagueClient.exe"), "CommandLine":
            "LeagueClient.exe --app-port=54320 --remoting-auth-token=synthetic-main"},
    ]
    monkeypatch.setattr(providers, "_query_client_processes", lambda **kwargs: rows)
    credentials = providers.discover_credentials()
    assert credentials.port == 54320 and credentials.process_id == 1


def test_discover_credentials_never_uses_an_unrelated_process(monkeypatch):
    row = {**_process(pid=1, name="RiotClientServices.exe"), "CommandLine":
        "RiotClientServices.exe --app-port=54320 --remoting-auth-token=synthetic-unrelated"}
    # Keep the real process-query filter in the path; only replace its OS result.
    _query(monkeypatch, [row])
    with pytest.raises(providers.ProviderError) as caught:
        providers.discover_credentials()
    assert "synthetic-unrelated" not in str(caught.value)


@pytest.mark.parametrize("command_line", [None,
    "LeagueClientUx.exe --app-port=65536 --remoting-auth-token=synthetic-sensitive-token"])
def test_discover_unreadable_credentials_reports_no_token(monkeypatch, command_line):
    row = {**_process(pid=2), "CommandLine": command_line}
    monkeypatch.setattr(providers, "_query_client_processes", lambda **kwargs: [row])
    with pytest.raises(providers.ProviderError) as caught:
        providers.discover_credentials()
    message = str(caught.value)
    assert "连接信息" in message
    assert "未找到已运行" not in message
    assert "synthetic-sensitive-token" not in message


@pytest.mark.parametrize("bad", [b"", b"   ", b"invalid", b"LeagueClient:123:55555:old:https"])
def test_invalid_or_stale_nearer_file_cannot_hide_active_parent(tmp_path, monkeypatch, bad):
    active = _lock(tmp_path / "client")
    child = active.parent / "LeagueClient"
    _lock(child).write_bytes(bad)
    calls = _query(monkeypatch, [_process(path=str(child / "LeagueClientUx.exe"))])
    assert providers.discover_lockfile() == active
    assert providers.discover_credentials().port == 54321
    assert all("CommandLine" not in args[-1] for args, _ in calls)


def test_empty_file_and_null_wmi_fields_use_verified_windows_metadata(tmp_path, monkeypatch):
    _lock(tmp_path / "客户端").write_bytes(b"")
    image = str(tmp_path / "客户端" / "LeagueClientUx.exe")
    _query(monkeypatch, [{**_process(), "CommandLine": None}])
    observed = []

    def metadata(pid, *, arguments_for=None, expected_path=None):
        observed.append((pid, arguments_for))
        if not arguments_for:
            return image
        return f'"{image}" "--app-port=54321" "--remoting-auth-token=synthetic"'

    monkeypatch.setattr(providers, "_client_metadata", metadata)
    result = providers.discover_credentials()
    assert result.port == 54321
    assert observed == [(321, None), (321, "leagueclientux.exe")]


def test_manual_directory_includes_wegame_subfolder(tmp_path, monkeypatch):
    _lock(tmp_path / "LeagueClient")
    monkeypatch.setattr(providers, "_query_client_processes", lambda **kw: pytest.fail("unexpected lookup"))
    assert next(providers._credential_candidates(f'"{tmp_path}"')).port == 54321


@pytest.mark.parametrize("use_directory", [True, False])
def test_manual_selection_keeps_parameter_fallback_in_same_install(tmp_path, monkeypatch, use_directory):
    selected = _lock(tmp_path / "选中")
    selected.write_bytes(b"")
    other = tmp_path / "其他" / "LeagueClientUx.exe"
    same = selected.parent / "LeagueClientUx.exe"
    rows = [{**_process(42, str(other)), "CommandLine": "ux --app-port=45678 --remoting-auth-token=other"},
            {**_process(43, str(same)), "CommandLine": "ux --app-port=54321 --remoting-auth-token=synthetic"}]
    _query(monkeypatch, rows)
    choice = selected.parent if use_directory else selected
    assert [c.port for c in providers._credential_candidates(choice)] == [54321]
    _query(monkeypatch, rows[:1])
    with pytest.raises(providers.ProviderError, match="所选目录"):
        next(providers._credential_candidates(choice))


def test_invalid_inputs_do_not_expose_or_parse_secrets(tmp_path):
    file = tmp_path / "lockfile"
    for data in ["LeagueClientOther:1:5:secret:https", "LeagueClient:1:5:密钥:https",
                 "LeagueClient:1:5:bad\nvalue:https", "x" * 8193]:
        file.write_text(data, encoding="utf-8")
        with pytest.raises(providers.ProviderError) as err:
            providers.read_lockfile(file)
        assert data not in str(err.value)
    for value in ["9" * 5000, "1 --app-port=2", "５"]:
        command = f"ux --app-port={value} --remoting-auth-token=synthetic"
        assert providers._credentials_from_command_line(command, 42) is None


def test_denied_metadata_keeps_precise_diagnosis(tmp_path, monkeypatch):
    _lock(tmp_path).write_bytes(b"")
    _query(monkeypatch, [_process(path=str(tmp_path / "LeagueClientUx.exe"))])
    with pytest.raises(providers.ProviderError) as caught:
        providers.discover_credentials()
    assert "lockfile 为空" in str(caught.value)
    assert "Windows 未返回" in str(caught.value)
    assert "管理员" not in str(caught.value)
