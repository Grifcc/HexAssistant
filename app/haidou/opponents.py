"""Live, per-slot queries for the current game or selected history entry."""
from __future__ import annotations

from .history import opponent_summary
from .match_data import full_riot_id, match_roster, public_name, public_puuid, queryable
from .providers import ProviderError


class OpponentHistory:
    def __init__(self, controller):
        self.c = controller
        self.live = {}
        self.saved = {}
        self._signatures = {}
        self._queue = []
        self._serial = 0

    def clear(self):
        self._queue.clear()
        self.live.clear()
        self.saved.clear()
        self._signatures.clear()

    def clear_saved(self):
        self.saved.clear()
        self._signatures.pop("saved", None)
        self._queue = [job for job in self._queue if job[0] in self.live]

    def _group(self, kind, match, members):
        enemies = [p for p in members if p.get("side") == "enemy"]
        signature = (match, tuple((public_puuid(p), public_name(p), p.get("region"),
                                  p.get("champion_id"), p.get("champion_name"), queryable(p)) for p in enemies))
        previous = self._signatures.get(kind)
        if previous == signature:
            return
        self._signatures[kind] = signature
        # Live and LCU can report the same team in different orders or fill
        # in champion metadata later. Retain in-flight jobs for known players.
        reusable = {}
        if previous and previous[0] == match:
            for row in getattr(self, kind).values():
                if row["identity"]:
                    reusable[row["identity"]] = row
        group = {}
        self._serial += 1
        for i, p in enumerate(enemies):
            champion = self.c.catalog.hero_name(p["champion_id"]) if p.get("champion_id") else p.get("champion_name")
            sid = public_puuid(p)
            tag = full_riot_id(public_name(p)).casefold()
            identity = (p.get("region"), sid, "" if sid else tag) if queryable(p) else None
            row = reusable.pop(identity, None)
            if row is None:
                # Keep only the public query target, never a second copy of a participant's stats.
                player = {"id": sid, "name": public_name(p), "region": p.get("region"), "queryable": bool(identity)}
                row = {"key": f"{kind}-{self._serial}-{i}", "identity": identity, "player": player,
                       "status": "", "details": "", "loaded": False, "summary": {}}
            row.update(name=public_name(p), champion=champion or "待确认")
            group[row["key"]] = row
        setattr(self, kind, group)
        self._queue = [job for job in self._queue if self._find(job[0])]

    def update_live(self, ctx):
        # Gameflow can still publish the previous roster on post-game screens.
        members = ctx.get("participants") if ctx.get("phase") not in ("client", "champ_select") else []
        self._group("live", (ctx.get("session_id"), ctx.get("game_id")), members or [])

    def select_match(self, key):
        match = self.c.account_match(key)
        self._group("saved", key, match_roster(match))
        return len(self.saved)

    def rows(self, kind="live"):
        result = []
        for row in (self.live if kind == "live" else self.saved).values():
            player, summary = row["player"], row["summary"]
            allowed = queryable(player)
            connected = self.c._connected and not self.c.offline and self.c.lcu is not None
            status = row["status"]
            if not status:
                if not allowed:
                    status = "身份未公开"
                elif not connected:
                    status = "需连接客户端"
                else:
                    status = "点击查询"
            result.append({"id": row["key"], "key": row["key"], "name": row["name"],
                           "champion": row["champion"], "status": status, "details": row["details"],
                           "queryable": allowed and connected and row["status"] not in ("查询中", "排队中"),
                           **{k: summary.get(k) for k in ("games", "wins", "losses", "win_rate", "kda")}})
        return result

    def _find(self, key):
        return self.live.get(key) or self.saved.get(key)

    def matches(self, key):
        row = self._find(key)
        if not row:
            return []
        return [{"id": m["key"], "match_id": m["match_id"], "champion": self.c.catalog.hero_name(m["champion_id"]),
                 "win": m["win"], "kda": m["kda"], "started_at": m["started_at"], "queue": m["queue"]}
                for m in row["summary"].get("matches", [])]

    def request(self, key, *, automatic=False):
        if self.c.offline or not self.c._connected or self.c.lcu is None or self.c._closed:
            return
        row = self._find(key)
        if not row or not queryable(row["player"]) or row["status"] in ("查询中", "排队中"):
            return
        if automatic and row["loaded"]:
            return
        row.update(status="排队中", details="", summary={})
        self._queue.append((key, automatic))
        self._next()

    def request_all(self, kind, *, automatic=False):
        for key in list(self.live if kind == "live" else self.saved):
            self.request(key, automatic=automatic)

    def _next(self):
        c = self.c
        if c._closed or "opponent" in c._pending:
            return
        while self._queue:
            key, auto = self._queue.pop(0)
            row = self._find(key)
            if not row:
                continue
            if c.offline or not c._connected or c.lcu is None or (auto and not (c.auto_opponents and c.engine.observing)):
                row["status"] = ""
                continue
            break
        else:
            return
        row["status"] = "查询中"
        provider = c.lcu

        # Keys are never reused across matches. Resolve the current slot again
        # on completion so a late reply cannot revive a cleared row.
        def active_slot():
            if not c._closed and c._connected and not c.offline and provider is c.lcu:
                return self._find(key)

        def work():
            slot = active_slot()
            if not slot:
                return None
            player = dict(slot["player"])
            try:
                matches = provider.recent_matches(player, limit=10)
                return opponent_summary(matches, player) if active_slot() else None
            except ProviderError:
                raise
            except Exception:
                raise ProviderError("读取对手战绩失败，请稍后重试") from None

        def done(summary, error):
            slot = active_slot()
            if slot:
                slot.update(loaded=True, details=error or "", summary=summary or {})
                if error:
                    slot["status"] = "查询受限" if "403" in error else "查询失败"
                else:
                    slot["status"] = "已同步" if slot["summary"].get("games") else "未返回战绩"
            self._next()

        c._job("opponent", work, done)
