"""User-initiated, verified Windows executable updates. No startup I/O."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import unquote, urljoin, urlsplit

import requests

from . import __version__

_RELEASES = "https://github.com/Grifcc/HexAssistant/releases"
RELEASE_PAGE = _RELEASES + "/latest"
LATEST = "https://api.github.com/repos/Grifcc/HexAssistant/releases/latest"
_EXE = re.compile(r"HaidouAssistant(?:-[0-9][0-9A-Za-z.\-]*)?\.exe")
_HEX = r"[0-9a-fA-F]{64}"
_IDS = r"[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*"


class MissingDigest(ValueError):
    def __init__(self, release):
        super().__init__("发布页缺少有效的 SHA-256，已禁止下载更新")
        self.release = release


class RestartError(RuntimeError):
    """Launching failed after releasing the single-instance guard."""


class _UnsafeURL(ValueError):
    """An unsafe redirect must stop the check, even during discovery."""


def version_key(tag: str):
    """SemVer precedence, including numeric prerelease identifiers."""
    match = re.fullmatch(rf"[vV]?([0-9]+)\.([0-9]+)\.([0-9]+)(?:-({_IDS}))?(?:\+{_IDS})?", tag.strip())
    if not match:
        raise ValueError("无法识别软件版本号")
    major, minor, patch, pre = match.groups()
    ids = pre.split(".") if pre else []
    if any(s.isdigit() and len(s) > 1 and s.startswith("0") for s in (major, minor, patch, *ids)):
        raise ValueError("软件版本号含多余的前导零")
    return int(major), int(minor), int(patch), not pre, tuple(
        (0, int(s)) if s.isdigit() else (1, s) for s in ids)


def is_newer(tag: str, current: str = __version__) -> bool:
    return version_key(tag) > version_key(current)


def _asset_url(asset, tag):
    url = asset.get("browser_download_url")
    expected = f"{_RELEASES}/download/{tag}/{asset['name']}"
    if not isinstance(url, str) or unquote(url) != expected:
        raise ValueError("无效的 GitHub HTTPS 发布文件地址")
    return url


def _exe_names(version):
    return f"HaidouAssistant-{version}.exe", "HaidouAssistant.exe"


def _exe_details(asset, tag, version):
    name, size = asset.get("name"), asset.get("size")
    if (not isinstance(name, str) or not _EXE.fullmatch(name)
            or (name not in _exe_names(version) and not name.startswith(f"HaidouAssistant-{version}-"))):
        raise ValueError("发布文件名与软件版本不符")
    if type(size) is not int or size <= 0:
        raise ValueError("更新文件大小无效")
    return name, size, _asset_url(asset, tag)


def _session():
    # Keep Requests' default proxy and REQUESTS_CA_BUNDLE handling.
    session = requests.Session()
    session.headers["User-Agent"] = f"HaidouAssistant/{__version__}"
    return session


def _github_url(url):
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    github = host in {"github.com", "api.github.com"} or host.endswith(".githubusercontent.com")
    if (parsed.scheme != "https" or not github or parsed.username is not None
            or parsed.port not in (None, 443)):
        raise _UnsafeURL("仅允许 GitHub HTTPS 更新地址")
    return parsed


@contextmanager
def _get(session, url, *, accept_status=(), **kwargs):
    # GitHub redirects assets to temporary signed URLs. Check every hop
    # before sending any request, including a resumed Range request.
    try:
        for _ in range(6):
            _github_url(url)
            with session.get(url, timeout=8, allow_redirects=False, **kwargs) as response:
                if (response.status_code == 200 or response.status_code in accept_status
                        or (kwargs.get("stream") and response.status_code == 206)):
                    yield response
                    return
                response.raise_for_status()
                if not response.is_redirect:
                    raise ValueError("更新服务器响应异常")
                url = urljoin(url, response.headers["Location"])
        raise ValueError("更新地址重定向次数过多")
    except requests.RequestException:
        raise ValueError("无法获取 GitHub 发布文件，请检查网络连接后重试") from None


def _checksum(text, name, *, allow_plain=False):
    # Bind sidecar entries to the exact selected filename. A standalone
    # SHA-256 label is accepted only in an unambiguous release description.
    name = re.escape(name)
    text = text.replace("`", "").lstrip("\ufeff")
    for line in text.splitlines():
        line = line.strip().removeprefix("- ")
        match = (re.fullmatch(rf"({_HEX})\s+\*?{name}", line)
                 or re.fullmatch(rf"(?i:sha-?256)\s*\({name}\)\s*=\s*({_HEX})", line)
                 or re.fullmatch(rf"{name}\s*[:：=]\s*({_HEX})", line))
        if match:
            return match[1].lower()
    if allow_plain and len(re.findall(_HEX, text)) == 1:
        match = re.search(rf"(?im)^\s*sha-?256\s*[:：=]\s*({_HEX})\s*$", text)
        if match:
            return match[1].lower()
    return ""


def _latest_tag(session):
    # Read the first redirect without following it to the release HTML.
    with _get(session, RELEASE_PAGE, accept_status=(301, 302, 303, 307, 308, 404)) as response:
        if response.status_code == 404:
            return None
        if not response.is_redirect:
            raise ValueError("发布页未提供版本号")
        target = _github_url(urljoin(RELEASE_PAGE, response.headers["Location"]))
    path = urlsplit(_RELEASES).path
    if target.hostname == "github.com":
        if target.path.rstrip("/") == path:
            return None
        if target.path.startswith(path + "/tag/"):
            return unquote(target.path.removeprefix(path + "/tag/"))
    raise ValueError("发布页未指向本项目的版本")


def _notes(text):
    lines = (line.strip("# -") for line in text.splitlines() if not re.search(_HEX, line))
    return " ".join(filter(None, lines)).strip()[:200]


def _probe_size(session, url):
    headers = {"Range": "bytes=0-0", "Accept-Encoding": "identity"}
    with _get(session, url, stream=True, headers=headers) as response:
        # A 206 Content-Length describes the single byte, not the whole EXE.
        if response.status_code == 206:
            match = re.fullmatch(r"bytes 0-0/([0-9]+)", response.headers.get("Content-Range", ""))
        else:  # Range ignored. Close the stream without reading the body.
            match = re.fullmatch(r"([0-9]+)", response.headers.get("Content-Length", ""))
        if not match or (size := int(match[1])) <= 0:
            raise ValueError("更新文件大小无效")
        return size


def _cdn_release(session, tag, version):
    base = f"{_RELEASES}/download/{tag}/"
    with _get(session, base + "latest.json", accept_status=(404,)) as response:
        if response.status_code == 200:
            data = response.json()
            if not isinstance(data, dict) or data.get("version") != version:
                raise ValueError("更新清单版本不符")
            asset = dict(name=data.get("name"), size=data.get("size"), browser_download_url=data.get("url"))
            name, size, url = _exe_details(asset, tag, version)
            sha, notes = data.get("sha256"), data.get("notes")
            if not isinstance(notes, str) or not isinstance(sha, str) or not re.fullmatch(_HEX, sha):
                raise ValueError("更新清单格式无效")
            return dict(version=version, name=name, size=size, url=url, sha256=sha.lower(), notes=_notes(notes))

    with _get(session, base + "SHA256SUMS.txt", accept_status=(404,)) as response:
        if response.status_code == 404:
            return None
        sums = response.text
    for name in _exe_names(version):
        sha = _checksum(sums, name)
        if sha:
            url = base + name
            return dict(version=version, name=name, size=_probe_size(session, url), url=url, sha256=sha, notes="")
    return None


def _api_release(session, current, discovered):
    with _get(session, LATEST, accept_status=(403, 429)) as response:
        if response.status_code in (403, 429):
            if response.headers.get("X-RateLimit-Remaining") == "0" or "rate limit" in response.text.lower():
                if discovered:
                    raise ValueError(f"发现新版本 v{discovered}，但当前共享网络触发了 GitHub API 匿名限流，请点击「打开 GitHub 发布页」下载")
                raise ValueError(f"当前网络触发了 GitHub API 匿名限流（HTTP {response.status_code}），请稍后重试或打开 GitHub 发布页查看")
            response.raise_for_status()
        data = response.json()
    if not isinstance(data, dict) or not isinstance(data.get("tag_name"), str):
        raise ValueError("发布信息格式无效")
    tag = data["tag_name"].strip()
    if not is_newer(tag, current):
        return None
    version = tag.lstrip("vV")
    assets = [a for a in data.get("assets") or [] if isinstance(a, dict)]
    matches = [a for a in assets if isinstance(a.get("name"), str) and _EXE.fullmatch(a["name"])]
    if not matches:
        raise ValueError("发布页未提供适用的 Windows 程序")
    asset = next((a for name in _exe_names(version) for a in matches if a["name"] == name), None)
    if not asset:
        if len(matches) != 1:
            raise ValueError("发布文件名与软件版本不符")
        asset = matches[0]
    name, size, url = _exe_details(asset, tag, version)
    body = str(data.get("body") or "")
    digest = re.fullmatch(rf"sha256:({_HEX})", str(asset.get("digest")))
    sha = digest[1].lower() if digest else _checksum(body, name, allow_plain=len(matches) == 1)
    info = dict(version=version, name=name, size=size, url=url, sha256=sha, notes=_notes(body))
    sums = next((a for a in assets if a.get("name") == "SHA256SUMS.txt"), None)
    if not sha and sums:
        try:
            with _get(session, _asset_url(sums, tag)) as response:
                info["sha256"] = _checksum(response.text, name)
        except ValueError as exc:
            raise MissingDigest(info) from exc
    if not info["sha256"]:
        raise MissingDigest(info)
    return info


def check_release(current: str = __version__) -> dict | None:
    with _session() as session:
        version = None
        try:
            tag = _latest_tag(session)
            if tag is None or not is_newer(tag, current):
                return None
            version = tag.lstrip("vV")
            info = _cdn_release(session, tag, version)
            if info:
                return info
        except _UnsafeURL:
            raise
        except ValueError:
            # Unavailable page or invalid metadata: independently verify via REST.
            pass
        return _api_release(session, current, version)


def check_writable(directory: Path):
    try:
        with tempfile.NamedTemporaryFile(dir=directory, prefix=".haidou-"):
            pass
    except OSError as exc:
        raise PermissionError("程序所在目录不可写，请移至可写目录，或打开 GitHub 发布页手动下载") from exc


def _sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download_update(release, staged: Path, progress, cancel) -> bool:
    """Retain interrupted transfers for resumption. Publish only verified bytes."""
    if not re.fullmatch(_HEX, release.get("sha256") or ""):
        raise MissingDigest(release)
    if cancel.is_set():
        return False
    target = staged.with_suffix("") if staged.suffix == ".new" else staged
    part = target.with_name(target.name + ".update.part")
    total = release["size"]
    if part.is_symlink() or (part.exists() and part.stat().st_nlink > 1):
        raise ValueError("临时下载文件不能是链接")
    done = part.stat().st_size if part.exists() else 0
    if done > total:
        part.unlink()
        done = 0
    if done < total:
        headers = {"Accept-Encoding": "identity"}
        if done:
            headers["Range"] = f"bytes={done}-"
        with _session() as session:
            with _get(session, release["url"], headers=headers, stream=True) as response:
                if response.status_code == 200:
                    done = 0  # Server ignored Range. Restart instead of appending.
                elif response.headers.get("Content-Range") != f"bytes {done}-{total - 1}/{total}":
                    raise ValueError("更新文件断点续传范围无效")
                progress(done, total)
                with part.open("ab" if done else "wb") as stream:
                    for chunk in response.iter_content(128 * 1024):
                        if cancel.is_set():
                            return False
                        if done + len(chunk) > total:
                            raise ValueError("更新文件超出预期大小")
                        done += stream.write(chunk)
                        progress(done, total)
    if cancel.is_set():
        return False
    if done != total:
        raise ValueError("下载未完成，请重试以继续下载")
    if _sha256(part) != release["sha256"].lower():
        part.unlink()
        raise ValueError("SHA-256 校验失败，已删除临时文件")
    if cancel.is_set():
        return False
    if staged.suffix == ".new":
        part.replace(staged)
    else:
        # Source mode saves the verified EXE for manual use. Never overwrite
        # a user's existing download (rename fails on collision on Windows).
        if staged.exists():
            raise FileExistsError("下载目标已存在，请先移走原文件")
        part.rename(staged)
    return True


def apply_and_restart(staged: Path, release_mutex, expected_sha256: str):
    """Replace in the installation directory so existing shortcuts stay valid."""
    if not getattr(sys, "frozen", False):
        raise RuntimeError("源码运行模式无法替换程序")
    target = Path(sys.executable).resolve()
    backup = target.with_name(target.name + ".old")
    if not target.is_file():
        raise RuntimeError("当前程序已移动，已保留备份，请检查程序目录。")
    if staged != target.with_name(target.name + ".new") or staged.is_symlink():
        raise ValueError("待更新文件位置无效")
    if _sha256(staged) != expected_sha256.lower():
        raise ValueError("待更新文件 SHA-256 校验失败，请重新下载")
    env = dict(os.environ, HAIDOU_WAIT_MUTEX="1", HAIDOU_CLEANUP_OLD=str(backup),
               PYINSTALLER_RESET_ENVIRONMENT="1")
    backup.unlink(missing_ok=True)
    target.replace(backup)
    try:
        staged.replace(target)
    except OSError:
        try:
            backup.replace(target)
        except OSError as exc:
            raise RuntimeError("还原程序失败，请检查程序目录中的 .old 备份") from exc
        raise
    try:
        release_mutex()
        subprocess.Popen([str(target)], env=env)
    except Exception as exc:
        try:
            target.replace(staged)
            backup.replace(target)
        except OSError as rollback:
            raise RestartError("启动失败且还原程序失败，请检查程序目录中的 .old 备份") from rollback
        raise RestartError("启动新版本失败，已还原原程序") from exc
