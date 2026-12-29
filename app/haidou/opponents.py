"""One query at a time for the visible participants of a live or saved match."""
from __future__ import annotations

from .match_data import full_riot_id, match_roster, stable_id, public_name, queryable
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

    def _group(self, kind, match, members):
        enemies = [p for p in members if p.get("side") == "enemy"]
        signature = (match, tuple((stable_id(p), public_name(p), p.get("region"),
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
            sid = stable_id(p)
            tag = full_riot_id(public_name(p)).casefold()
            identity = (p.get("region"), sid, "" if sid else tag) if queryable(p) else None
            row = reusable.pop(identity, None)
            if row is None:
                row = {"key": f"{kind}-{self._serial}-{i}", "identity": identity, "player": dict(p),
                       "status": "", "details": "", "loaded": False, "summary": {}}
            row.update(name=public_name(p), champion=champion or "待确认")
            group[row["key"]] = row
        setattr(self, kind, group)
        self.refresh_cache(group)

    def update_live(self, ctx):
        self._group("live", (ctx.get("session_id"), ctx.get("game_id")), ctx.get("participants") or [])

    def select_match(self, key):
        match = self.c.account_match(key)
        self._group("saved", key, match_roster(match))
        return len(self.saved)

    def refresh_cache(self, group=None):
        rows = list(group.values()) if group is not None else [*self.live.values(), *self.saved.values()]
        if not rows:
            return
        summaries = self.c.repo.roster_summaries([r["player"] for r in rows])
        for row, summary in zip(rows, summaries):
            row["summary"] = summary

    def rows(self, kind="live"):
        result = []
        for row in (self.live if kind == "live" else self.saved).values():
            player, summary = row["player"], row["summary"]
            allowed = queryable(player)
            connected = self.c._connected and not self.c.offline
            status = row["status"]
            if not status:
                if not allowed:
                    status = "身份未公开"
                elif not connected:
                    status = "需连接客户端"
                elif summary.get("games"):
                    status = "本地记录"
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
        row.update(status="排队中", details="")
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
            if not c._connected or c.lcu is None or (auto and not (c.auto_opponents and c.engine.observing)):
                row["status"] = ""
                continue
            break
        else:
            return
        row["status"] = "查询中"
        provider = c.lcu
        player = dict(row["player"])

        def work():
            try:
                matches = provider.recent_matches(player, limit=10)
                for m in matches:
                    if c._closed or provider is not c.lcu or self._find(key) is not row:
                        return None
                    c.repo.upsert_match(m)
                if not matches:
                    return {}
                first = matches[0]
                return {"id": first.get("queried_player_id"), "region": first["region"]}
            except ProviderError:
                raise
            except Exception:
                raise ProviderError("读取对手战绩失败，请稍后重试") from None

        def done(value, error):
            if provider is c.lcu and self._find(key) is row:
                row["loaded"] = True
                row["details"] = error or ""
                if error:
                    row["status"] = "查询受限" if "403" in error else "查询失败"
                elif value and value.get("id"):
                    row["player"].update(value, identity_stable=True)
                    row["status"] = "已同步"
                else:
                    row["status"] = "未返回战绩"
                c.history_revision += 1
                self.refresh_cache()
            self._next()

        c._job("opponent", work, done)
