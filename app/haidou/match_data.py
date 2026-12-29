"""Public match identities and team labels. Never match by champion or roster position."""
from __future__ import annotations

import re


UNKNOWN = "身份未提供"


def _string(value):
    return value.strip() if isinstance(value, str) else ""


def hidden(row):
    visibility = _string(row.get("nameVisibilityType")).upper()
    return bool(row.get("isAnonymous") or row.get("isHidden") or row.get("hidden")
                or (visibility and visibility not in {"VISIBLE", "PUBLIC", "REVEALED"}))


def public_name(row):
    if hidden(row):
        return UNKNOWN
    name = _string(row.get("riotId")) or _string(row.get("riotIdGameName")) or _string(row.get("gameName"))
    name = name or _string(row.get("name")) or _string(row.get("displayName")) or _string(row.get("summonerName"))
    tag = (_string(row.get("riotIdTagLine")) or _string(row.get("riotIdTagline"))
           or _string(row.get("tagLine")) or _string(row.get("tagline")))
    if tag and name and "#" not in name:
        name += "#" + tag
    return name if name and name.isprintable() and len(name) <= 200 else UNKNOWN


def full_riot_id(name):
    name = _string(name)
    if not name.isprintable() or name.count("#") != 1:
        return ""
    game_name, tag = name.split("#")
    if not game_name.strip() or game_name == UNKNOWN or not tag or any(c.isspace() for c in tag):
        return ""
    return name


def valid_id(value):
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        return ""
    value = str(value).strip()
    if not value.strip("0-") or value in (".", "..", "-1") or len(value) > 200:
        return ""
    return value if value.isprintable() else ""


def stable_id(row):
    if hidden(row) or row.get("identity_stable") is False:
        return ""
    sid = valid_id(row.get("puuid")) or valid_id(row.get("id"))
    return "" if sid.startswith("match:") else sid


def public_puuid(row):
    sid = stable_id(row)
    if sid.startswith(("account:", "summoner:")) or not re.fullmatch("[A-Za-z0-9_.:-]{1,200}", sid):
        return ""
    return sid


def queryable(row):
    if not row or hidden(row) or row.get("isBot") or row.get("queryable") is False:
        return False
    return bool(public_puuid(row) or full_riot_id(public_name(row)))


def _team(value):
    raw = str(value or "").upper()
    return {"ORDER": "100", "CHAOS": "200", "0": "", "UNKNOWN": ""}.get(raw, raw)


def _label(rows, own_id, region):
    for row in rows:
        row["team"] = _team(row.get("team"))
        row["region"] = region
        row["queryable"] = queryable(row)
        row["side"] = "self" if ((own_id and stable_id(row) == own_id) or row.get("is_self")) else "unknown"
    teams = {row["team"] for row in rows if row["side"] == "self" and row["team"]}
    if len(teams) == 1:
        for row in rows:
            if row["side"] != "self" and row["team"]:
                row["side"] = "ally" if row["team"] in teams else "enemy"
    return rows


def match_roster(match):
    """Annotate a saved match from the signed-in player's perspective, if present."""
    rows = [dict(p) for p in match.get("participants", [])]
    return _label(rows, valid_id(match.get("self_player_id")), match.get("region", "local"))


def _same_display(a, b):
    """For suppressing redundant labels only. Never use this to assign a player ID."""
    left, right = public_name(a), public_name(b)
    if UNKNOWN in (left, right):
        return False
    if (a.get("team") and b.get("team") and _team(a["team"]) != _team(b["team"])):
        return False
    return left.partition("#")[0].casefold() == right.partition("#")[0].casefold()


def _choose_unmatched(rows, remaining, live_only, own_id):
    """Choose one view of ambiguous slots per team, never assign IDs across them."""
    # Gameflow may publish only PUUIDs, while Live publishes only Riot IDs.
    # There is no safe one-to-one join. Prefer the complete named set when
    # available; keep the queryable client rows when Live has only nicknames.
    opaque = {}
    for row in remaining:
        team = _team(row.get("team"))
        sid = public_puuid(row)
        if (team and sid and sid != own_id and not row.get("is_self")
                and public_name(row) == UNKNOWN and queryable(row)):
            opaque.setdefault(team, []).append(row)
    for team, client_rows in opaque.items():
        labels = [r for r in live_only if _team(r.get("team")) == team
                  and not stable_id(r) and not r.get("is_self") and not r.get("isBot")]
        if not labels:
            continue
        tags = {full_riot_id(public_name(r)).casefold() for r in labels if queryable(r)}
        if len(labels) >= len(client_rows) and len(tags) == len(labels) and "" not in tags:
            rows = [r for r in rows if r not in client_rows]
        else:
            live_only = [r for r in live_only if r not in labels]
    return rows + live_only


def merge_roster(lcu, live):
    """Preserve public IDs. Join by PUUID, explicit local player or unique, full Riot ID."""
    identity = lcu.get("identity") or {}
    own_id = stable_id(identity)
    rows = []
    for p in lcu.get("participants") or []:
        if hidden(p):
            continue
        row = dict(p)
        if own_id and stable_id(row) == own_id and public_name(identity) != UNKNOWN:
            row["name"] = public_name(identity)
        rows.append(row)
    live_rows = [p for p in live.get("participants") or [] if not hidden(p)]
    remaining = list(rows)
    live_only = []
    for p in live_rows:
        sid = stable_id(p)
        riot_id = full_riot_id(public_name(p)).casefold()
        same = [r for r in remaining if sid and stable_id(r) == sid]
        if not same and not sid and own_id and p.get("is_self"):
            same = [r for r in remaining if stable_id(r) == own_id]
        if not same and riot_id and sum(1 for r in live_rows if public_name(r).casefold() == riot_id) == 1:
            same = [r for r in remaining if (not sid or not stable_id(r))
                    and full_riot_id(public_name(r)).casefold() == riot_id]
        if not same and not sid and not p.get("is_self"):
            # A bare Live nickname is not an identity. If that label already
            # appears once on the same team, retain the LCU row unchanged.
            labels = [r for r in remaining if stable_id(r) and _same_display(r, p)
                      and not (riot_id and full_riot_id(public_name(r)))]
            if len(labels) == 1 and sum(_same_display(r, p) for r in live_rows) == 1:
                remaining.remove(labels[0])
                continue
        if len(same) != 1:
            live_only.append(dict(p))
            continue
        row = same[0]
        remaining.remove(row)
        for field in ("team", "id", "champion_id", "champion_name", "items", "level", "is_self", "isBot"):
            if p.get(field) and not row.get(field):
                row[field] = p[field]
        if riot_id or public_name(row) == UNKNOWN:
            row["name"] = public_name(p)
    rows = _choose_unmatched(rows, remaining, live_only, own_id)
    return _label(rows, own_id, lcu.get("region") or "local")
