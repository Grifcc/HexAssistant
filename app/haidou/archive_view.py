"""Local archive, populated only when its history tab is active."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QHeaderView, QVBoxLayout, QWidget

from .ui import DataTable, MUTED, _card, _label, _number, _portrait, _rate
from .visuals import RARITY


def _kda(value):
    return f"{value:.2f}" if value is not None else "—"


class PersonalArchive(QWidget):
    def __init__(self):
        super().__init__()
        self._signature = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        card, head = _card()
        line = QHBoxLayout()
        self.scope = _label(name="connected", wrap=True)
        line.addWidget(self.scope, 1)
        self.all_local = QCheckBox("全部本地记录（含其他账号和队列）")
        line.addWidget(self.all_local)
        head.addLayout(line)
        self.summary = _label(name="score", wrap=True)
        head.addWidget(self.summary)
        self.note = _label(muted=True, wrap=True)
        head.addWidget(self.note)
        layout.addWidget(card)
        columns = QHBoxLayout()
        columns.setSpacing(14)
        layout.addLayout(columns, 1)
        self.hero_title = _label(name="sectionTitle")
        self.augment_title = _label(name="sectionTitle")
        self.hero_table = DataTable(["英雄", "场次", "胜 / 负", "胜率", "KDA"])
        self.hero_table.setIconSize(QSize(26, 26))
        self.augment_table = DataTable(["稀有度", "海克斯", "选取场次", "胜率"])
        for title, table, widths, count_col, stretch in (
            (self.hero_title, self.hero_table, (0, 68, 78, 72, 69), 1, 55),
            (self.augment_title, self.augment_table, (79, 0, 95, 72), 2, 45),
        ):
            col = QVBoxLayout()
            col.addWidget(title)
            col.addWidget(table)
            columns.addLayout(col, stretch)
            table.horizontalHeader().setStretchLastSection(False)
            for i, width in enumerate(widths):
                if width:
                    table.setColumnWidth(i, width)
                else:
                    table.horizontalHeader().setSectionResizeMode(i, QHeaderView.Stretch)
            table.sortByColumn(count_col, Qt.DescendingOrder)

    def refresh(self, snapshot, load):
        account = snapshot.get("account") or {}
        data = snapshot.get("data") or {}
        all_local = self.all_local.isChecked()
        signature = (snapshot.get("history_revision"), account.get("id"), account.get("region"),
                     all_local, data.get("seq"), data.get("static_patch"))
        if "history_revision" in snapshot and signature == self._signature:
            return
        archive = load(all_local)
        self._signature = signature if archive else None
        own = bool(account.get("id")) and not all_local
        scope = "当前账号" if own else "本地记录（不限账号）"
        queues = "全部队列" if all_local else "海斗及队列未知的对局"
        self.scope.setText(f"个人样本统计  ·  {scope}  ·  {queues}")
        archive = archive or {}
        games = archive.get("total_games", 0)
        self.summary.setText(
            f"{_number(games)} 场    {archive.get('wins', 0)} 胜 / {archive.get('losses', 0)} 负"
            f"     胜率 {_rate(archive.get('win_rate'))}     平均 KDA {_kda(archive.get('avg_kda'))}"
        )
        note = "胜负未知的对局只计入场次和 KDA。KDA 按总击杀与助攻之和除以总死亡计算，零死亡按 1 计。"
        if not own:
            note = "每局只统计一名玩家，优先选择记录中标注的本人，其次是查询对象，最后取参与者列表首位。\n" + note
        if not games:
            note = "暂无对应战绩，请在「历史战绩」同步或导入 JSON。\n" + note
        self.note.setText(note)
        prefix = "我的" if own else "本地"
        self.hero_title.setText(f"{prefix}常用英雄表现")
        self.augment_title.setText(f"{prefix}常用海克斯表现")
        heroes = {str(r["id"]): r["name"] for r in snapshot.get("heroes", [])}
        choices = {str(r["id"]): r for r in snapshot.get("augment_choices", [])}
        hero_rows = []
        for row in archive.get("hero_stats", []):
            hid = row["champion_id"]
            hero_rows.append({**row, "id": hid, "name": heroes.get(hid, hid),
                              "record": f"{row['wins']} / {row['losses']}"})
        augment_rows = []
        for row in archive.get("augment_stats", []):
            aid = row["augment_id"]
            choice = choices.get(aid, {})
            rarity, color = RARITY.get(choice.get("rarity"), ("—", MUTED))
            augment_rows.append({**row, "id": aid, "name": choice.get("name", aid), "rarity": rarity, "color": color})

        def portrait(row, item):
            item.setIcon(QIcon(_portrait(row["id"], self.devicePixelRatioF())))

        def tint(row, item):
            item.setForeground(QColor(row["color"]))

        self.hero_table.populate(hero_rows, [("name", None, portrait), ("games", _number),
            ("record", None), ("win_rate", _rate), ("kda", _kda)])
        self.augment_table.populate(augment_rows, [("rarity", None, tint), ("name", None),
            ("games", _number), ("win_rate", _rate)])
