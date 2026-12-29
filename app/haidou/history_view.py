"""Team rosters for the current query. All images come from the bundle."""
from __future__ import annotations

from html import escape

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import QTextBrowser

from .match_data import full_riot_id, match_roster, public_puuid
from .visuals import RARITY, bundled_pixmap


def _text(value):
    return escape(str(value if value not in (None, "") else "—"))


def _lines(entries, count, separator=" "):
    return "<br>".join(separator.join(entries[i:i + count]) for i in range(0, len(entries), count)) or "—"


class MatchDetails(QTextBrowser):
    playerClicked = Signal(dict)

    def __init__(self):
        super().__init__()
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self._players = {}
        self.anchorClicked.connect(self._player_clicked)

    def clear(self):
        self._players.clear()
        super().clear()

    def _player_clicked(self, url):
        player = self._players.get(url.path()) if url.scheme() == "player" else None
        if player:
            self.playerClicked.emit(player)

    def _icon(self, kind, key, size):
        pixmap = bundled_pixmap(key, hero=kind == "hero")
        if pixmap.isNull():
            return ""
        src = f"{kind}://{key}"
        self.document().addResource(QTextDocument.ImageResource, QUrl(src), pixmap)
        return f'<img src="{_text(src)}" width="{size}" height="{size}" style="vertical-align:middle">&nbsp;'

    def _player(self, player, rarities):
        side = player["side"]
        role = {"self": "本人", "ally": "队友", "enemy": "对手", "unknown": "玩家"}[side]
        name = _text(player.get("name"))
        if player["queryable"]:
            sid = public_puuid(player)
            target = sid or full_riot_id(player.get("name"))
            self._players[target] = {"id": sid, "region": player["region"], "name": player.get("name")}
            href = bytes(QUrl.toPercentEncoding(target)).decode()
            name = f'<a href="player:{href}" style="color:#a6d7ff" title="在本次查询结果中筛选这位玩家">{name}</a>'
        role_color = "#63e5ce" if side == "self" else "#91a4bd"
        hero = self._icon("hero", player.get("champion_id"), 24)
        kda = "/".join(_text(player.get(k)) for k in ("kills", "deaths", "assists"))
        icons = [self._icon("item", key, 18) for key in player.get("item_ids", ())]
        gear = " ".join(icon for icon in icons if icon)
        names = _lines([_text(i) for i in player.get("items", ())], 3, "、")
        chips = []
        ids = player.get("augment_ids", ())
        for index, label in enumerate(player.get("augments", ())):
            rarity = rarities.get(str(ids[index])) if index < len(ids) else None
            color = RARITY.get(rarity, ("", "#b2c7dc"))[1]
            bg = {"prismatic": "#352e51", "gold": "#413525", "silver": "#243950"}.get(rarity, "#26364d")
            chips.append(f'<span style="color:{color};background-color:{bg}">&nbsp;{_text(label)}&nbsp;</span>')
        return (f'<td><span style="color:{role_color}">{role}</span>&nbsp; {name}</td>'
                f'<td>{hero}{_text(player.get("champion"))}</td><td><b>{kda}</b></td>'
                f'<td style="font-size:12px;color:#b7c8dc">{gear + "<br>" if gear else ""}{names}</td>'
                f'<td style="font-size:12px">{_lines(chips, 2)}</td>')

    def set_match(self, detail, choices):
        self._players.clear()
        rarities = {str(a["id"]): a.get("rarity") for a in choices}
        teams = {}
        for player in match_roster(detail):
            teams.setdefault(player["team"], []).append(player)
        mine = next((t for t, rows in teams.items() if any(p["side"] == "self" for p in rows)), "")
        parts = [f'<p style="color:#91a4bd;margin:0 0 6px 0">对局 {_text(detail.get("id"))} · '
                 f'{_text(detail.get("started_at"))} · {_text(detail.get("region"))} · '
                 f'版本 {_text(detail.get("patch"))}</p>']
        if not teams:
            parts.append("<p>该记录没有参与者详情。</p>")
        for team in sorted(teams, key=lambda t: (not t, t != mine, t)):
            players = teams[team]
            heading = {"100": "蓝方队伍", "200": "红方队伍", "": "队伍未知"}.get(team, f"队伍 {_text(team)}")
            if mine and team:
                heading = "我方队伍" if team == mine else "敌方队伍"
            results = {p.get("win") for p in players if p.get("win") is not None}
            if team and len(results) == 1:
                heading += " · 胜利" if True in results else " · 失败"
            bg, color = {"100": ("#173854", "#8bcaff"), "200": ("#452b3e", "#ffacac")}.get(
                team, ("#26364d", "#c1d6ea"))
            parts.append(f'<table width="100%" cellpadding="5" cellspacing="0"><tr bgcolor="{bg}">'
                         f'<td width="21%"><b style="color:{color}">{heading}</b></td>'
                         '<td width="14%">英雄</td><td width="10%">K/D/A</td>'
                         '<td width="30%">装备</td><td width="25%">海克斯</td></tr>')
            for index, player in enumerate(players):
                fill = "#142238" if index % 2 else "#101d30"
                parts.append(f'<tr bgcolor="{fill}" valign="middle">{self._player(player, rarities)}</tr>')
            parts.append("</table>")
        self.setHtml("".join(parts))
        return bool(mine)
