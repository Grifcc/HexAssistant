"""Only GET local League interfaces; verify TLS with Riot's public root CA.

https://developer.riotgames.com/docs/lol#game-client-api
No proxy, redirect, game modification, or hidden-identity reconstruction.
"""
from __future__ import annotations

import json
import os
import re
import ssl
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import requests

from .context import bench_champion_ids, normalize_champion_id
from .history import HistoryError, normalize_match, number, text, unpack_matches
from .match_data import UNKNOWN, full_riot_id, hidden, merge_roster, public_name, public_puuid, queryable, valid_id

RIOT_CA = Path(__file__).with_name("riotgames.pem")
_CLIENT_NAMES = ("leagueclientux.exe", "leagueclient.exe")
_SAFE_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,200}$")
_LCU_PATHS = tuple(re.compile(p) for p in (
    r"^/lol-summoner/v1/current-summoner$", r"^/riotclient/region-locale$",
    r"^/lol-gameflow/v1/(phase|session)$", r"^/lol-champ-select/v1/session$",
    r"^/lol-summoner/v1/summoners$",
    r"^/lol-match-history/v1/products/lol/[A-Za-z0-9_.:-]+/matches$",
    r"^/lol-match-history/v1/games/[A-Za-z0-9_.:-]+$",
))


class ProviderError(RuntimeError):
    """Safe to show; never include a raw requests exception."""


class LoginChanged(ProviderError):
    """Another account signed in on the same client connection."""


class StaleConnection(ProviderError):
    """A closed port or expired login may have a newer local source."""


class _EndpointUnavailable(ProviderError):
    """The client responded, but this endpoint is not currently available."""


@dataclass(frozen=True)
class Credentials:
    port: int
    password: str = field(repr=False)
    process_id: int = 0


def _lock_path(path):
    file = Path(str(path).strip().strip('"'))
    if file.is_dir():
        return file / "lockfile"
    return file


def _valid_secret(value):
    return bool(value and re.fullmatch(r"[!-~]{1,512}", value))


def read_lockfile(path) -> Credentials:
    try:
        # Read a bounded snapshot. Directory metadata can lag behind a writer.
        with _lock_path(path).open("rb") as stream:
            raw = stream.read(8193)
        if not raw.strip():
            raise ProviderError("客户端 lockfile 为空，未提供有效的本机连接信息")
        if len(raw) > 8192:
            raise ValueError
        fields = raw.decode("utf-8-sig").strip().split(":")
        if len(fields) != 5:
            raise ValueError
        process, pid, port, password, protocol = fields
        if (process.casefold().removesuffix(".exe") not in ("leagueclient", "leagueclientux")
                or protocol != "https" or not _valid_secret(password)):
            raise ValueError
        if not (re.fullmatch("[0-9]{1,5}", port) and re.fullmatch("[0-9]{1,10}", pid)
                and 1 <= int(port) <= 65535 and 0 < int(pid) <= 0xffffffff):
            raise ValueError
        return Credentials(int(port), password, int(pid))
    except FileNotFoundError:
        raise ProviderError("未找到客户端 lockfile，请检查所选文件或目录") from None
    except PermissionError:
        raise ProviderError("无权读取客户端 lockfile 或文件正被独占") from None
    except (OSError, UnicodeError, ValueError):
        raise ProviderError("无法读取有效的客户端 lockfile；请保持客户端登录并选择正确文件") from None


def _process_image_path(pid: int) -> str | None:
    return _client_metadata(pid)


def _client_metadata(pid, *, arguments_for=None, expected_path=None):
    """Ask Windows for image or launch metadata with limited query access only."""
    if os.name != "nt" or type(pid) is not int or not 0 < pid <= 0xffffffff:
        return None
    import ctypes
    from ctypes import wintypes
    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                     ctypes.POINTER(wintypes.DWORD)]
        kernel.QueryFullProcessImageNameW.restype = wintypes.BOOL
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return None
        try:
            length = wintypes.DWORD(32768)
            buffer = ctypes.create_unicode_buffer(length.value)
            if not kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(length)):
                return None
            path = Path(buffer.value)
            if path.name.casefold() not in _CLIENT_NAMES:
                return None
            if arguments_for is None:
                return str(path)
            # Re-check on this handle in case the PID was recycled since WMI ran.
            if path.name.casefold() != arguments_for or (expected_path and path != Path(expected_path)):
                return None
            return _windows_arguments(handle)
        finally:
            kernel.CloseHandle(handle)
    except (OSError, AttributeError, ValueError):
        pass
    return None


def _windows_arguments(handle):
    """Optional Windows ProcessCommandLineInformation, never a process-memory read."""
    import ctypes
    from ctypes import wintypes

    class UnicodeString(ctypes.Structure):
        _fields_ = [("length", wintypes.USHORT), ("maximum", wintypes.USHORT),
                    ("data", ctypes.c_void_p)]

    query = ctypes.WinDLL("ntdll").NtQueryInformationProcess
    query.argtypes = [wintypes.HANDLE, wintypes.ULONG, ctypes.c_void_p,
                      wintypes.ULONG, ctypes.POINTER(wintypes.ULONG)]
    query.restype = wintypes.LONG
    header = ctypes.sizeof(UnicodeString)
    buffer = ctypes.create_string_buffer(65536 + header)
    used = wintypes.ULONG()
    if query(handle, 60, buffer, len(buffer), ctypes.byref(used)) != 0:
        return None
    if not header <= used.value <= len(buffer):
        return None
    value = UnicodeString.from_buffer(buffer)
    if not value.data or not value.length or value.length % 2 or value.length > value.maximum:
        return None
    # Only consume the counted UTF-16 string inside our own returned buffer.
    start = value.data - ctypes.addressof(buffer)
    if start < header or start + value.length > used.value:
        return None
    return buffer[start:start + value.length].decode("utf-16-le")


def _query_client_processes(include_command_line=False):
    """Query only the client process metadata; never log this return value."""
    if os.name != "nt":
        raise ProviderError("自动定位仅支持 Windows，请手动选择客户端 lockfile")
    fields = "Name,ProcessId,ExecutablePath" + (",CommandLine" if include_command_line else "")
    script = (
        "$ErrorActionPreference='Stop'; "
        "[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false); "
        "Get-CimInstance Win32_Process -Filter \"Name='LeagueClientUx.exe' OR Name='LeagueClient.exe'\" "
        f"| Select-Object {fields} | ConvertTo-Json -Compress"
    )
    try:
        shell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        result = subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command", script],
                                capture_output=True, encoding="utf-8", timeout=8,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise ProviderError("客户端进程查询超时，请重试或手动选择 lockfile") from None
    except (OSError, UnicodeError, subprocess.SubprocessError):
        raise ProviderError("客户端进程查询失败，请手动选择客户端 lockfile") from None
    if result.returncode:
        raise ProviderError("客户端进程查询失败，请手动选择客户端 lockfile")
    try:
        processes = json.loads(result.stdout.lstrip("\ufeff")) if result.stdout.strip() else []
    except (ValueError, TypeError):
        raise ProviderError("客户端进程查询返回无效信息，请手动选择 lockfile") from None
    if processes is None:
        processes = []
    if isinstance(processes, dict):
        processes = [processes]
    if not isinstance(processes, list) or any(not isinstance(p, dict) for p in processes):
        raise ProviderError("客户端进程查询返回无效信息，请手动选择 lockfile")
    return [p for p in processes if str(p.get("Name") or "").casefold() in _CLIENT_NAMES
            and type(p.get("ProcessId")) is int and 0 < p["ProcessId"] <= 0xffffffff]


def _lockfiles(processes):
    """Check distinct installation directories before their parents."""
    folders = {}
    unknown = set()
    for process in processes:
        pid = process.get("ProcessId")
        exe = process.get("ExecutablePath") or _process_image_path(pid)
        if not isinstance(exe, str) or not exe:
            unknown.add(pid)
            continue
        folders.setdefault(Path(exe).parent, set()).add(pid)
    if not processes:
        raise ProviderError("未找到已运行的英雄联盟客户端，请先打开游戏大厅")
    if not folders:
        raise ProviderError("检测到客户端，但无法读取安装路径；请手动选择客户端目录下的 lockfile")
    for folder, pids in list(folders.items()):
        folders.setdefault(folder.parent, set()).update(pids)
    first_error = None
    found = False
    for folder, pids in folders.items():
        candidate = folder / "lockfile"
        if not candidate.is_file():
            continue
        try:
            cred = read_lockfile(candidate)
        except ProviderError as exc:
            first_error = first_error or str(exc)
            continue
        found = True
        yield candidate, cred, cred.process_id in pids or cred.process_id in unknown
    if not found:
        raise ProviderError(first_error or "已找到客户端目录，但未找到 lockfile，请手动选择文件")


def discover_lockfile() -> Path:
    """Locate a parseable file for diagnostics, preferring the current process."""
    first = None
    for path, _, current in _lockfiles(_query_client_processes()):
        if current:
            return path
        first = first or path
    return first


def _credentials_from_command_line(command_line, pid):
    """Parse the local API's own arguments; never persist the source string."""
    if not isinstance(command_line, str) or len(command_line) > 65536 or type(pid) is not int or pid <= 0:
        return None
    def value(name):
        pattern = rf'(?<!\S)(?:"--{name}=([^"\r\n]*)"|--{name}="([^"\r\n]*)"|--{name}=([^\s"]+))(?=\s|$)'
        found = list(re.finditer(pattern, command_line))
        if len(found) != 1:
            return None
        return next((group for group in found[0].groups() if group is not None), None)
    port, password = value("app-port"), value("remoting-auth-token")
    if not port or not re.fullmatch("[0-9]{1,5}", port) or not _valid_secret(password):
        return None
    if not 1 <= int(port) <= 65535:
        return None
    return Credentials(int(port), password, pid)


def _credential_candidates(lockfile_path=""):
    """Lazy so a working file never requires a query for launch arguments."""
    selected = _lock_path(lockfile_path).absolute() if lockfile_path else None
    file_error = None
    found = False
    if selected:
        paths = [selected]
        if Path(str(lockfile_path).strip().strip('"')).is_dir():
            nested = selected.parent / "LeagueClient" / "lockfile"
            if nested.is_file():
                paths.append(nested)
        for path in paths:
            try:
                cred = read_lockfile(path)
            except ProviderError as exc:
                file_error = str(exc)
                continue
            found = True
            yield cred
        if selected.name.casefold() != "lockfile" or not selected.parent.is_dir():
            if found:
                return
            raise ProviderError(file_error)
    else:
        processes = _query_client_processes()
        if not processes:
            raise ProviderError("未找到已运行的英雄联盟客户端，请先打开游戏大厅")
        try:
            for _, cred, current in _lockfiles(processes):
                if current:
                    found = True
                    yield cred
                else:
                    file_error = "lockfile 属于已退出的客户端"
        except ProviderError as exc:
            file_error = str(exc)

    try:
        rows = _query_client_processes(include_command_line=True)
    except ProviderError:
        if found:
            return  # Preserve the more specific connection or authentication error.
        raise
    rows.sort(key=lambda p: str(p.get("Name")).casefold() != "leagueclientux.exe")
    matched = readable = False
    for process in rows:
        name = str(process.get("Name") or "").casefold()
        pid = process.get("ProcessId")
        if name not in _CLIENT_NAMES or type(pid) is not int or pid <= 0:
            continue
        exe = process.get("ExecutablePath")
        if not isinstance(exe, str):
            exe = None
        if selected:
            exe = exe or _process_image_path(pid)
            if not exe or Path(exe).parent not in (selected.parent, selected.parent / "LeagueClient"):
                continue
        matched = True
        command = process.get("CommandLine")
        if not isinstance(command, str) or not command.strip():
            command = _client_metadata(pid, arguments_for=name, expected_path=exe)
        if not command:
            continue
        readable = True
        credentials = _credentials_from_command_line(command, pid)
        if credentials:
            found = True
            yield credentials
    if found:
        return
    if not matched:
        if selected:
            raise ProviderError(f"{file_error}。所选目录未匹配到运行中的客户端，请清空路径再试。")
        raise ProviderError("客户端进程已退出，请返回游戏大厅后重新连接")
    detail = "启动参数未提供有效连接信息" if readable else "Windows 未返回可读的客户端启动参数"
    raise ProviderError(f"检测到客户端，但连接信息不可用。{file_error}，{detail}。"
                        "请在大厅加载完成后重试，也可独立开始观察。")


def discover_credentials():
    return next(_credential_candidates())


def _identity(raw):
    if not isinstance(raw, dict) or hidden(raw):
        return {}
    sid = raw.get("puuid")
    if (not isinstance(sid, str) or not _SAFE_ID.fullmatch(sid)
            or not sid.strip("0-") or sid in (".", "..")):
        return {}
    name = public_name(raw)
    return {"id": sid, "puuid": sid, "name": name if name != UNKNOWN else "当前玩家",
            "summoner_id": text(raw.get("summonerId")),
            "level": int(number(raw.get("summonerLevel") or raw.get("level"))) or None,
            "profile_icon_id": text(raw.get("profileIconId"))}


def _client_member(row, team, identity):
    if not isinstance(row, dict) or hidden(row):
        return None
    pid = public_puuid({"puuid": row.get("puuid")})
    name = identity["name"] if pid == identity["id"] else public_name(row)
    if not pid and not full_riot_id(name):
        return None
    return {"id": pid, "name": name, "team": team, "source": "lcu",
            "champion_id": normalize_champion_id(row.get("championId")), "isBot": bool(row.get("isBot"))}


def _history_target(query, identity, region, read):
    """Roster queries require a public PUUID or exact Riot ID. Never guess from a nickname."""
    if isinstance(query, dict):
        if not queryable(query):
            raise ProviderError("未公开完整玩家身份，无法查询该玩家战绩")
        player_region = text(query.get("region"), "local")
        if player_region != "local" and player_region.casefold() != region.casefold():
            raise ProviderError("玩家与当前客户端区服不一致，无法跨区查询战绩")
        sid = public_puuid(query)
        if sid:
            return sid
        query = full_riot_id(public_name(query))
    if not isinstance(query, str) or len(query) > 200 or (query and not query.isprintable()):
        raise ProviderError("请输入有效的玩家姓名或姓名#标签")
    query = query.strip()
    if not query or query in (identity["name"], identity["id"]):
        return identity["id"]
    if "#" in query and not full_riot_id(query):
        raise ProviderError("请输入完整的姓名#标签")
    response = read("/lol-summoner/v1/summoners", params={"name": query}, optional=True)
    rows = response if isinstance(response, list) else [response]
    found = set()
    for row in rows:
        player = _identity(row)
        if not player:
            continue
        returned = player["name"] if "#" in query else player["name"].split("#")[0]
        if returned.casefold() == query.casefold():
            found.add(player["id"])
    if not found:
        raise ProviderError("客户端未返回匹配的玩家，请检查区服及完整姓名#标签")
    if len(found) != 1:
        raise ProviderError("客户端返回多个匹配账号，请使用完整姓名#标签")
    return found.pop()


def _history_entry(raw, mid, region, own_id, target_id):
    if not isinstance(raw, dict):
        return None
    try:
        match = normalize_match({**raw, "provider": "lcu", "region": region,
                                 "self_player_id": own_id, "queried_player_id": target_id}, region)
    except HistoryError:
        return None
    if match["id"] != mid or not match.get("queried_player_id"):
        return None
    return match


class _RiotAdapter(requests.adapters.HTTPAdapter):
    def init_poolmanager(self, *args, **kwargs):
        # The bundled Riot CA is X.509 v1. Use OpenSSL's normal client
        # verification profile for this origin only. requests loads the
        # explicit Riot PEM via verify= below. No system roots are loaded.
        kwargs["ssl_context"] = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        return super().init_poolmanager(*args, **kwargs)


class _LocalHTTPS:
    def __init__(self, port, credentials=None, session=None, timeout=3.0):
        self.port = int(port)
        if not 1 <= self.port <= 65535:
            raise ProviderError("本机端口无效")
        self._session = session or requests.Session()
        self._session.trust_env = False
        if session is None:
            self._session.mount(f"https://127.0.0.1:{self.port}/", _RiotAdapter())
        self._auth = ("riot", credentials.password) if credentials else None
        self.timeout = timeout
        self._lock = threading.Lock()

    def get(self, path, params=None, optional=False, timeout=None):
        if not (path == "/liveclientdata/allgamedata" or any(p.fullmatch(path) for p in _LCU_PATHS)):
            raise ProviderError("不支持的本机只读接口")
        if not RIOT_CA.is_file():
            raise ProviderError("缺少 Riot 本机接口根证书，请修复安装")
        url = f"https://127.0.0.1:{self.port}{path}"
        try:
            with self._lock:
                response = self._session.get(url, params=params, auth=self._auth,
                    timeout=self.timeout if timeout is None else min(self.timeout, max(0.001, timeout)),
                    verify=str(RIOT_CA), allow_redirects=False)
            if optional and response.status_code in (204, 404, 409):
                return None
            if response.status_code == 401:
                raise StaleConnection("客户端认证失败（HTTP 401），请重新连接")
            if response.status_code == 403:
                raise _EndpointUnavailable("客户端未授权该接口（HTTP 403）")
            if 300 <= response.status_code < 400:
                raise ProviderError("本机接口返回重定向，已停止请求")
            if response.status_code != 200:
                raise _EndpointUnavailable(f"本机接口暂不可用（HTTP {response.status_code}）")
            if len(response.content) > 20 * 1024 * 1024:
                raise ProviderError("本机接口返回数据过大")
            try:
                return response.json()
            except ValueError:
                raise ProviderError("本机接口返回了无效 JSON") from None
        except requests.exceptions.SSLError:
            raise ProviderError("本机接口 TLS 证书校验或握手失败，请检查系统时间和客户端版本") from None
        except requests.exceptions.ConnectTimeout:
            # On Windows a closed Live port can time out instead of refusing.
            if path == "/liveclientdata/allgamedata":
                raise ProviderError("等待进入对局") from None
            raise StaleConnection("连接客户端本机端口超时，请重新连接") from None
        except requests.exceptions.Timeout:
            raise ProviderError("本机客户端响应超时，请稍后重试") from None
        except requests.exceptions.ConnectionError:
            if path == "/liveclientdata/allgamedata":
                raise ProviderError("等待进入对局") from None
            raise StaleConnection("无法连接客户端本机端口，请检查客户端是否已重启") from None
        except requests.exceptions.RequestException:
            raise ProviderError("未连接到本机游戏接口，请确认客户端或对局已启动") from None
        except (ValueError, UnicodeError):
            raise ProviderError("本机接口返回了无效 JSON") from None


class LcuProvider:
    def __init__(self, lockfile_path="", *, session=None):
        self.lockfile_path = lockfile_path
        self._session = session
        self._client = None
        self.identity = {}
        self.region = "local"
        self.last_status = "未连接"
        self._closed = threading.Event()
        self._history_token = object()

    def _check_open(self):
        if self._closed.is_set():
            raise ProviderError("客户端查询已取消")

    def close(self):
        """Cancel subsequent work; an in-flight GET remains bounded by its timeout."""
        self._closed.set()

    def cancel_history_queries(self):
        """Stop detail lookups from the previous game without closing the LCU."""
        self._history_token = object()

    def _authenticate(self):
        tried = set()
        last_failure = "未找到有效的本机连接信息"
        for cred in _credential_candidates(self.lockfile_path):
            self._check_open()
            key = (cred.port, cred.password)
            if key in tried:
                continue
            tried.add(key)
            client = _LocalHTTPS(cred.port, cred, session=self._session)
            try:
                # The local API can be listening before the lobby is ready.
                for delay in (0, 0.4, 0.8):
                    if delay:
                        self._closed.wait(delay)
                    self._check_open()
                    identity = _identity(client.get("/lol-summoner/v1/current-summoner", optional=True))
                    if identity:
                        return client, identity
                raise ProviderError("客户端已响应，但未提供当前玩家身份，请等大厅加载完成后重试")
            except StaleConnection as exc:
                self._check_open()
                last_failure = str(exc)
                if len(tried) >= 3:
                    break
        raise StaleConnection(last_failure)

    def connect(self):
        self.region = "local"
        try:
            self._check_open()
            client, identity = self._authenticate()
            self._check_open()
            self._client, self.identity = client, identity
            try:
                locale = client.get("/riotclient/region-locale", optional=True)
                if isinstance(locale, dict):
                    self.region = text(locale.get("region") or locale.get("webRegion"), "local")
            except ProviderError:
                self.region = "local"
            self._check_open()
            self.last_status = "已连接"
            return {"status": "connected", "message": "已连接本机客户端（只读）", "identity": dict(identity),
                    "region": self.region, "capabilities": {"history": "待查询验证"}}
        except ProviderError as e:
            self._client, self.identity = None, {}
            self.last_status = str(e)
            return {"status": "unavailable", "message": str(e), "identity": {}}

    def _get(self, path, **kwargs):
        self._check_open()
        if self._client is None:
            raise ProviderError("请先连接本机客户端")
        result = self._client.get(path, **kwargs)
        self._check_open()
        return result

    def _game_info(self, path):
        try:
            return self._get(path, optional=True)
        except _EndpointUnavailable:
            # An optional plugin may be disabled even when login is valid.
            return None

    def current_state(self):
        phase = self._game_info("/lol-gameflow/v1/phase")
        flow = self._game_info("/lol-gameflow/v1/session") or {}
        flow = flow if isinstance(flow, dict) else {}
        phase = phase or flow.get("phase")
        if phase not in ("ChampSelect", "InProgress", "Reconnect"):
            current = _identity(self._get("/lol-summoner/v1/current-summoner", optional=True))
            if not current:
                raise ProviderError("当前玩家身份已变化或不可用，请重新连接客户端")
            if current["id"] != self.identity.get("id"):
                raise LoginChanged("当前玩家身份已变化，正在重新连接客户端")
            self.identity = current
        game = flow.get("gameData") if isinstance(flow.get("gameData"), dict) else {}
        context = {"phase": "ingame" if phase in ("InProgress", "Reconnect") else "champ_select" if phase == "ChampSelect" else "client",
                   "client_phase": text(phase), "participants": [], "source": "lcu", "identity": dict(self.identity), "region": self.region}
        gid = text(game.get("gameId") or flow.get("gameId"))
        if gid and gid != "0":
            context["game_id"] = gid
            context["session_id"] = f"lcu:{self.region}:{gid}"
        queue = game.get("queue")
        if isinstance(queue, dict):
            queue = queue.get("id", queue.get("queueId"))
        context["queue_id"] = text(queue) or text(game.get("queueId")) or text(flow.get("queueId"))
        roster = []
        # Only use gameflow rosters during/after the game, not during blind
        # selection or matchmaking. Never try to identify hidden slots.
        if phase in ("InProgress", "Reconnect", "PreEndOfGame", "WaitingForStats", "EndOfGame"):
            for team_key, team_id in (("teamOne", "100"), ("teamTwo", "200")):
                team = game.get(team_key)
                for p in team if isinstance(team, list) else []:
                    row = _client_member(p, team_id, self.identity)
                    if row:
                        roster.append(row)
        if phase == "ChampSelect":
            select = self._game_info("/lol-champ-select/v1/session")
            context["bench_champion_ids"] = []
            if isinstance(select, dict):
                local_cell = select.get("localPlayerCellId")
                team = select.get("myTeam")
                team = [p for p in team if isinstance(p, dict)] if isinstance(team, list) else []
                # Compare ally assignments without resolving any hidden identities.
                context["bench_champion_ids"] = bench_champion_ids(select.get("benchChampions"), team)
                for p in team:
                    hid = normalize_champion_id(p.get("championId"))
                    if local_cell is not None and p.get("cellId") == local_cell and hid:
                        context["champion_id"] = hid
                    if p.get("puuid") == self.identity["id"] or p.get("nameVisibilityType") == "VISIBLE":
                        row = _client_member(p, "ally", self.identity)
                        if row:
                            roster.append(row)
        for p in roster:
            if p["id"] == self.identity.get("id") and p["champion_id"]:
                context["champion_id"] = p["champion_id"]
        context["participants"] = roster
        context["participants"] = merge_roster(context, {})
        return context

    def recent_matches(self, query="", limit=20):
        self._check_open()
        if not self.identity:
            raise ProviderError("请先连接已登录的客户端")
        token = self._history_token
        deadline = time.monotonic() + 15.0
        def check_query():
            self._check_open()
            if token is not self._history_token:
                raise ProviderError("战绩查询已取消")

        def read(path, **kwargs):
            check_query()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ProviderError("战绩查询超过 15 秒预算，未完成全部查询；请稍后重试")
            result = self._get(path, timeout=remaining, **kwargs)
            check_query()
            if time.monotonic() >= deadline:
                raise ProviderError("战绩查询超过 15 秒预算，未完成全部查询；请稍后重试")
            return result
        limit = max(1, min(int(limit), 100))
        puuid = _history_target(query, self.identity, self.region, read)
        if not public_puuid({"puuid": puuid}):
            raise ProviderError("客户端玩家 ID 格式不受支持")
        data = read(f"/lol-match-history/v1/products/lol/{puuid}/matches", params={"begIndex": 0, "endIndex": limit - 1})
        try:
            entries = unpack_matches(data)
        except HistoryError:
            raise ProviderError("客户端战绩列表格式不可用") from None
        matches = []
        seen = set()
        for entry in entries[:limit]:
            if not isinstance(entry, dict):
                continue
            mid = valid_id(entry.get("gameId") or entry.get("id"))
            if not mid or not _SAFE_ID.fullmatch(mid) or mid in seen:
                continue
            match = _history_entry(entry, mid, self.region, self.identity["id"], puuid)
            if not match or len(match["participants"]) == 1:
                try:
                    detail = read(f"/lol-match-history/v1/games/{mid}", optional=True)
                except _EndpointUnavailable:
                    if not match:
                        raise
                    detail = None
                match = _history_entry(detail, mid, self.region, self.identity["id"], puuid) or match
            if match:
                matches.append(match)
                seen.add(mid)
        if entries and not matches:
            raise ProviderError("客户端返回了战绩，但无法核实查询玩家在对局中的身份")
        return matches


def normalize_live(raw):
    if not isinstance(raw, dict) or not isinstance(raw.get("allPlayers"), list):
        raise ProviderError("当前对局数据结构不受支持")
    active = raw.get("activePlayer") or {}
    game = raw.get("gameData") or {}
    if not isinstance(active, dict) or not isinstance(game, dict):
        raise ProviderError("当前对局数据结构不受支持")
    active_name = public_name(active)
    active_id = "" if hidden(active) else public_puuid({"puuid": active.get("puuid")})
    players = []
    exact_name_matches = []
    for p in raw["allPlayers"]:
        if not isinstance(p, dict) or hidden(p):
            continue
        name = public_name(p)
        items = p.get("items")
        items = items if isinstance(items, list) else []
        row = {"id": public_puuid({"puuid": p.get("puuid")}), "name": name, "team": text(p.get("team")),
               "champion_name": text(p.get("championName")), "champion_id": text(p.get("championId")),
               "items": [str(int(number(i.get("itemID")))) for i in items if isinstance(i, dict) and number(i.get("itemID")) > 0],
               "level": int(number(p.get("level"))), "source": "live", "isBot": bool(p.get("isBot"))}
        players.append(row)
        if active_name != UNKNOWN and not (active_id and row["id"] and row["id"] != active_id):
            if active_name.casefold() in (name.casefold(), text(p.get("summonerName")).casefold()):
                exact_name_matches.append(row)
    own = [row for row in players if active_id and row["id"] == active_id]
    if not own:
        own = exact_name_matches
    mine = own[0] if len(own) == 1 else None
    out = {"phase": "ingame", "source": "live", "participants": players}
    for target, source, data in (("game_time", "gameTime", game), ("gold", "currentGold", active), ("level", "level", active)):
        value = number(data.get(source), default=None)
        if value is not None:
            out[target] = int(value) if target == "level" else value
    if mine:
        mine["is_self"] = True
        out["items"] = mine["items"]
        out["champion_name"] = mine["champion_name"]
        if mine["champion_id"]:
            out["champion_id"] = mine["champion_id"]
    out["participants"] = merge_roster({}, out)
    return out


class LiveProvider:
    def __init__(self, *, session=None):
        self._client = _LocalHTTPS(2999, session=session, timeout=1.5)
        self._closed = threading.Event()

    def close(self):
        self._closed.set()

    def read(self):
        if self._closed.is_set():
            raise ProviderError("实时对局查询已取消")
        result = self._client.get("/liveclientdata/allgamedata")
        if self._closed.is_set():
            raise ProviderError("实时对局查询已取消")
        return normalize_live(result)
