"""Offline acceptance for the independent software and game data update flows."""
import copy
from datetime import date, timedelta
import hashlib
import json
import os
from pathlib import Path
import sys
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
import requests
from PySide6.QtWidgets import QApplication

from haidou import __main__ as desktop, __version__, app_updater as updater
from haidou.catalog import PUBLIC_DATA
from haidou.controller import Controller
from haidou.ui import MainWindow
from lolhex.data import public


RELEASES = "https://github.com/Grifcc/HexAssistant/releases"
PAGE = RELEASES + "/latest"
API = "https://api.github.com/repos/Grifcc/HexAssistant/releases/latest"
TAG = RELEASES + "/tag/v0.8.2"
BASE = RELEASES + "/download/v0.8.2/"
MANIFEST = BASE + "latest.json"
SUMS = BASE + "SHA256SUMS.txt"
NAME = "HaidouAssistant-0.8.2.exe"
BINARY = b"synthetic executable"
SHA = hashlib.sha256(BINARY).hexdigest()
RELEASE = dict(version="0.8.2", name=NAME, url=BASE + NAME, size=len(BINARY), sha256=SHA, notes="更新说明")


@pytest.fixture(autouse=True)
def offline_requests(monkeypatch):
    monkeypatch.setattr(requests.Session, "send", lambda *a, **kw: pytest.fail("unexpected network"))


def response(body=b"", status=200, **headers):
    result = requests.Response()
    result.status_code = status
    result.headers.update(headers)
    result._content = body if isinstance(body, bytes) else json.dumps(body).encode()
    result._content_consumed = True
    return result


def github(digest="sha256:" + SHA, body="更新说明"):
    asset = dict(name=NAME, browser_download_url=BASE + NAME, size=len(BINARY), digest=digest)
    return dict(tag_name="v0.8.2", assets=[asset], body=body)


@pytest.fixture
def release_http(monkeypatch):
    # A page without a redirect exercises the legacy API fallback by default.
    routes, urls = {PAGE: response()}, []

    def get(session, url, **kw):
        assert session.trust_env is True
        assert session.headers["User-Agent"] == f"HaidouAssistant/{__version__}"
        assert kw["timeout"] == 8 and kw["allow_redirects"] is False
        urls.append(url)
        reply = routes[url]
        return reply(**kw) if callable(reply) else reply

    monkeypatch.setattr(requests.Session, "get", get)
    return routes, urls


def test_semantic_precedence():
    versions = ["v0.7.0", "0.8.0-alpha", "0.8.0-alpha.1", "0.8.0-beta", "v0.8.0-rc.2",
                "0.8.0-rc.10", "0.8.0", "0.10.0", "1.0.0"]
    assert sorted(reversed(versions), key=updater.version_key) == versions
    assert updater.is_newer("0.8.0", "0.7.0")
    assert not updater.is_newer("0.8.0-rc.1", "0.8.0")
    assert not updater.is_newer("v0.8.0+local", "0.8.0")
    with pytest.raises(ValueError):
        updater.version_key("release/v0.8.0")


def test_requests_receives_proxy_and_ca_bundle(monkeypatch):
    proxy, bundle = "http://127.0.0.1:8888", "test-ca-bundle.pem"
    monkeypatch.setenv("HTTPS_PROXY", proxy)
    monkeypatch.setenv("NO_PROXY", "localhost")
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", bundle)

    def send(session, request, **kwargs):
        assert request.url == PAGE
        assert kwargs["proxies"]["https"] == proxy and kwargs["verify"] == bundle
        return response(status=302, Location=TAG)

    monkeypatch.setattr(requests.Session, "send", send)
    assert updater.check_release("0.8.2") is None


@pytest.mark.parametrize("location", [RELEASES + "/tag/v0.8.1", "/Grifcc/HexAssistant/releases/tag/%760.8.0",
                                      RELEASES, None])
def test_current_or_no_releases_never_calls_api(release_http, location):
    routes, urls = release_http
    routes[PAGE] = response(status=302, Location=location) if location else response(status=404)
    routes[API] = response(status=403, **{"X-RateLimit-Remaining": "0"})
    assert updater.check_release("0.8.1") is None
    assert urls == [PAGE]


def test_release_manifest_without_api(release_http):
    routes, urls = release_http
    routes[PAGE] = response(status=302, Location=TAG)
    notes = "更新说明" * 51
    routes[MANIFEST] = response(dict(RELEASE, tag="v0.8.2", sha256=SHA.upper(), notes=f"{SHA}\n## {notes}"))
    assert updater.check_release("0.8.1") == dict(RELEASE, notes=notes[:200])
    assert urls == [PAGE, MANIFEST]


@pytest.mark.parametrize("field,value", [("version", "0.8.3"), ("name", "Other.exe"),
                                         ("name", "HaidouAssistant-0.7.0.exe"), ("url", BASE + "wrong.exe"),
                                         ("size", True), ("size", 0), ("sha256", "x" * 64), ("notes", 123)])
def test_invalid_manifest_is_not_trusted(release_http, field, value):
    routes, urls = release_http
    routes[PAGE] = response(status=302, Location=TAG)
    manifest = {**RELEASE, field: value}
    if field == "name":
        manifest["url"] = BASE + value
    routes[MANIFEST] = response(manifest)
    routes[SUMS] = response(status=404)
    routes[API] = response(github())
    assert updater.check_release("0.8.1") == RELEASE
    assert urls[-1] == API


@pytest.mark.parametrize("name,status", [(NAME, 206), ("HaidouAssistant.exe", 200)])
def test_checksums_and_size_without_api_or_reading_exe(release_http, name, status):
    routes, urls = release_http
    cdn = "https://release-assets.githubusercontent.com/file"
    routes[PAGE] = response(status=302, Location=TAG)
    routes[MANIFEST] = response(status=404)
    routes[SUMS] = response(f"{'0' * 64}  other.exe\n{SHA.upper()}  {name}\n".encode())
    routes[BASE + name] = response(status=302, Location=cdn)
    headers = ({"Content-Range": "bytes 0-0/118000000", "Content-Length": "1"} if status == 206
               else {"Content-Length": "118000000"})
    probe = response(status=status, **headers)
    probe._content = probe._content_consumed = False
    probe.raw = Mock()
    probe.raw.stream.side_effect = AssertionError("release check must not read the executable")
    routes[cdn] = Mock(return_value=probe)
    assert updater.check_release("0.8.1") == dict(RELEASE, name=name, url=BASE + name, size=118000000, notes="")
    assert urls == [PAGE, MANIFEST, SUMS, BASE + name, cdn]
    kwargs = routes[cdn].call_args.kwargs
    assert kwargs["stream"] is True and kwargs["headers"]["Range"] == "bytes=0-0"
    probe.raw.close.assert_called_once()


def test_partial_response_length_is_not_the_executable_size(release_http):
    routes, urls = release_http
    routes[PAGE] = response(status=302, Location=TAG)
    routes[MANIFEST] = response(status=404)
    routes[SUMS] = response(f"{SHA}  {NAME}\n".encode())
    routes[BASE + NAME] = response(status=206, **{"Content-Length": "1", "Content-Range": "bytes 0-0/*"})
    routes[API] = response(github())
    assert updater.check_release("0.8.1") == RELEASE
    assert urls == [PAGE, MANIFEST, SUMS, BASE + NAME, API]


def test_missing_metadata_falls_back_to_api_and_prefers_digest(release_http):
    routes, urls = release_http
    routes[PAGE] = response(status=302, Location=TAG)
    routes[MANIFEST] = routes[SUMS] = response(status=404)
    routes[API] = response(github(body="更新说明\nSHA-256: " + "1" * 64))
    assert updater.check_release("0.8.1") == RELEASE
    assert urls == [PAGE, MANIFEST, SUMS, API]


def test_api_skips_current_release(release_http):
    routes, urls = release_http
    routes[API] = response(github())
    assert updater.check_release("v0.8.2") is None
    assert urls == [PAGE, API]


def test_page_timeout_and_unrelated_forbidden_are_not_a_rate_limit(release_http):
    routes, urls = release_http
    routes[PAGE] = Mock(side_effect=requests.Timeout())
    routes[API] = response(b"Forbidden", status=403)
    with pytest.raises(ValueError, match="网络连接") as error:
        updater.check_release()
    assert "限流" not in str(error.value)
    assert urls == [PAGE, API]


@pytest.mark.parametrize("status", [403, 429])
@pytest.mark.parametrize("known", [True, False])
def test_api_rate_limit_preserves_discovered_version(release_http, known, status):
    routes, urls = release_http
    if known:
        routes[PAGE] = response(status=302, Location=TAG)
        routes[MANIFEST] = routes[SUMS] = response(status=404)
    routes[API] = (response(status=403, **{"X-RateLimit-Remaining": "0"}) if status == 403
                   else response(b"API rate limit exceeded", status=429))
    with pytest.raises(ValueError, match="GitHub API 匿名限流.*GitHub 发布页") as error:
        updater.check_release("0.8.1")
    assert ("v0.8.2" if known else f"HTTP {status}") in str(error.value)
    assert urls == ([PAGE, MANIFEST, SUMS, API] if known else [PAGE, API])


@pytest.mark.parametrize("source", ["body", "file", "unrelated", "missing"])
def test_digest_fallback_must_bind_to_selected_asset(source, release_http):
    routes, urls = release_http
    info = github(digest="sha256:" + "z" * 64)
    if source == "body":
        info["body"] = "更新说明\nSHA-256: " + SHA.upper()
    if source in ("file", "unrelated"):
        info["assets"].append(dict(name="SHA256SUMS.txt", browser_download_url=SUMS))
        name = NAME if source == "file" else "wrong.exe"
        routes[SUMS] = response(f"{SHA} *{name}\n".encode())
    routes[API] = response(info)
    if source in ("missing", "unrelated"):
        with pytest.raises(updater.MissingDigest, match="SHA-256") as error:
            updater.check_release("0.8.0")
        assert not error.value.release["sha256"]
    else:
        assert updater.check_release("0.8.0") == RELEASE
    if SUMS in routes:
        assert urls[-1] == SUMS


@pytest.mark.parametrize("field,value", [("name", "Other-0.8.2.exe"), ("name", NAME + ".zip"),
                                        ("size", 0), ("browser_download_url", "http://github.com/file")])
def test_reject_invalid_asset(field, value, release_http):
    routes, _ = release_http
    release = github()
    release["assets"][0][field] = value
    routes[API] = response(release)
    with pytest.raises(ValueError):
        updater.check_release("0.8.0")


def test_never_follow_downgrade(monkeypatch):
    get = Mock(return_value=response(status=302, Location="http://github.com/file"))
    monkeypatch.setattr(requests.Session, "get", get)
    with pytest.raises(ValueError, match="HTTPS"):
        updater.check_release()
    assert get.call_count == 1 and not get.call_args.kwargs["allow_redirects"]


@pytest.mark.parametrize("url", ["https://github.com:8443/file", "https://user@github.com/file",
                                 "https://githubusercontent.com.example.org/file"])
def test_download_rechecks_every_redirect(release_http, tmp_path, url):
    routes, urls = release_http
    cdn = "https://release-assets.githubusercontent.com/file"
    routes[BASE + NAME] = response(status=302, Location=cdn)
    routes[cdn] = response(status=307, Location=url)
    with pytest.raises(ValueError, match="HTTPS"):
        updater.download_update(RELEASE, tmp_path / "app.exe.new", Mock(), Event())
    assert urls == [BASE + NAME, cdn]


def test_do_not_accept_mismatched_release_even_with_valid_hash(release_http):
    routes, _ = release_http
    info = github()
    old = "HaidouAssistant-0.7.0.exe"
    info["assets"][0].update(name=old, browser_download_url=BASE + old)
    routes[API] = response(info)
    with pytest.raises(ValueError, match="版本"):
        updater.check_release("0.8.0")


@pytest.mark.parametrize("honor_range", [True, False])
def test_cancel_then_resume_or_restart_from_zero(tmp_path, monkeypatch, honor_range):
    cancel = Event()
    staged = tmp_path / "助手.exe.new"
    part = tmp_path / "助手.exe.update.part"
    initial = response(BINARY)
    initial.iter_content = lambda _: iter([BINARY[:5], BINARY[5:]])
    total = len(BINARY)
    resumed = (response(BINARY[5:], 206, **{"Content-Range": f"bytes 5-{total-1}/{total}"})
               if honor_range else response(BINARY))
    get = Mock(side_effect=[initial, response(status=302, Location="https://release-assets.githubusercontent.com/file"),
                            resumed])
    monkeypatch.setattr(requests.Session, "get", get)
    assert not updater.download_update(RELEASE, staged, lambda n, _: n and cancel.set(), cancel)
    assert part.read_bytes() == BINARY[:5] and not staged.exists()
    cancel.clear()
    progress = Mock()
    assert updater.download_update(RELEASE, staged, progress, cancel)
    for call in get.call_args_list[1:]:
        assert call.kwargs["headers"]["Range"] == "bytes=5-"
        assert call.kwargs["stream"] and not call.kwargs["allow_redirects"]
    progress.assert_called_with(total, total)
    assert not part.exists() and staged.read_bytes() == BINARY


def test_invalid_range_and_checksum_do_not_publish(tmp_path, monkeypatch):
    staged, part = tmp_path / "app.exe.new", tmp_path / "app.exe.update.part"
    part.write_bytes(b"stale")
    get = Mock(side_effect=[response(BINARY[5:], 206, **{"Content-Range": "bytes 8-9/10"}),
                            response(b"x" * len(BINARY))])
    monkeypatch.setattr(requests.Session, "get", get)
    with pytest.raises(ValueError, match="范围"):
        updater.download_update(RELEASE, staged, Mock(), Event())
    assert part.read_bytes() == b"stale"
    with pytest.raises(ValueError, match="SHA-256"):
        updater.download_update(RELEASE, staged, Mock(), Event())
    assert not staged.exists() and not part.exists()


@pytest.fixture
def installation(tmp_path, monkeypatch):
    target = tmp_path / "我的原名-0.8.0.exe"
    staged, backup = Path(str(target) + ".new"), Path(str(target) + ".old")
    target.write_bytes(b"old")
    staged.write_bytes(BINARY)
    monkeypatch.setattr(sys, "executable", str(target))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    popen = Mock()
    monkeypatch.setattr(updater.subprocess, "Popen", popen)
    return target, staged, backup, popen


def test_source_and_tamper_guard(installation, monkeypatch):
    target, staged, backup, popen = installation
    monkeypatch.setattr(sys, "frozen", False)
    with pytest.raises(RuntimeError, match="源码"):
        updater.apply_and_restart(staged, Mock(), SHA)
    monkeypatch.setattr(sys, "frozen", True)
    staged.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="SHA-256"):
        updater.apply_and_restart(staged, Mock(), SHA)
    assert target.read_bytes() == b"old" and not backup.exists() and not popen.called


def test_replace_preserves_name_releases_guard_before_child(installation):
    target, staged, backup, popen = installation
    backup.write_bytes(b"stale")
    release = Mock()

    def launch(command, env):
        release.assert_called_once_with()
        assert command == [str(target)] and target.read_bytes() == BINARY
        assert env["HAIDOU_WAIT_MUTEX"] == "1" and env["HAIDOU_CLEANUP_OLD"] == str(backup)
        assert env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"

    popen.side_effect = launch
    updater.apply_and_restart(staged, release, SHA)
    assert popen.called and backup.read_bytes() == b"old" and not staged.exists()


def test_staged_move_failure_rolls_back_before_unlock(installation, monkeypatch):
    target, staged, backup, popen = installation
    replace = Path.replace
    release = Mock()

    def failing(path, other):
        if path == staged:
            raise PermissionError("locked")
        return replace(path, other)

    monkeypatch.setattr(Path, "replace", failing)
    with pytest.raises(PermissionError):
        updater.apply_and_restart(staged, release, SHA)
    assert target.read_bytes() == b"old" and staged.exists() and not backup.exists()
    assert not release.called and not popen.called


def test_missing_target_cannot_erase_only_backup(installation):
    target, staged, backup, popen = installation
    target.rename(backup)
    with pytest.raises(RuntimeError, match="备份"):
        updater.apply_and_restart(staged, Mock(), SHA)
    assert not popen.called and backup.read_bytes() == b"old"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows named mutex")
def test_real_mutex_handoff_and_timeout(tmp_path, monkeypatch):
    sleeps = []
    with desktop._instance_guard(tmp_path) as old:
        assert old
        with desktop._instance_guard(tmp_path) as duplicate:
            assert not duplicate
        monkeypatch.setenv("HAIDOU_WAIT_MUTEX", "1")
        monkeypatch.setattr(desktop, "time", SimpleNamespace(monotonic=lambda: sum(sleeps), sleep=sleeps.append))
        with desktop._instance_guard(tmp_path) as timeout:
            assert not timeout and sum(sleeps) == pytest.approx(10)
        assert "HAIDOU_WAIT_MUTEX" not in os.environ
        monkeypatch.setenv("HAIDOU_WAIT_MUTEX", "1")
        desktop.time.sleep = lambda seconds: (sleeps.append(seconds), old.release())
        with desktop._instance_guard(tmp_path) as child:
            assert child and sleeps[-1] == pytest.approx(.15)
            assert not old.acquire()
        assert old.acquire()


def test_cleanup_is_daemon_limited_to_own_backup_and_retries(installation, monkeypatch):
    target, staged, backup, _ = installation
    backup.write_bytes(b"old")
    monkeypatch.setenv("HAIDOU_CLEANUP_OLD", str(staged))
    assert desktop._start_old_cleanup() is None and staged.exists()
    monkeypatch.setenv("HAIDOU_CLEANUP_OLD", str(backup))
    unlink = Path.unlink
    attempts = []

    def transient(path, **kw):
        attempts.append(path)
        if len(attempts) == 1:
            raise PermissionError("bootloader busy")
        return unlink(path, **kw)

    monkeypatch.setattr(Path, "unlink", transient)
    thread = desktop._start_old_cleanup()
    assert thread.daemon and "HAIDOU_CLEANUP_OLD" not in os.environ
    thread.join(3)
    assert attempts == [backup, backup] and not backup.exists()
    assert target.read_bytes() == b"old" and staged.exists()
    backup.write_bytes(b"stale")
    desktop._start_old_cleanup().join(3)
    assert not backup.exists()


@pytest.fixture
def ui(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    home = tmp_path / "profile"
    monkeypatch.setenv("ARAMHEX_HOME", str(home / "recognition"))
    controller = Controller(home)
    controller.timer.stop()
    jobs = []
    monkeypatch.setattr(controller.executor, "submit", jobs.append)
    window = MainWindow(controller)
    window.show()
    app.processEvents()
    yield controller, window, jobs
    window.close()
    window.deleteLater()
    controller.close()
    app.processEvents()


def test_manual_software_check_missing_digest_and_read_only(ui, monkeypatch, installation, release_http):
    c, w, jobs = ui
    routes, urls = release_http
    routes[API] = Mock(side_effect=[response(github(None)), response(github())])
    w.navigation.setCurrentRow(3)
    assert not jobs and not urls
    w.check_app_button.click()
    jobs.pop()()
    assert "缺少" in w.app_update_status.text() and "0.8.2" in w.app_update_status.text()
    assert not w.download_app_button.isEnabled()
    c.download_app_update()
    assert not jobs
    w.check_app_button.click()
    jobs.pop()()
    assert w.download_app_button.isEnabled()
    monkeypatch.setattr(updater, "tempfile", SimpleNamespace(NamedTemporaryFile=Mock(side_effect=PermissionError())))
    w.download_app_button.click()
    jobs.pop()()
    assert "不可写" in w.app_update_status.text() and w.release_button.isEnabled()
    assert urls == [PAGE, API, PAGE, API]


def test_app_ui_progress_cancel_and_close(ui, installation, monkeypatch):
    c, w, jobs = ui
    monkeypatch.setattr(updater, "check_release", lambda: RELEASE)
    w.update_link.click()
    assert w.navigation.currentRow() == 3 and len(jobs) == 1
    jobs.pop()()
    assert "更新说明" in w.app_update_status.text() and "0.8.2" in w.app_update_status.text()
    assert "SHA-256" in w.app_update_status.text() and not w.restart_button.isEnabled()
    events = []
    c._download_progress.connect(events.append)

    def cancel_midway(release, staged, progress, cancel):
        assert staged == installation[1]
        for _ in range(2000):
            progress(10, 20)
        assert len(events) < 10
        assert w.app_progress.value() == 50 and "50%" in w.app_progress_text.text()
        w.cancel_app_button.click()
        assert cancel.is_set()
        return False

    monkeypatch.setattr(updater, "download_update", cancel_midway)
    w.download_app_button.click()
    assert w.app_progress.isVisible() and w.cancel_app_button.isVisible()
    jobs.pop()()
    assert "已取消" in w.app_update_status.text() and not w.app_progress.isVisible()
    w.download_app_button.click()
    cancel = c._download_cancel
    assert not cancel.is_set()
    c.close()
    assert cancel.is_set()
    jobs.pop()()
    assert not c._app_staged


def test_verified_restart_block_and_failed_child_reacquires_guard(ui, installation, monkeypatch, release_http):
    c, w, jobs = ui
    target, staged, backup, popen = installation
    staged.unlink()
    routes, _ = release_http
    routes[API] = response(github())
    routes[BASE + NAME] = response(BINARY)
    c.release_mutex = Mock()
    c.reacquire_mutex = Mock(return_value=True)
    w.update_link.click()
    jobs.pop()()
    w.download_app_button.click()
    worker = Thread(target=jobs.pop())
    worker.start()
    worker.join()
    QApplication.processEvents()
    assert w.restart_button.isEnabled() and staged.read_bytes() == BINARY
    for phase, observing in (("champ_select", False), ("ingame", False), ("client", True)):
        c.session.update_live({"phase": phase})
        c.engine.observing = observing
        w.refresh()
        assert not w.restart_button.isEnabled() and "停止观察" in w.app_update_status.text()
        c.restart_to_update()
        assert not popen.called and not c.release_mutex.called
    c.engine.observing = False
    popen.side_effect = OSError("cannot launch")
    w.refresh()
    w.restart_button.click()
    assert target.read_bytes() == b"old" and not backup.exists() and staged.read_bytes() == BINARY
    c.release_mutex.assert_called_once_with()
    c.reacquire_mutex.assert_called_once_with()
    assert "还原" in w.app_update_status.text()
    quit_app = Mock()
    monkeypatch.setattr("haidou.controller.QCoreApplication", SimpleNamespace(quit=quit_app))
    popen.side_effect = None
    w.restart_button.click()
    quit_app.assert_called_once_with()
    assert target.read_bytes() == BINARY and backup.read_bytes() == b"old"


def test_source_download_away_from_interpreter(ui, tmp_path, monkeypatch, release_http):
    c, w, jobs = ui
    downloads = tmp_path / "downloads"
    monkeypatch.setattr("haidou.controller.QStandardPaths.writableLocation", lambda _: str(downloads))
    routes, urls = release_http
    routes[PAGE] = response(status=302, Location=TAG)
    routes[MANIFEST] = response(RELEASE)
    routes[BASE + NAME] = response(BINARY)
    restart = Mock()
    monkeypatch.setattr(updater, "apply_and_restart", restart)
    w.update_link.click()
    jobs.pop()()
    w.download_app_button.click()
    jobs.pop()()
    assert (downloads / "HaidouAssistant" / NAME).read_bytes() == BINARY
    assert urls == [PAGE, MANIFEST, BASE + NAME]
    assert "源码运行模式" in w.app_update_status.text()
    assert w.restart_button.isVisible() and not w.restart_button.isEnabled()
    c.restart_to_update()
    assert not restart.called


def test_failed_relaunch_cannot_leave_an_unguarded_process(ui, installation, monkeypatch):
    c, w, jobs = ui
    target, staged, _, popen = installation
    c._app_staged, c._app_release = staged, RELEASE
    c.release_mutex = Mock()
    c.reacquire_mutex = Mock(side_effect=OSError("busy"))
    popen.side_effect = OSError("blocked")
    quit_app = Mock()
    monkeypatch.setattr("haidou.controller.QCoreApplication", SimpleNamespace(quit=quit_app))
    c.restart_to_update()
    assert c.release_mutex.called and c.reacquire_mutex.called
    quit_app.assert_called_once_with()
    assert target.read_bytes() == b"old"


def test_daily_startup_manual_and_offline(ui, monkeypatch):
    c, w, jobs = ui
    original = c.catalog.store.dataset
    get = Mock(side_effect=lambda *a, **kw: response(original.manifest))
    monkeypatch.setattr(requests.Session, "get", get)
    toast = w.toast.text()
    assert c.data_check_mode == "daily" and not c.last_data_check_day
    c.check_data_at_startup()
    c.check_data_at_startup()
    assert len(jobs) == 1
    jobs.pop()()
    assert w.toast.text() == toast and "今日已检查" in w.data_check_status.text()
    assert w.data_update_bar.isHidden() and c.catalog.store.dataset is original
    day = date.today()
    prefs = c.home / "preferences.json"
    assert json.loads(prefs.read_text("utf-8"))["last_data_check_day"] == day.isoformat()
    assert [f for f in c.home.rglob("*") if f.is_file()] == [prefs]
    c.check_data_at_startup()
    assert not jobs
    second = Controller(c.home)
    try:
        second.check_data_at_startup()
        assert second.last_data_check_day == day.isoformat() and not second._pending
    finally:
        second.close()
    c.last_data_check_day = (day - timedelta(days=1)).isoformat()
    c.check_data_at_startup()
    jobs.pop()()
    w.data_check_mode.setCurrentIndex(1)
    assert c.data_check_mode == "startup"
    c.check_data_at_startup()
    jobs.pop()()
    w.data_check_mode.setCurrentIndex(2)
    c.last_data_check_day = ""
    c.check_data_at_startup()
    assert not jobs and json.loads(prefs.read_text("utf-8"))["data_check_mode"] == "manual"
    w.stats_check_data.click()
    jobs.pop()()
    assert "当前游戏统计数据已是最新" in w.toast.text()
    assert get.call_count == 4 and all(call.args[0] == PUBLIC_DATA + "/latest.json" for call in get.call_args_list)
    c.set_data_check_mode("startup")
    c.offline = True
    c.check_data_at_startup()
    c.check_app_update()
    c.check_data_update()
    assert not jobs


@pytest.mark.parametrize("bad", [{"patch": ""}, {"seq": True}, {"files": {}}, {"snapshot_at": "?"}, {"path": "../x"}])
def test_invalid_manifest_does_not_consume_daily_check(ui, monkeypatch, bad):
    c, w, jobs = ui
    old = c.catalog.store.dataset
    get = Mock(return_value=response({**old.manifest, **bad}))
    monkeypatch.setattr(requests.Session, "get", get)
    toast = w.toast.text()
    c.check_data_at_startup()
    jobs.pop()()
    assert not c.last_data_check_day and w.toast.text() == toast
    assert not c.pending_data_update and "失败" in w.data_check_status.text()
    assert c.catalog.store.dataset is old and not any(f.is_file() for f in c.home.rglob("*"))


@pytest.mark.parametrize("scenario", ["banner", "later", "bad_sha", "hold"])
def test_pinned_manifest_requires_confirmation_before_real_activation(ui, monkeypatch, scenario):
    c, w, jobs = ui
    old = c.catalog.store.dataset
    remote = copy.deepcopy(old.manifest)
    remote["seq"] += 1
    urls = []
    files = remote["files"]
    assert len(files) == 26
    prefix = f"{PUBLIC_DATA}/{remote['path']}/"

    def get(session, url, **kw):
        assert not session.trust_env
        urls.append(url)
        if url == PUBLIC_DATA + "/latest.json":
            assert kw["timeout"] <= 8 and not kw["allow_redirects"]
            return response(remote)
        assert url.startswith(prefix) and session.max_redirects == 0
        name = url[len(prefix):]
        assert name in files
        body = (public.BUNDLED_DIR / name).read_bytes()
        if scenario == "bad_sha" and name == "heroes.json":
            body = b"x" * len(body)
        if scenario == "hold" and name == "heroes.json":
            c.session.update_live({"phase": "ingame"})
        return response(body)

    monkeypatch.setattr(requests.Session, "get", get)
    static = Mock(return_value="静态资料已更新")
    monkeypatch.setattr(c.catalog.store, "refresh_static", static)
    c.check_data_at_startup()
    jobs.pop()()
    pending = c.snapshot()["data_update"]["pending_data_update"]
    assert pending == dict(patch=old.patch, seq=old.seq + 1, date=old.snapshot_at,
                           total_bytes=sum(f["size"] for f in files.values()))
    assert urls == [PUBLIC_DATA + "/latest.json"] and c.catalog.store.dataset is old
    assert {f.name for f in c.home.rglob("*") if f.is_file()} == {"preferences.json"}
    assert w.data_update_bar.isVisible() and "MiB" in w.data_update_notice.text()
    w.navigation.setCurrentRow(2)
    assert w.data_update_bar.isVisible()
    if scenario == "later":
        w.data_update_later.click()
        w.navigation.setCurrentRow(3)
        assert w.data_update_bar.isHidden() and w.apply_data_button.isVisible() and w.apply_data_button.isEnabled()
        w.apply_data_button.click()
    else:
        w.data_update_now.click()
    assert len(jobs) == 1 and not w.apply_data_button.isEnabled()
    jobs.pop()()
    assert urls.count(PUBLIC_DATA + "/latest.json") == 1
    if scenario in ("bad_sha", "hold"):
        assert c.catalog.store.dataset is old and c.pending_data_update and not static.called
        assert not c.catalog.store.downloaded.exists()
        assert ("赛后" if scenario == "hold" else "校验失败") in w.toast.text()
        if scenario == "bad_sha":
            return
        assert not w.data_update_now.isEnabled()
        c.session.update_live({"phase": "client"})
        w.refresh()
        w.data_update_now.click()
        jobs.pop()()  # Revalidate the completed staging folder without another download.
    assert urls[1:] == [prefix + name for name in files]
    static.assert_called_once_with()
    assert c.catalog.store.dataset is not old and c.catalog.store.dataset.seq == old.seq + 1
    assert not c.pending_data_update and w.data_update_bar.isHidden() and w.apply_data_button.isHidden()
    assert f"第 {old.seq + 1} 期" in w.data_label.text() and "已更新" in w.toast.text()
