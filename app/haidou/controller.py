from __future__ import annotations

import copy
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from threading import Event
from typing import Callable
from PySide6.QtCore import QCoreApplication, QObject, QStandardPaths, QTimer, Signal
from . import __version__, app_updater
from .catalog import Catalog
from .context import SessionStore
from .engine import PersonalEngine
from .history import Repository
from .hotkeys import GlobalHotkeys
from .match_data import merge_roster
from .offer_context import enemy_profile
from .opponents import OpponentHistory
from .providers import LcuProvider, LiveProvider, LoginChanged, ProviderError, StaleConnection
from .recommendation import recommend_items


@dataclass
class _Job:
    work: Callable
    done: Callable | None
    token: object = field(default_factory=object)
    value: object = None
    error: str | None = None
    disconnected: bool = False


class Controller(QObject):
    MAX_POLL_FAILURES = 3
    DATA_CHECK_MODES = ("daily", "startup", "manual")
    changed = Signal()
    history_cleared = Signal()
    message = Signal(str)
    toggle_hud = Signal()
    _completed = Signal(object)
    _download_progress = Signal(object)
    app_progress_changed = Signal(object, object)

    def __init__(self, home: Path, offline=False):
        super().__init__()
        self.home = Path(home)
        self.home.mkdir(parents=True, exist_ok=True)
        self.catalog = Catalog(self.home / "data")
        self.session = SessionStore()
        self.repo = Repository()
        self.engine = PersonalEngine(self.catalog, self.session, self.home / "recognition")
        self.offline = offline
        state = "离线模式" if offline else "未连接"
        self.connection = {"lcu": state, "live": state, "ocr": "未启动"}
        self.status_text = "离线统计已就绪；可手动选择英雄与海克斯"
        self.lcu = None
        self.live = LiveProvider()
        self.executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="haidou")
        self._pending: dict[str, _Job] = {}
        self._closed = False
        self._last_poll = 0.0
        self._last_poll_key = None
        self._connecting = None
        self._connected = False
        self.account = {}
        self.history_revision = 0
        self._history_game_session = None
        self.auto_connect = True
        self.auto_opponents = True
        self.data_check_mode = "daily"
        self.last_data_check_day = ""
        self.data_check_status = ""
        self.pending_data_update = None
        self._data_dismissed = False
        self._app_release = self._app_staged = None
        self._app_status = "仅在点击检查时访问 GitHub。"
        self._download_cancel = Event()
        self._downloaded = 0
        self._download_progress.connect(self._on_download_progress)
        self.release_mutex = self.reacquire_mutex = None
        self.hotkeys_enabled = True
        self.hotkeys = GlobalHotkeys(self._handle_hotkey)
        self._selection_hero = None
        self.overlay_anchor: tuple[float, float] | None = None
        self.opponent_history = OpponentHistory(self)
        self._poll_failures = 0
        self._live_game_id = None
        self._last_live_time = None
        self._eval_key = None
        self._eval = {"slots": [], "advice": "请选择英雄与当前候选海克斯"}
        self._items = []
        self._enemy_profile = None
        self._completed.connect(self._finish_job)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(500)
        self._read_preferences()

    def _read_preferences(self):
        try:
            pref = json.loads((self.home / "preferences.json").read_text(encoding="utf-8"))
            if not isinstance(pref, dict):
                return
            self.auto_connect = bool(pref.get("auto_connect", True))
            self.auto_opponents = bool(pref.get("auto_opponents", True))
            if pref.get("data_check_mode") in self.DATA_CHECK_MODES:
                self.data_check_mode = pref["data_check_mode"]
            try:
                day = pref.get("last_data_check_day")
                if day and date.fromisoformat(day).isoformat() == day:
                    self.last_data_check_day = day
            except (TypeError, ValueError):
                pass
            self.hotkeys_enabled = pref.get("hotkeys_enabled", True) is True
            self.overlay_anchor = self._validated_anchor(pref.get("overlay_anchor"))
            if pref.get("hero_id"):
                self.engine.set_hero(pref["hero_id"], source="preference")
            self.set_band(pref.get("band", "all"))
        except (OSError, ValueError, TypeError):
            pass

    def _save_preferences(self):
        from lolhex.config import atomic_write_text
        ctx = self.session.snapshot()
        atomic_write_text(self.home / "preferences.json", json.dumps({
            "hero_id": ctx.get("champion_id"), "band": ctx.get("band", "all"),
            "overlay_anchor": self.overlay_anchor,
            "hotkeys_enabled": self.hotkeys_enabled,
            "data_check_mode": self.data_check_mode, "last_data_check_day": self.last_data_check_day,
            "auto_connect": self.auto_connect, "auto_opponents": self.auto_opponents}, ensure_ascii=False))

    @staticmethod
    def _validated_anchor(value):
        if (isinstance(value, (list, tuple)) and len(value) == 2
                and all(type(n) in (int, float) and 0 <= n <= 1 for n in value)):
            return tuple(value)
        return None

    def set_overlay_anchor(self, anchor):
        anchor = self._validated_anchor(anchor)
        if anchor != self.overlay_anchor:
            self.overlay_anchor = anchor
            try:
                self._save_preferences()
            except OSError:
                self.message.emit("浮窗位置已调整，但无法保存到本地。")

    def set_auto_options(self, connect, opponents):
        self.auto_connect, self.auto_opponents = bool(connect), bool(opponents)
        self._save_preferences()

    def set_hotkeys_enabled(self, enabled):
        self.hotkeys_enabled = bool(enabled)
        self._sync_hotkeys()
        self.changed.emit()
        self._save_preferences()

    def _sync_hotkeys(self):
        if self._closed or not self.engine.observing or not self.hotkeys_enabled:
            self.hotkeys.stop()
            return
        self.hotkeys.start()
        if self.hotkeys.unavailable:
            keys = "、".join("Alt+" + key for key in self.hotkeys.unavailable)
            self.message.emit(f"快捷键 {keys} 未能注册，请检查是否被其他程序占用。")

    def _handle_hotkey(self, key):
        if self._closed or not self.engine.observing or not self.hotkeys_enabled:
            return
        if key == "H":
            self.toggle_hud.emit()
            return
        ctx = self.session.snapshot()
        chosen = ctx["confirmed_augments"]
        if key == "Z":
            if chosen:
                self.status_text = "已撤回选择：" + self.catalog.augment_name(chosen[-1])
                self.remove_augment(chosen[-1])
            return
        group = ctx["last_offer"]
        if not group or group["choice"] or key not in ("1", "2", "3", "4"):
            return
        index = int(key) - 1
        slots = group["slots"]
        if index >= len(slots) or not slots[index] or slots[index] in chosen:
            return
        try:
            # As on a HUD click, sync OCR *after* capturing the intended
            # group. A reroll in between must reject, never redirect, a pick.
            self.confirm_augment(slots[index], group["id"], index)
        except ValueError as exc:
            self.message.emit(str(exc))

    def connect_at_startup(self):
        if self.auto_connect and not self.offline and self.lcu is None and not self._closed:
            self.connect_client()

    def _job(self, key, work, done=None):
        if key in self._pending or self._closed:
            return
        self._pending[key] = _Job(work, done)
        token = self._pending[key].token
        if key != "poll":
            self.changed.emit()

        # Only queue a token in Qt. Cancelling a job also releases any result
        # waiting for delivery and lets a new session reuse the same key.
        def run():
            job = self._pending.get(key)
            if job is None or job.token is not token:
                return
            try:
                job.value = job.work()
            except Exception as exc:
                job.error = str(exc) or type(exc).__name__
                job.disconnected = isinstance(exc, (StaleConnection, LoginChanged))
            if self._pending.get(key) is job:
                self._completed.emit((key, token))
        self.executor.submit(run)

    def _finish_job(self, result):
        key, token = result
        job = self._pending.get(key)
        if self._closed or job is None or job.token is not token:
            return
        del self._pending[key]
        try:
            if job.disconnected and key in ("history", "opponent"):
                self._disconnect_lcu()
                self._announce_lcu(job.error)
            elif job.done:
                job.done(job.value, job.error)
            elif job.error:
                self.status_text = job.error
                self.message.emit(job.error)
        except Exception as exc:
            self.status_text = "处理结果失败：" + str(exc)
            self.message.emit(self.status_text)
        if key == "poll":
            self._publish_poll()
        else:
            self.changed.emit()

    def _publish_poll(self, state_key=None):
        # A poll by itself changes no controls. Continue polling on schedule,
        # but only rebuild the active page for an actual change.
        key = (state_key or self.engine.state_key(self.session.snapshot()),
               self.engine.observing, self._connected, self.account.copy(),
               self.connection.copy(), self.status_text, self.history_revision)
        if key != self._last_poll_key:
            self._last_poll_key = key
            self.changed.emit()

    def _tick(self):
        if self._closed:
            return
        state_key = None
        if self.engine.observing:
            try:
                snap = self.engine.snapshot()
                self._sync_history_game(self.session.snapshot())
                state_key = snap.get("state_key")
                vis = snap.get("vision", {})
                self.connection["ocr"] = "识别中" if snap.get("game_window") else "等待游戏窗口"
                if vis.get("blank"):
                    self.connection["ocr"] = "截图为空：请使用无边框/窗口模式"
            except Exception as exc:
                self.connection["ocr"] = "识别状态异常：" + type(exc).__name__
        # Keep the gold gap and wait estimate in step with the game clock.
        interval = 1 if self._last_live_time is not None else 2
        if not self.offline and (self.lcu is not None or self.engine.observing) and time.monotonic() - self._last_poll >= interval:
            self._last_poll = time.monotonic()
            self._poll_clients()
        self._publish_poll(state_key)

    def _recompute(self):
        ctx = self.session.snapshot()
        key = self.engine.state_key(ctx)
        if key != self._eval_key:
            with self.catalog.lock, self.catalog.store._lock:
                last = ctx.get("last_offer") or {}
                display = ctx if ctx["offer"] or not last else {**ctx, "offer": last["slots"]}
                self._eval = self.engine.evaluate_context(display)
                self._enemy_profile = enemy_profile(self.catalog, ctx)
                self._items = recommend_items(self.catalog, ctx, profile=self._enemy_profile)
            self._eval_key = key
        return ctx

    def snapshot(self):
        ctx = self._recompute()
        if self._connected and not self._closed:
            self._sync_history_game(ctx)
            self.opponent_history.update_live(ctx)
        account = dict(self.account) if self._connected else {}
        return {"version": __version__, "data": self.catalog.metadata, "connection": dict(self.connection),
                "data_update": {"mode": self.data_check_mode, "last_data_check_day": self.last_data_check_day,
                                "status": self.data_check_status, "dismissed": self._data_dismissed,
                                "pending_data_update": copy.copy(self.pending_data_update),
                                "checking": "data_check" in self._pending, "applying": "data" in self._pending,
                                "held": bool(self.pending_data_update and self.catalog.store.hold())},
                "app_update": self._app_update_snapshot(ctx),
                "account": account, "opponents": self.opponent_history.rows(),
                "scan_busy": "scan" in self._pending,
                "auto_connect": self.auto_connect, "auto_opponents": self.auto_opponents,
                "hotkeys_enabled": self.hotkeys_enabled, "hotkeys_unavailable": self.hotkeys.unavailable,
                "observing": self.engine.observing,
                "history_revision": self.history_revision,
                "history_count": len(self.repo),
                "offline": self.offline, "connecting": self._connecting is not None,
                "connected": self._connected, "history_busy": "history" in self._pending,
                "busy": bool(self._pending), "context": ctx, "evaluation": copy.deepcopy(self._eval),
                "enemy_profile": copy.deepcopy(self._enemy_profile),
                "item_names": {iid: self.catalog.item_name(iid) for iid in ctx["items"][:6]},
                "equipment": copy.deepcopy(self._items), "heroes": self.catalog.heroes(ctx.get("band", "all")),
                "augment_choices": self.catalog.augment_choices(),
                "selected": [{"id": aid, "name": self.catalog.augment_name(aid)} for aid in ctx.get("confirmed_augments", [])],
                "status_text": self.status_text}

    def set_hero(self, hid):
        if not self.catalog.store.resolve_hero(hid):
            return
        comparing = self.session.snapshot()["phase"] == "champ_select"
        self.engine.set_hero(hid, source="comparison" if comparing else "manual")
        self._save_preferences()
        self.changed.emit()

    def set_band(self, band):
        self.session.set_band(band)
        self.catalog.store.set_band(band if band != "all" else None)
        self._save_preferences()
        self.changed.emit()

    def set_offer(self, ids):
        # An explicit manual clear also dismisses the previous group. OCR
        # disappearance still keeps that group available for late confirmation.
        self.session.set_offer(ids, reroll=not ids)
        self.changed.emit()

    def confirm_augment(self, aid, offer_id=None, index=None):
        if offer_id is not None:
            self.engine.sync_offer()
        self.session.confirm_augment(aid, offer_id=offer_id, index=index)
        self.status_text = "已记录选择：" + self.catalog.augment_name(aid)
        self.changed.emit()

    def add_extra_augment(self, aid, granted_by=None):
        if not self.session.confirm_augment(aid, extra=True, granted_by=granted_by):
            raise ValueError("这项强化已记录")
        self.status_text = "已记录额外强化：" + self.catalog.augment_name(aid)
        self.changed.emit()

    def remove_augment(self, aid):
        self.session.remove_augment(aid)
        self.changed.emit()

    def reset_session(self):
        self.session.reset()
        self._history_game_session = None
        self._clear_history()
        self._selection_hero = None
        self.engine.note_game(False)
        self.engine.clear_offer()
        self._live_game_id = None
        self._last_live_time = None
        self._eval_key = None
        self.status_text = "已清空本局已选强化、候选和装备"
        self.changed.emit()

    def set_items(self, ids):
        self.session.set_items(ids)
        self.changed.emit()

    def set_gold(self, gold):
        self.session.set_gold(gold)
        self.changed.emit()

    def start_observation(self):
        if self._closed:
            return
        try:
            self.engine.start()
            self._sync_hotkeys()
            self.connection["ocr"] = "等待游戏窗口"
            self.status_text = "已启动本机窗口识别；候选识别后仍需确认已选强化"
        except Exception as exc:
            self.message.emit(str(exc))
        self.changed.emit()

    def stop_observation(self):
        self.hotkeys.stop()
        self.engine.stop()
        self.connection["ocr"] = "已停止"
        self.status_text = "局内识别和浮窗已关闭"
        if self.lcu is None and not self.offline:
            self.connection["live"] = "未连接"
        self.changed.emit()

    def scan_frame(self, frame):
        if frame is None or not frame.size:
            raise ValueError("无法读取这张图片")
        if frame.shape[0] * frame.shape[1] > 24_000_000:
            raise ValueError("图片过大，请裁剪至海克斯候选区域后重试")
        from lolhex.engine import augment_matcher
        from lolhex.vision.detector import AugmentDetector
        from .crop_ocr import cropped_slots
        matcher = augment_matcher(self.catalog.store, self.engine.settings)
        offer = AugmentDetector(matcher).scan_full(frame)
        if offer and any(offer.slots[:4]):
            return offer.slots[:4]
        slots = cropped_slots(frame, matcher)
        if not slots:
            raise ValueError("没有识别到海克斯候选；可使用手动候选选择")
        return slots

    def scan_image(self, path):
        self._scan_input(path=path)

    def scan_clipboard_image(self, png_bytes):
        self._scan_input(png_bytes=png_bytes)

    def _scan_input(self, *, path=None, png_bytes=None):
        before = self.session.snapshot()

        def scan():
            import cv2
            import numpy as np
            data = (np.fromfile(path, dtype=np.uint8) if path is not None
                    else np.frombuffer(png_bytes, dtype=np.uint8))
            return self.scan_frame(cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None)

        def done(ids, error):
            if error:
                self.message.emit(error)
                return
            # Live gold and clock ticks often arrive before OCR finishes.
            # Reject changes to the pick itself, then atomically guard the
            # interval between this check and the write against an OCR reroll.
            now = self.session.snapshot()
            fields = ("session_id", "game_id", "phase", "champion_id", "offer", "last_offer", "selection_events")
            unchanged = (all(now[k] == before[k] for k in fields)
                         and now["sources"].get("offer") == before["sources"].get("offer"))
            if unchanged and (now["offer"] == ids or self.session.set_offer(
                    ids, session_id=before["session_id"], revision=now["revision"], source="image")):
                self.status_text = "图片识别完成，请核对候选名称和顺序"
            else:
                self.status_text = "识别期间本局状态已变化，保留当前候选；需要时请重新识别"
            self.message.emit(self.status_text)
        self._job("scan", scan, done)

    def set_data_check_mode(self, mode):
        if mode not in self.DATA_CHECK_MODES:
            raise ValueError("无效的启动检查频率")
        self.data_check_mode = mode
        self._save_preferences()
        self.changed.emit()

    def check_data_at_startup(self):
        if self.offline or self._closed or self.data_check_mode == "manual":
            return
        if self.data_check_mode == "daily" and self.last_data_check_day == date.today().isoformat():
            return
        self.check_data_update(manual=False)

    def check_data_update(self, manual=True):
        if self.offline or self._closed or "data_check" in self._pending or "data" in self._pending:
            return
        self.data_check_status = "正在检查数据库版本…"

        def done(probe, error):
            if error:
                self.data_check_status = "检查失败：" + error
            else:
                self.last_data_check_day = date.today().isoformat()
                if probe["has_update"]:
                    self.pending_data_update = {k: probe[k] for k in ("patch", "seq", "date", "total_bytes")}
                    self.data_check_status = "已读取版本清单，尚未下载数据。"
                else:
                    self.pending_data_update = None
                    data = self.catalog.metadata
                    title = "当前游戏统计数据已是最新" if manual else "今日已检查 · 当前数据已是最新"
                    self.data_check_status = f"{title}（{data['patch']} · 第 {data['seq']} 期）"
                try:
                    self._save_preferences()
                except OSError:
                    self.data_check_status += " 检查日期未能保存。"
            if manual:
                self.message.emit(self.data_check_status)

        self._job("data_check", self.catalog.check_update, done)

    def dismiss_data_update(self):
        if self.pending_data_update:
            self._data_dismissed = True
            self.changed.emit()

    def apply_data_update(self):
        if (self.offline or self._closed or not self.pending_data_update
                or "data_check" in self._pending or "data" in self._pending):
            return
        if self.catalog.store.hold():
            self.message.emit("选人或对局中保持当前数据库，请赛后更新。")
            return
        self.data_check_status = "正在下载并校验数据库…"

        def work():
            meta = self.catalog.refresh()
            # The verified statistics are already live. A separate static
            # metadata failure must not advertise the same update again.
            try:
                static_message = self.catalog.store.refresh_static()
            except Exception:
                static_message = "静态资料更新失败，已保留原资料"
            return f"游戏数据库已更新（{meta['patch']} · 第 {meta['seq']} 期）。{static_message}"

        def done(value, error):
            if not error:
                self.pending_data_update = None
                self._eval_key = None
            self.data_check_status = error or value
            self.message.emit(self.data_check_status)

        self._job("data", work, done)

    def _restart_block(self, ctx):
        if not getattr(sys, "frozen", False):
            return "源码运行模式仅支持下载，不能替换 Python 解释器。"
        if ctx["phase"] in ("champ_select", "ingame") or self.engine.observing:
            return "请在选人和对局结束后停止观察，再重启更新。"
        if "data" in self._pending:
            return "请等待数据库更新完成后再重启。"
        return ""

    def _app_update_snapshot(self, ctx):
        return {"frozen": bool(getattr(sys, "frozen", False)), "status": self._app_status,
                "checking": "app_check" in self._pending, "downloading": "app_download" in self._pending,
                "cancelling": "app_download" in self._pending and self._download_cancel.is_set(),
                "downloaded": self._downloaded,
                "release": copy.copy(self._app_release), "ready": self._app_staged is not None,
                "restart_block": self._restart_block(ctx)}

    def check_app_update(self):
        if self.offline or self._closed or "app_check" in self._pending or "app_download" in self._pending:
            return
        self._app_status = "正在检查 GitHub 最新发布版本…"

        def work():
            try:
                return app_updater.check_release()
            except app_updater.MissingDigest as exc:
                return exc.release

        def done(release, error):
            if error:
                self._app_status = "软件更新检查失败：" + error
                return
            if release != self._app_release:
                self._app_staged = None
                self._downloaded = 0
            self._app_release = release
            if not release:
                self._app_status = "当前软件已是最新版本。"
            elif not release.get("sha256"):
                self._app_status = "发布页缺少有效的 SHA-256，已禁止下载更新。"
            elif self._app_staged:
                self._app_status = "下载完成，SHA-256 校验通过。"
            else:
                self._app_status = "已获取发布方的 SHA-256，下载完成后将校验文件。"

        self._job("app_check", work, done)

    def _on_download_progress(self, update):
        cancel, done = update
        if not self._closed and cancel is self._download_cancel and "app_download" in self._pending:
            self._downloaded = done
            # Avoid rebuilding rankings, recommendations and overlays on every tick.
            self.app_progress_changed.emit(done, self._app_release["size"])

    def download_app_update(self):
        release = self._app_release
        if (self.offline or self._closed or not release or not release.get("sha256") or self._app_staged
                or "app_check" in self._pending or "app_download" in self._pending):
            return
        frozen = getattr(sys, "frozen", False)
        if frozen:
            target = Path(sys.executable).resolve()
            staged = target.with_name(target.name + ".new")
        else:
            downloads = QStandardPaths.writableLocation(QStandardPaths.DownloadLocation)
            staged = Path(downloads) / "HaidouAssistant" / release["name"]
        cancel = self._download_cancel = Event()
        self._app_status = "正在下载更新…"
        self._downloaded = 0
        last = None

        def progress(done, total):
            nonlocal last
            now = time.monotonic()
            if last is None or now - last >= 0.1 or done == total:
                last = now
                self._download_progress.emit((cancel, done))

        def work():
            if not frozen:
                staged.parent.mkdir(parents=True, exist_ok=True)
                if staged.exists():
                    raise FileExistsError("下载目录已有同名文件，请先移走后重试。")
            app_updater.check_writable(staged.parent)
            return app_updater.download_update(release, staged, progress, cancel)

        def done(verified, error):
            if error:
                self._app_status = "下载失败：" + error
            elif verified:
                self._app_staged = staged
                self._downloaded = release["size"]
                self._app_status = "下载完成，SHA-256 校验通过。"
                if not frozen:
                    self._app_status += f"文件已保存至下载目录的 HaidouAssistant 文件夹（{staged.name}）。"
            else:
                self._app_status = "已取消下载，再次点击下载可续传。"

        self._job("app_download", work, done)

    def cancel_app_download(self):
        if "app_download" in self._pending:
            self._download_cancel.set()
            self._app_status = "正在取消下载…"
            self.changed.emit()

    def restart_to_update(self):
        if self._closed or not self._app_staged or "app_check" in self._pending:
            return
        reason = self._restart_block(self.session.snapshot())
        if reason:
            self.message.emit(reason)
            return
        try:
            app_updater.apply_and_restart(self._app_staged, self.release_mutex, self._app_release["sha256"])
        except app_updater.RestartError as exc:
            try:
                acquired = self.reacquire_mutex and self.reacquire_mutex()
            except OSError:
                acquired = False
            if not acquired:
                QCoreApplication.quit()
                return
            if not self._app_staged.is_file() or not Path(sys.executable).is_file():
                self._app_staged = None
            self._app_status = str(exc)
        except (OSError, ValueError, RuntimeError) as exc:
            self._app_status = f"应用更新失败：{exc}"
            self._app_staged = None
        else:
            QCoreApplication.quit()
            return
        self.message.emit(self._app_status)
        self.changed.emit()

    def _announce_lcu(self, message):
        self.connection["lcu"] = self.status_text = message
        self.message.emit(message)

    def _clear_history(self):
        self._pending.pop("history", None)
        self._pending.pop("opponent", None)
        if self.lcu is not None and hasattr(self.lcu, "cancel_history_queries"):
            self.lcu.cancel_history_queries()
        self.repo.clear()
        self.opponent_history.clear()
        self.history_revision += 1
        self.history_cleared.emit()

    def _sync_history_game(self, ctx, *, reset=False):
        # OCR can also start/end a game before the next client poll.
        current = ctx["session_id"] if ctx["phase"] == "ingame" else None
        if reset or current != self._history_game_session:
            self._history_game_session = current
            self._clear_history()

    def _disconnect_lcu(self):
        # A reconnect can yield exactly the same account and lobby strings.
        # Its first successful poll must still replace the connection banner.
        self._last_poll_key = None
        old, self.lcu = self.lcu, None
        self.account = {}
        self._connected = False
        self._clear_history()
        self._poll_failures = 0
        if old is not None:
            if hasattr(old, "close"):
                old.close()
            clear = {"participants": [], "player_identity": None, "source": "lcu"}
            ctx = self.session.snapshot()
            if ctx["phase"] == "champ_select":
                clear["phase"] = "client"
            if ctx["sources"].get("champion_id", {}).get("source") == "comparison":
                self.session.set_hero(None, source="pending", preserve_session=True)
                self.engine.sync_hero(None, None)
            self.session.update_live(clear)
            self._selection_hero = None
        if not self.engine.observing:
            self.connection["live"] = "未连接"

    def connect_client(self, lockfile_path=""):
        if self._closed or self._connecting is not None:
            return
        if self.offline:
            self.message.emit("离线模式不连接客户端；正常启动后可使用此功能")
            return
        # Invalidate the old provider before any pending poll or history reply
        # can update the UI with the previous client's data.
        self._disconnect_lcu()
        self._connecting = provider = LcuProvider(lockfile_path)
        self._announce_lcu("正在连接本机客户端…")
        def done(value, error):
            if provider is not self._connecting:
                return
            self._connecting = None
            if error or not isinstance(value, dict) or value.get("status") != "connected":
                provider.close()
                message = value.get("message") if isinstance(value, dict) else None
                self._announce_lcu(message or "客户端连接失败，请重试")
                return
            self.lcu, self._connected = provider, True
            self.account = {**(value.get("identity") or {}), "region": value.get("region") or "local"}
            self._announce_lcu(value.get("message") or "已连接本机客户端")
            self._last_poll = time.monotonic()
            self._poll_clients()
        self._job("connect", provider.connect, done)

    def _update_lcu_status(self, state, reason):
        if state:
            self._connected = True
            if state.get("identity"):
                account = {**state["identity"], "region": state.get("region") or self.account.get("region", "local")}
                if self.account.get("id") and any(account.get(k) != self.account.get(k) for k in ("id", "region")):
                    self._clear_history()
                self.account = account
            if self._poll_failures:
                self._announce_lcu("已恢复客户端连接")
            self._poll_failures = 0
            phase = state.get("client_phase")
            self.connection["lcu"] = "已连接" + (f" · {phase}" if phase else "")
            return
        # Suspend history queries immediately. Reuse the current connection
        # for a limited number of polls in case the failure was transient.
        if self._connected:
            self._connected = False
            self._clear_history()
        self._poll_failures += 1
        reason = reason or "未收到客户端数据"
        if self._poll_failures >= self.MAX_POLL_FAILURES:
            self._disconnect_lcu()
            self._announce_lcu(f"客户端连接已断开。{reason}。请重新连接")
        else:
            self._announce_lcu(f"客户端暂时不可用（{self._poll_failures}/{self.MAX_POLL_FAILURES}），正在重试。{reason}")

    def _poll_clients(self):
        session_id = self.session.snapshot()["session_id"]
        provider = self.lcu
        def work():
            result = {}
            readers = [("live", self.live.read)]
            if provider is not None:
                readers.insert(0, ("lcu", provider.current_state))
            for key, read in readers:
                try:
                    result[key] = read()
                except LoginChanged:
                    return {"login_changed": True}
                except ProviderError as exc:
                    result[key + "_error"] = str(exc)
                except Exception:
                    result[key + "_error"] = "本机接口读取失败，请重试"
            return result
        def done(result, error):
            if error or provider is not self.lcu or session_id != self.session.snapshot()["session_id"]:
                return
            if result.get("login_changed"):
                path = provider.lockfile_path
                self._disconnect_lcu()
                self.reset_session()
                self.connect_client(path)
                return
            lcu, live = result.get("lcu") or {}, result.get("live") or {}
            if provider is not None:
                self._update_lcu_status(lcu, result.get("lcu_error"))
            if self.lcu is None and not self.engine.observing:
                return
            live_status = "已连接本局实时数据" if live else result.get("live_error", "等待进入对局")
            if live_status == "等待进入对局" and lcu.get("phase") == "ingame":
                live_status = "局内实时接口未就绪，正在重试"
            self.connection["live"] = live_status
            self._apply_live_state(lcu, live)
        self._job("poll", work, done)

    def _apply_live_state(self, lcu, live):
        ctx = self.session.snapshot()
        game_id = lcu.get("game_id")
        finished = lcu.get("client_phase") in ("EndOfGame", "PreEndOfGame", "WaitingForStats")
        if finished:
            # The Live endpoint can briefly return the previous game after
            # gameflow has finished. Do not recreate its opponents.
            live = {}
            lcu = {**lcu, "phase": "client", "participants": []}
        game_time = live.get("game_time")
        new_game = bool(game_id and self._live_game_id and game_id != self._live_game_id)
        restarted = game_time is not None and self._last_live_time is not None and game_time + 20 < self._last_live_time
        ended = ctx.get("phase") == "ingame" and (finished or (
            lcu.get("client_phase") in ("Lobby", "None", "Matchmaking", "ChampSelect") and not live))
        reset = new_game or restarted or ended
        if reset:
            self.session.reset(keep_hero=False)
            self._selection_hero = None
            self._last_live_time = None
            self.engine.clear_offer()
            self.engine.sync_hero(None, None)
            ctx = self.session.snapshot()
            self.status_text = "检测到对局切换，已清空上一局强化与装备"
        if game_id:
            self._live_game_id = game_id
        if game_time is not None:
            self._last_live_time = game_time
        merged = {**lcu, **live}
        if merged.get("phase") == "ingame" or ended:
            self.engine.note_game(not ended)
        if "participants" in lcu or "participants" in live:
            merged["participants"] = merge_roster(lcu, live)
        if lcu.get("identity"):
            merged["player_identity"] = lcu["identity"]
        # LCU reports the selected champion. Live may temporarily expose a
        # transformation or possession. Use it only to fill an unknown pick.
        merged.pop("champion_id", None)
        previous = ctx["sources"].get("champion_id", {}).get("source")
        manual = previous == "manual" and ctx["phase"] == "ingame"
        hero = self.catalog.store.resolve_hero(lcu.get("champion_id"))
        hero_source = "lcu"
        # Keep an explicit local comparison while the client repeats the same
        # assignment. A real swap or entering the game restores the actual pick.
        if merged.get("phase") == "champ_select":
            manual = (ctx["phase"] == "champ_select" and previous == "comparison"
                      and hero == self._selection_hero)
            if hero:
                self._selection_hero = hero
        elif merged.get("phase"):
            if merged["phase"] == "ingame" and previous == "comparison":
                hero = hero or self._selection_hero
            self._selection_hero = None
        if not hero and previous not in ("lcu", "live"):
            hero = self.catalog.store.resolve_hero(live.get("champion_id") or live.get("champion_name"))
            hero_source = "live"
        if hero and not manual and not ended and merged.get("phase") != "client":
            merged["champion_id"] = hero
        elif ((previous == "preference" and merged.get("phase") in ("champ_select", "ingame"))
              or (previous == "comparison" and merged.get("phase") in ("ingame", "client"))):
            self.session.set_hero(None, source="pending", preserve_session=True)
            self.engine.sync_hero(None, None)
        if merged:
            self.session.update_live(merged, session_id=ctx["session_id"], hero_source=hero_source)
            current = self.session.snapshot()
            self._sync_history_game(current, reset=reset)
            if current["champion_id"]:
                source = current["sources"].get("champion_id", {}).get("source")
                self.engine.sync_hero(current["champion_id"], source)
            if self._connected and self.auto_opponents and self.engine.observing and merged.get("phase") == "ingame":
                self.opponent_history.update_live(current)
                self.opponent_history.request_all("live", automatic=True)

    def query_opponent(self, key):
        self.opponent_history.request(key)

    def query_all_opponents(self, kind):
        self.opponent_history.request_all(kind)
        self.changed.emit()

    def saved_opponents(self, match_key):
        self.opponent_history.select_match(match_key)
        return self.opponent_history.rows("saved")

    def clear_saved_opponents(self):
        self.opponent_history.clear_saved()

    def opponent_matches(self, key):
        return self.opponent_history.matches(key)

    def dismiss_history(self):
        """Leaving the history page ends the query but keeps the live HUD intact."""
        self._pending.pop("history", None)
        self.repo.clear()
        self.clear_saved_opponents()
        self.history_revision += 1
        self.changed.emit()

    def refresh_history(self, query=""):
        if self._closed or self.offline or not self._connected or self.lcu is None:
            self.message.emit("历史战绩仅通过已连接的本机英雄联盟客户端官方接口实时获取（不保存本地缓存）")
            return
        if "history" in self._pending:
            return
        self._sync_history_game(self.session.snapshot())
        provider = self.lcu
        revision = self.history_revision
        # Drop the previous query even if this lookup fails or returns no rows.
        self.repo.clear()
        self.clear_saved_opponents()

        def work():
            try:
                return provider.recent_matches(query, limit=20)
            except ProviderError:
                raise
            except Exception:
                raise ProviderError("战绩查询失败，请稍后重试") from None

        def done(rows, error):
            if (self._closed or provider is not self.lcu or not self._connected
                    or self.history_revision != revision):
                return
            self.history_revision += 1
            if not error:
                self.repo.set_matches(rows)
            self.status_text = error or f"实时获取完成：客户端接口返回 {len(rows)} 场战绩（仅当前会话展示，不落盘缓存）"
            self.message.emit(self.status_text)
        self._job("history", work, done)

    def history_rows(self, query=""):
        if isinstance(query, dict):
            # Clicks on a roster carry a verified identity and region. Keep
            # them out of the free-text name / partial match ID search.
            rows = self.repo.player_summary(query, limit=20)["matches"]
        else:
            rows = self.repo.list_matches(query)
        for row in rows:
            row.pop("participants", None)  # Detail is looked up by key on selection.
            row["champion"] = self.catalog.hero_name(row.get("champion_id"))
        return rows

    def personal_archive(self, all_queues=False):
        return self.repo.personal_archive(all_queues=all_queues)

    def account_match(self, key):
        match = self.repo.get_match(key)
        if self._connected and self.account.get("id") and match:
            # Label "本人" and the opposing team only from the current login.
            match.pop("self_player_id", None)
            if (match["region"].casefold() == self.account.get("region", "").casefold()
                    and any(p["id"] == self.account["id"] for p in match["participants"])):
                match["self_player_id"] = self.account["id"]
        return match

    def history_detail(self, key):
        match = self.account_match(key)
        for p in match.get("participants", []):
            p["champion"] = self.catalog.hero_name(p.get("champion_id"))
            p["item_ids"] = p.get("items", [])
            p["augment_ids"] = p.get("augments", [])
            p["items"] = [self.catalog.item_name(i) for i in p["item_ids"]]
            p["augments"] = [self.catalog.augment_name(i) for i in p["augment_ids"]]
        return match

    def premade_rows(self):
        ctx = self.session.snapshot()
        players = ctx.get("participants") or None
        if ctx.get("phase") == "ingame" and not players:
            return []
        return self.repo.premade_pairs(players, min_games=3, days=30)

    def stats_rows(self, kind, query="", band=None, hero_id=None):
        """Omitted filters use the session. An empty hero ID selects all heroes."""
        if band is None or hero_id is None:
            ctx = self.session.snapshot()
            if band is None:
                band = ctx.get("band", "all")
            if hero_id is None:
                hero_id = ctx.get("champion_id")
        if kind == "heroes":
            rows = self.catalog.heroes(band)
        elif kind == "augments":
            rows = self.catalog.augments(hero_id or None, band)
        elif kind == "items":
            rows = self.catalog.equipment(hero_id)
        else:
            return []
        query = query.strip().casefold()
        out = []
        for row in rows:
            if query and query not in str(row.get("name", "")).casefold() and query != str(row.get("id")):
                continue
            row = dict(row)
            row.setdefault("note", "小样本，谨慎参考" if row.get("low_sample") else "观察统计")
            out.append(row)
        return out

    def close(self):
        if self._closed:
            return
        self._closed = True
        self._download_cancel.set()
        self._pending.clear()
        self._disconnect_lcu()
        self.hotkeys.stop()
        self.timer.stop()
        self.engine.stop()
        self._save_preferences()
        self.live.close()
        if self._connecting is not None:
            self._connecting.close()
            self._connecting = None
        self.executor.shutdown(wait=False, cancel_futures=True)
