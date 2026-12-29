"""Thread-safe, local match state; visual offers never imply a chosen augment."""
from __future__ import annotations

from copy import deepcopy
import math
import threading
import time
import uuid


# ID -> (reward rarity, count) from the bundled KIWI descriptions.
TRANSMUTES = {"1237": ("gold", 1), "1238": ("prismatic", 1), "1243": ("", 2)}


def pending_transmute(state):
    """Return the next confirmed transmute with an unrecorded outcome."""
    parents = list(state.get("extra_augments", {}).values())
    for aid in state.get("confirmed_augments", []):
        if aid in TRANSMUTES and parents.count(aid) < TRANSMUTES[aid][1]:
            return aid
    return None


def _identifier(value):
    if value is None or value == "":
        return None
    value = str(value).strip()
    if not value or len(value) > 128:
        raise ValueError("标识为空或过长")
    return value


def _number(value, *, minimum=0, maximum=10_000_000):
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("数值格式无效")
    value = float(value)
    if not math.isfinite(value) or not minimum <= value <= maximum:
        raise ValueError("数值超出可用范围")
    return value


def _item_ids(values):
    if not isinstance(values, (list, tuple)):
        raise ValueError("装备应是列表")
    result = []
    for value in values:
        if isinstance(value, dict):
            value = value.get("id", value.get("itemID", value.get("item_id")))
        item_id = _identifier(value)
        if item_id and item_id != "0":
            result.append(item_id)
            if len(result) == 16:
                break
    return result


def normalize_champion_id(value):
    """LCU uses positive numeric IDs for assignments and 0/-1 for empty slots."""
    value = str(value).strip()
    return value.lstrip("0") if value.isascii() and value.isdigit() and len(value) <= 10 else ""


def bench_champion_ids(*groups):
    """Keep first occurrences, with actual bench slots ahead of team assignments."""
    result = []
    for group in groups:
        if not isinstance(group, (list, tuple)):
            continue
        for value in group:
            hid = normalize_champion_id(value.get("championId") if isinstance(value, dict) else value)
            if hid and hid not in result:
                result.append(hid)
                if len(result) == 16:
                    return result
    return result


class SessionStore:
    """Mutations are atomic; expected session/revision guards discard late work.

    ``session_id`` passed to update_live is the local session at request start.
    ``game_id`` inside its payload is the actual game identifier, if available.
    """

    def __init__(self):
        self._lock = threading.RLock()
        self._state = self._empty()

    @staticmethod
    def _empty(champion_id=None, band="all", revision=0):
        return {
            "session_id": uuid.uuid4().hex,
            "revision": revision,
            "game_id": None,
            "champion_id": champion_id,
            "bench_champion_ids": [],
            "band": band,
            "phase": "idle",
            "queue_id": None,
            "patch": None,
            "offer": [],
            "offer_id": None,
            "last_offer": None,
            "confirmed_augments": [],
            "extra_augments": {},  # reward ID -> transmute ID or None for e.g. K/DA
            "selection_events": [],
            "items": [],
            "gold": None,
            "level": None,
            "game_time": None,
            "round": None,
            "participants": [],
            "player_identity": None,
            "sources": {},
            "updated_at": time.time(),
        }

    def snapshot(self):
        with self._lock:
            return deepcopy(self._state)

    def _changed(self):
        self._state["revision"] += 1
        self._state["updated_at"] = time.time()

    def _source(self, field, source="manual", confidence=1.0, observed_at=None):
        self._state["sources"][field] = {
            "source": source,
            "confidence": confidence,
            "observed_at": time.time() if observed_at is None else observed_at,
        }

    def reset(self, *, keep_hero=True):
        with self._lock:
            self._state = self._empty(
                self._state["champion_id"] if keep_hero else None,
                self._state["band"], self._state["revision"] + 1
            )
            return self._state["session_id"]

    def set_hero(self, hero_id, *, source="manual", preserve_session=False):
        hero_id = _identifier(hero_id)
        with self._lock:
            same = hero_id == self._state["champion_id"]
            if same and self._state["sources"].get("champion_id", {}).get("source") == source:
                return False
            if same or preserve_session or (not self._state["champion_id"] and hero_id):
                # A correction during a game must keep picks and inventory.
                self._state["champion_id"] = hero_id
                self._source("champion_id", source)
                self._changed()
                return True
            # Selecting a different champion starts a fresh local context.
            self._state = self._empty(hero_id, self._state["band"], self._state["revision"] + 1)
            self._source("champion_id", source)
            return True

    def set_band(self, band):
        band = "high" if band == "top" else band
        if band not in ("all", "casual", "mid", "high"):
            raise ValueError("未知数据分段")
        with self._lock:
            if self._state["band"] == band:
                return False
            self._state["band"] = band
            self._changed()
            return True

    def set_offer(self, ids, *, session_id=None, revision=None, source="manual", reroll=False):
        if not isinstance(ids, (list, tuple)) or len(ids) > 4:
            raise ValueError("候选海克斯最多四张")
        values = [_identifier(value) for value in ids]
        with self._lock:
            if session_id is not None and session_id != self._state["session_id"]:
                return False
            if revision is not None and revision != self._state["revision"]:
                return False
            last = self._state["last_offer"]
            if values == self._state["offer"] and not (reroll and last):
                return False
            # A normal disappearance ends scoring, not the user's chance to
            # record a pick. A detected full reroll invalidates the old group.
            if reroll:
                last = None
            if values and (not last or last["slots"] != values):
                # A final OCR correction in another column must not reopen an
                # already chosen set while the selection screen fades out.
                choice = None
                if (source == "ocr" and last and last["choice"] and self._state["offer"]
                        and len(values) == len(last["slots"])
                        and any(a and a == b for a, b in zip(values, last["slots"]))):
                    choice = last["choice"]
                last = {"id": uuid.uuid4().hex, "slots": list(values), "choice": choice}
            self._state["last_offer"] = last
            self._state["offer"] = values
            self._state["offer_id"] = last["id"] if any(values) else None
            self._source("offer", source, 1.0 if source == "manual" else None)
            self._changed()
            return True

    def confirm_augment(self, augment_id, *, offer_id=None, index=None, extra=False, granted_by=None):
        augment_id = _identifier(augment_id)
        if augment_id is None:
            raise ValueError("请选择要确认的海克斯")
        with self._lock:
            last = self._state["last_offer"]
            if extra and (offer_id is not None or index is not None):
                raise ValueError("额外强化不能绑定选牌轮次")
            if granted_by is not None and (not extra or granted_by != pending_transmute(self._state)):
                raise ValueError("待记录的质变已变化，请重新选择")
            if offer_id is not None:
                if not last or last["id"] != offer_id:
                    raise ValueError("候选已刷新，请按最新卡位选择")
                if index is not None and (not 0 <= index < len(last["slots"])
                                          or last["slots"][index] != augment_id):
                    raise ValueError("这张牌正在刷新，请重新确认")
            if augment_id in self._state["confirmed_augments"]:
                return False
            if len(self._state["confirmed_augments"]) >= 16:
                raise ValueError("已确认海克斯数量异常，请检查或重置本局")
            # A bonus can coincide with a card on the previous or current screen.
            from_offer = not extra and last and (offer_id is not None or augment_id in last["slots"])
            if from_offer:
                if last["choice"]:
                    raise ValueError("本轮已记录一张，点已选名称撤回后可重选")
                last["choice"] = augment_id
            self._state["confirmed_augments"].append(augment_id)
            if extra:
                self._state["extra_augments"][augment_id] = granted_by
            self._state["selection_events"].append({
                "action": "confirm", "augment_id": augment_id,
                "offer_id": last["id"] if from_offer else None,
                "source": "extra" if extra else "manual", "at": time.time(),
            })
            self._source("confirmed_augments")
            self._changed()
            return True

    def remove_augment(self, augment_id):
        augment_id = _identifier(augment_id)
        with self._lock:
            if augment_id not in self._state["confirmed_augments"]:
                return False
            # Undo only outcomes explicitly linked to this transmute.
            rewards = self._state["extra_augments"]
            for aid, parent in list(rewards.items()):
                if parent == augment_id:
                    self.remove_augment(aid)
            extra = augment_id in rewards
            rewards.pop(augment_id, None)
            self._state["confirmed_augments"].remove(augment_id)
            last = self._state["last_offer"]
            if last and last["choice"] == augment_id:
                last["choice"] = None
            self._state["selection_events"].append({
                "action": "remove", "augment_id": augment_id,
                "offer_id": None, "source": "extra" if extra else "manual", "at": time.time(),
            })
            self._source("confirmed_augments")
            self._changed()
            return True

    def set_items(self, ids):
        ids = _item_ids(ids)
        with self._lock:
            if ids == self._state["items"]:
                return False
            self._state["items"] = ids
            self._source("items")
            self._changed()
            return True

    def set_gold(self, gold):
        gold = _number(gold)
        with self._lock:
            if gold == self._state["gold"]:
                return False
            self._state["gold"] = gold
            self._source("gold")
            self._changed()
            return True

    def update_live(self, data, session_id=None, *, revision=None, hero_source=None):
        if not isinstance(data, dict):
            raise ValueError("对局状态应是对象")
        # Validate all fields before touching the current state.
        clean = {}
        for key in ("champion_id", "game_id", "queue_id", "patch"):
            if key in data:
                value = _identifier(data[key])
                # Missing observations are not evidence that identity changed;
                # retain the last known game ID to detect the next real game.
                if value is not None:
                    clean[key] = value
        for key in ("gold", "level", "game_time", "round"):
            if key in data:
                clean[key] = _number(data[key])
        if "items" in data:
            clean["items"] = _item_ids(data["items"])
        if "participants" in data:
            if not isinstance(data["participants"], list) or len(data["participants"]) > 32:
                raise ValueError("参与者列表格式无效")
            clean["participants"] = deepcopy(data["participants"])
        if "player_identity" in data:
            clean["player_identity"] = deepcopy(data["player_identity"])
        if "phase" in data:
            clean["phase"] = str(data["phase"])[:40]
        if "bench_champion_ids" in data:
            clean["bench_champion_ids"] = bench_champion_ids(data["bench_champion_ids"])
        observed_at = _number(data.get("observed_at"), maximum=1e13)
        if observed_at is None:
            observed_at = time.time()
        source = str(data.get("source") or "live")[:40]
        with self._lock:
            if session_id is not None and session_id != self._state["session_id"]:
                return False
            if revision is not None and revision != self._state["revision"]:
                return False
            previous_time = self._state.get("_live_observed_at", 0)
            if observed_at < previous_time:
                return False
            game_id = clean.get("game_id")
            hero_id = clean.get("champion_id")
            changed_game = bool(game_id and self._state["game_id"] and game_id != self._state["game_id"])
            changed_hero = bool(hero_id and self._state["champion_id"] and hero_id != self._state["champion_id"])
            # Only trusted in-game observations correct a provisional identity.
            # A new game or a real champion swap during selection still resets.
            correcting = hero_source in ("lcu", "live") and clean.get("phase") == "ingame"
            if changed_game or (changed_hero and not correcting):
                next_hero = hero_id if changed_game else hero_id or self._state["champion_id"]
                self._state = self._empty(
                    next_hero, self._state["band"], self._state["revision"]
                )
            if clean.get("phase", self._state["phase"]) != "champ_select":
                # A mixed LCU + Live response can carry an old bench into the game.
                clean.pop("bench_champion_ids", None)
                if self._state["bench_champion_ids"]:
                    clean["bench_champion_ids"] = []
            changed = changed_game or changed_hero
            for key, value in clean.items():
                if self._state.get(key) != value:
                    self._state[key] = value
                    changed = True
                self._source(key, hero_source if key == "champion_id" and hero_source else source,
                             None, observed_at)
            self._state["_live_observed_at"] = observed_at
            if changed:
                self._changed()
            return changed
