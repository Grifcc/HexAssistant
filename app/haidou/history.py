"""Normalize official client replies and present one volatile query at a time."""
from __future__ import annotations

import itertools
import json
import math
from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timedelta, timezone

from .match_data import full_riot_id, hidden, public_name, public_puuid, queryable, stable_id, valid_id


class HistoryError(ValueError):
    pass


def text(value, default="", limit=200):
    if value is None:
        return default
    return "".join(c for c in str(value) if c >= " " and c != "\x7f")[:limit].strip() or default


def number(value, default=0, maximum=10**12):
    if isinstance(value, bool):
        return default
    try:
        n = float(value)
        return n if math.isfinite(n) and 0 <= n <= maximum else default
    except (ValueError, TypeError, OverflowError):
        return default


def iso_time(value) -> str:
    """Preserve missing dates; normalise numeric seconds/milliseconds to UTC."""
    if value is None or value == "":
        return ""
    try:
        if isinstance(value, (int, float)) or (isinstance(value, str) and value.replace(".", "", 1).isdigit()):
            n = float(value)
            if not math.isfinite(n) or n < 0:
                raise ValueError
            if n > 10**11:
                n /= 1000
            dt = datetime.fromtimestamp(n, timezone.utc)
        else:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat(timespec="seconds")
    except (ValueError, TypeError, OverflowError, OSError):
        raise HistoryError("对局时间格式无效，请使用 ISO 日期或 Unix 时间戳") from None


def _win(value):
    if isinstance(value, bool):
        return value
    if value in (1, "1", "Win", "win", "true", "True"):
        return True
    if value in (0, "0", "Fail", "Loss", "loss", "false", "False"):
        return False
    return None


def _ids(raw, fallback=()):
    result = []
    values = raw if isinstance(raw, (list, tuple)) else fallback
    for value in values:
        if isinstance(value, dict):
            value = value.get("itemID", value.get("itemId", value.get("id")))
        if isinstance(value, bool):
            continue
        sid = text(value)
        if sid and sid != "0" and sid.isdigit():
            result.append(sid)
    return result[:12]


def _augment_ids(participant, stats):
    # Some records have a four-entry list plus extra numbered slots. Keep
    # the list's order and consult only slots beyond its populated prefix.
    result = _ids(participant.get("augments"))
    for slot in range(len(result) + 1, 7):
        key = f"playerAugment{slot}"
        for aid in _ids([stats.get(key), participant.get(key)]):
            if aid not in result:
                result.append(aid)
                break
    return result


def normalize_match(raw: dict, region="local") -> dict:
    """Accept client detail records, nested match data, or already normalized rows."""
    if not isinstance(raw, dict):
        raise HistoryError("每条战绩必须是 JSON 对象")
    metadata = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {}
    data = raw.get("info") if isinstance(raw.get("info"), dict) else raw
    mid = text(data.get("id") or data.get("gameId") or metadata.get("matchId"))
    if not mid:
        raise HistoryError("战绩缺少稳定对局 ID（id/gameId）")
    participants = data.get("participants")
    if not isinstance(participants, list) or not 1 <= len(participants) <= 100:
        raise HistoryError("战绩 participants 必须包含 1–100 位参与者")
    identities = {}
    raw_identities = data.get("participantIdentities")
    for row in raw_identities if isinstance(raw_identities, list) else []:
        if isinstance(row, dict) and row.get("participantId") is not None and isinstance(row.get("player"), dict):
            identities[str(row.get("participantId"))] = row["player"]
    result = []
    seen = set()
    for index, p in enumerate(participants):
        if not isinstance(p, dict):
            raise HistoryError("参与者记录必须是对象")
        player = identities.get(str(p.get("participantId")), {})
        stat = p.get("stats") if isinstance(p.get("stats"), dict) else p
        concealed = hidden(p) or hidden(player)
        pid = ""
        if not concealed and p.get("identity_stable") is not False:
            pid = valid_id(p.get("puuid")) or valid_id(player.get("puuid")) or stable_id(p)
        stable = bool(pid)
        if not pid and not concealed and p.get("identity_stable") is not False:
            # participantId is local to a match, never a globally stable key.
            for scope, key in (("summoner", "summonerId"), ("account", "accountId")):
                v = valid_id(p.get(key)) or valid_id(player.get(key))
                if v:
                    pid, stable = f"{scope}:{v}", True
                    break
        if not pid:
            pid, stable = f"match:{mid}:participant:{index + 1}", False
        pid = text(pid)
        if pid in seen:
            raise HistoryError("同一对局中参与者身份重复")
        seen.add(pid)
        name = public_name({} if concealed else {**player, **p})
        items = _ids(p.get("items"), [stat.get(f"item{i}") for i in range(7)])
        augments = _augment_ids(p, stat)
        member = {
            "id": pid, "name": name, "identity_stable": stable,
            "team": text(p.get("team", p.get("teamId"))),
            "champion_id": text(p.get("champion_id") or p.get("championId")),
            "win": _win(stat.get("win", p.get("win"))),
            "kills": int(number(stat.get("kills"))), "deaths": int(number(stat.get("deaths"))),
            "assists": int(number(stat.get("assists"))), "items": items, "augments": augments,
        }
        if p.get("isBot") or player.get("isBot"):
            member["isBot"] = True
        result.append(member)
    queue = data.get("queue")
    if isinstance(queue, dict):
        queue = queue.get("id", queue.get("queueId"))
    output = {
        "id": mid, "provider": text(raw.get("provider") or data.get("provider"), "lcu"),
        "region": text(raw.get("region") or data.get("region"), text(region, "local")),
        "queue": text(queue) or text(data.get("queueId")) or text(data.get("gameMode")),
        "patch": text(data.get("patch") or data.get("gameVersion")),
        "started_at": iso_time(data.get("started_at") or data.get("gameCreation") or data.get("gameStartTimestamp") or data.get("gameCreationDate")),
        "duration": int(number(data.get("duration", data.get("gameDuration")))),
        "participants": result,
    }
    for field in ("self_player_id", "queried_player_id"):
        value = valid_id(raw.get(field) or data.get(field))
        if value and value in seen:
            output[field] = value
    return output


def match_key(match):
    return json.dumps([match["provider"], match["region"], match["id"]], ensure_ascii=False, separators=(",", ":"))


def _history_perspective(match):
    """Prefer the query target, even for games also including the signed-in player."""
    players = match["participants"]
    focus = match.get("queried_player_id") or match.get("self_player_id")
    return next((p for p in players if p["id"] == focus), players[0])


def _match_row(key, m, p, *, include_roster=True):
    row = {"id": key, "key": key, "match_id": m["id"], "name": p["name"], "player_id": p["id"],
           "champion": p["champion_id"], "champion_id": p["champion_id"],
           "win": p["win"], "kda": f"{p['kills']}/{p['deaths']}/{p['assists']}",
           "kills": p["kills"], "deaths": p["deaths"], "assists": p["assists"],
           "started_at": m["started_at"], "region": m["region"], "queue": m["queue"],
           "duration": m["duration"]}
    if include_roster:
        row["participants"] = deepcopy(m["participants"])
    return row


def _summary(rows):
    wins = sum(r["win"] is True for r in rows)
    losses = sum(r["win"] is False for r in rows)
    deaths = sum(r["deaths"] for r in rows)
    assists_and_kills = sum(r["kills"] + r["assists"] for r in rows)
    return {"games": len(rows), "wins": wins, "losses": losses,
            "win_rate": wins / (wins + losses) if wins + losses else None,
            "kda": assists_and_kills / max(1, deaths) if rows else None, "matches": rows}


def unpack_matches(body):
    if isinstance(body, list):
        return body
    if isinstance(body, dict):
        if isinstance(body.get("matches"), list):
            return body["matches"]
        games = body.get("games")
        if isinstance(games, list):
            return games
        if isinstance(games, dict) and isinstance(games.get("games"), list):
            return games["games"]
        return [body]
    raise HistoryError("客户端战绩列表格式无效")


def _batch(matches):
    """Build a fresh batch without referring to any earlier query."""
    def quality(match):
        return (len(match["participants"]), match["queue"] not in ("", "0"),
                _history_perspective(match)["win"] is not None)

    batch = {}
    for raw in matches:
        match = normalize_match(raw)
        key = match_key(match)
        # An abbreviated projection must not overwrite a more complete roster.
        previous = batch.get(key)
        if previous and quality(previous) > quality(match):
            continue
        batch[key] = match
    return dict(sorted(batch.items(), key=lambda item: item[1]["started_at"], reverse=True))


def opponent_summary(matches, player, limit=10):
    """Summarize a single LCU reply, retaining only the requested player's rows."""
    if not queryable(player):
        return _summary([])
    sid = public_puuid(player)
    region = text(player.get("region"), "local").casefold()
    rows = []
    for key, match in _batch(matches).items():
        if region != "local" and match["region"].casefold() != region:
            continue
        target = match.get("queried_player_id") or sid
        if not target or (sid and target != sid):
            continue
        member = next((p for p in match["participants"] if stable_id(p) == target), None)
        if member:
            rows.append(_match_row(key, match, member, include_roster=False))
    # For a Riot ID resolved by LCU, require one unambiguous player and region.
    if len({(r["player_id"], r["region"].casefold()) for r in rows}) != 1:
        return _summary([])
    return _summary(rows[:max(1, min(10, int(limit)))])


class Repository:
    """The controller publishes completed queries here on the UI thread."""

    def __init__(self):
        self._matches = {}

    def __len__(self):
        return len(self._matches)

    def set_matches(self, matches):
        self._matches = _batch(matches)

    def clear(self):
        self._matches = {}

    close = clear

    def get_match(self, key):
        matches = self._matches
        key = str(key)
        if key in matches:
            return deepcopy(matches[key])
        found = [m for m in matches.values() if m["id"] == key]
        return deepcopy(found[0]) if len(found) == 1 else {}

    def list_matches(self, filter_text="", limit=100):
        q = text(filter_text).casefold()
        out = []
        for key, m in self._matches.items():
            players = m["participants"]
            found = [p for p in players if q and (q == p["id"].casefold() or q == p["name"].casefold())]
            if not found and q and "#" not in q:
                found = [p for p in players if q in p["name"].casefold()]
            if q and not found and q not in m["id"].casefold():
                continue
            p = found[0] if found else _history_perspective(m)
            out.append(_match_row(key, m, p))
            if len(out) >= max(1, min(int(limit), 10000)):
                break
        return out

    def player_summary(self, player, limit=10):
        """Filter the current display batch by stable ID or an unambiguous full tag."""
        sid = stable_id(player)
        tag = "" if hidden(player) or sid else full_riot_id(public_name(player)).casefold()
        if not sid and not tag:
            return _summary([])
        region = text(player.get("region"), "local").casefold()
        rows = []
        for key, match in self._matches.items():
            if match["region"].casefold() != region:
                continue
            for member in match["participants"]:
                member_id = stable_id(member)
                if member_id and (member_id == sid or (tag and full_riot_id(member["name"]).casefold() == tag)):
                    rows.append(_match_row(key, match, member))
        if len({row["player_id"] for row in rows}) != 1:
            return _summary([])
        return _summary(rows[:max(1, min(100, int(limit)))])

    def personal_archive(self, player=None, all_queues=False) -> dict:
        """Count one perspective per game. A queue filter never changes the player."""
        from .recommendation import MAYHEM_QUEUES

        if isinstance(player, str):
            player = {"id": player}
        if player is not None:
            sid = stable_id(player)
            region = text(player.get("region"), "local").casefold()
        members = []
        for match in self._matches.values():
            if not all_queues and match["queue"] not in MAYHEM_QUEUES:
                continue
            if player is None:
                members.append(_history_perspective(match))
            elif sid and match["region"].casefold() == region:
                member = next((p for p in match["participants"] if stable_id(p) == sid), None)
                if member:
                    members.append(member)
        heroes, augments = defaultdict(list), defaultdict(list)
        for member in members:
            if member["champion_id"] not in ("", "0"):
                heroes[member["champion_id"]].append(member)
            for aid in set(member["augments"]):
                augments[aid].append(member)

        def grouped(groups, field):
            rows = []
            for key, players in groups.items():
                stats = _summary(players)
                row = {field: key, "games": stats["games"], "wins": stats["wins"], "win_rate": stats["win_rate"]}
                if field == "champion_id":
                    row.update(losses=stats["losses"], kda=stats["kda"])
                rows.append(row)
            return sorted(rows, key=lambda r: (-r["games"], r["win_rate"] is None, -(r["win_rate"] or 0), r[field]))

        totals = _summary(members)
        return {"total_games": totals["games"], "wins": totals["wins"], "losses": totals["losses"],
                "win_rate": totals["win_rate"], "avg_kda": totals["kda"],
                "hero_stats": grouped(heroes, "champion_id"), "augment_stats": grouped(augments, "augment_id")}

    def premade_pairs(self, players=None, min_games=3, days=30):
        """Return pair evidence only, never turn connected pairs into a party."""
        min_games, days = max(1, int(min_games)), max(1, min(int(days), 3650))
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
        wanted = None
        current = {}
        if players is not None:
            wanted = {text(p.get("id") or p.get("puuid")) if isinstance(p, dict) else text(p) for p in players}
            wanted.discard("")
            if not wanted:
                return []
            current = {text(p.get("id") or p.get("puuid")): p for p in players if isinstance(p, dict)}
        pairs = {}
        for key, m in self._matches.items():
            if m["started_at"] < since:
                continue
            teams = {}
            for p in m["participants"]:
                if not p["identity_stable"] or p["team"] in ("", "0") or (wanted is not None and p["id"] not in wanted):
                    continue
                if current.get(p["id"], {}).get("region") not in (None, "", m["region"]):
                    continue
                teams.setdefault(p["team"], []).append(p)
            for team in teams.values():
                for a, b in itertools.combinations(sorted(team, key=lambda p: p["id"]), 2):
                    a_team, b_team = current.get(a["id"], {}).get("team"), current.get(b["id"], {}).get("team")
                    if a_team and b_team and str(a_team) != str(b_team):
                        continue
                    group = (m["provider"], m["region"], a["id"], b["id"])
                    row = pairs.setdefault(group, {"ids": [a["id"], b["id"]], "names": [a["name"], b["name"]],
                        "region": m["region"], "games": 0, "last_seen": m["started_at"], "evidence": [],
                        "note": "近期同队记录，不代表本局正在组队；未标记也不代表单排"})
                    row["games"] += 1
                    row["evidence"].append({"key": key, "match_id": m["id"], "started_at": m["started_at"], "team": a["team"]})
        return sorted((r for r in pairs.values() if r["games"] >= min_games), key=lambda r: (-r["games"], r["names"]))
