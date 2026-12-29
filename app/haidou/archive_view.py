"""Statistics for the current live query, populated when its tab is active."""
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
        self.all_queues = QCheckBox("包含全部模式队列")
        line.addWidget(self.all_queues)
        head.addLayout(line)
        self.summary = _label(name="score", wrap=True)
        head.addWidget(self.summary)
        self.note = _label(muted=True, wrap=True)
        head.addWidget(self.note)
        layout.addWidget(card)
        columns = QHBoxLayout()
        columns.setSpacing(14)
        layout.addLayout(columns, 1)
        self.hero_title = _label("近期常用英雄表现", name="sectionTitle")
        self.augment_title = _label("近期常用海克斯表现", name="sectionTitle")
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

    def clear(self):
        self._signature = None
        self.summary.clear()
        self.note.clear()
        self.hero_table.clear_rows()
        self.augment_table.clear_rows()

    def refresh(self, snapshot, load):
        data = snapshot.get("data") or {}
        all_queues = self.all_queues.isChecked()
        signature = (snapshot.get("history_revision"), all_queues, data.get("seq"), data.get("static_patch"))
        if "history_revision" in snapshot and signature == self._signature:
            return
        archive = load(all_queues)
        self._signature = signature if archive else None
        queues = "全部队列" if all_queues else "海克斯大乱斗"
        self.scope.setText(f"本次实时查询样本（不落盘缓存）  ·  {queues}")
        archive = archive or {}
        games = archive.get("total_games", 0)
        self.summary.setText(
            f"{_number(games)} 场    {archive.get('wins', 0)} 胜 / {archive.get('losses', 0)} 负"
            f"     胜率 {_rate(archive.get('win_rate'))}     平均 KDA {_kda(archive.get('avg_kda'))}"
        )
        note = "胜负未知的对局只计入场次和 KDA。KDA 按总击杀与助攻之和除以总死亡计算，零死亡按 1 计。"
        if not games and snapshot.get("history_count") and not all_queues:
            note = "本次查询没有海克斯大乱斗战绩。勾选「包含全部模式队列」查看其他对局。"
        elif not games:
            note = "尚未获取战绩，请连接客户端后在「历史战绩」点击「实时查询战绩」。"
        self.note.setText(note)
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
