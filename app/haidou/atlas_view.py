"""Search the local augment atlas without touching the active match."""
from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt, QSignalBlocker, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QHeaderView, QHBoxLayout, QLineEdit,
    QSplitter, QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout, QWidget,
)

from .offer_rating import synergy_index
from .synergy_explorer import atlas_rows, augment_atlas_detail
from .visuals import RARITY

_MUTED = "#91a4bd"
_TEAL = "#63e5ce"
_ALERT = "#ffaaaa"
_KINDS = {"upgrade": "装备升级", "quest": "任务目标", "scaling": "属性加成", "attribute": "关联属性"}


def _muted(text):
    return f'<span style="color:{_MUTED};font-size:12px">{escape(text)}</span>'


def _section(key, title, color=_TEAL):
    return (f'<p style="margin:18px 0 7px;color:{color};font-size:15px">'
            f'<a name="{key}"></a><b>{title}</b></p>')


def _table(rows):
    if not rows:
        return _muted("暂无收录")
    cells = []
    for i, row in enumerate(rows):
        bg = "#142238" if i % 2 else "#101d30"
        cells.append(f'<tr bgcolor="{bg}">' + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>")
    return '<table width="99%" cellpadding="5" cellspacing="0">' + "".join(cells) + "</table>"


def _restrictions(rule):
    notes = [rule.get("directed_note")]
    if rule.get("roles"):
        notes.append("推荐适用定位为" + "、".join(rule["roles"]))
    if rule.get("excluded"):
        notes.append("不适用于" + "、".join(rule["excluded"]))
    if rule.get("blocked_by"):
        notes.append("已选「" + "」或「".join(rule["blocked_by"]) + "」时不适用")
    return "<br>".join(_muted(note) for note in notes if note)


def _links_table(links):
    rows = []
    # Some cards have the same exclusion on every link. State it once.
    restrictions = [_restrictions(link) for link in links]
    common = restrictions[0] if len(links) > 1 and len(set(restrictions)) == 1 else ""
    for link, caveat in zip(links, restrictions):
        color = RARITY.get(link["partner_rarity"], ("", _MUTED))[1]
        name = (f'<a href="augment:{escape(link["partner_id"])}" style="color:{color}">'
                f'{escape(link["partner_name"])}</a>')
        tint = _TEAL if link["weight"] > 0 else _ALERT
        value = "禁用" if link.get("disables") else f'{link["weight"]:+g}'
        why = escape(link["why"])
        if caveat and not common:
            why += "<br>" + caveat
        rows.append((name, f'<b style="color:{tint}">{value}</b>', why))
    return common + _table(rows)


def _detail_html(data):
    rarity, color = RARITY.get(data["rarity"], ("未知", _MUTED))
    rate = f'{data["win_rate"]:.1%}' if data["win_rate"] is not None else "暂无数据"
    desc = escape(data["description"] or "当前资料暂无官方描述。").replace("\n", "<br>")
    patches = "、".join(synergy_index()[0]["patches"])
    parts = [
        f'<p style="margin:0"><span style="color:{color};background-color:#273655">&nbsp;{rarity}&nbsp;</span>'
        f' &nbsp;<b style="font-size:21px">{escape(data["name"])}</b>&nbsp; {_muted("#" + data["id"])}</p>',
        f'<p>全英雄胜率 &nbsp;<b style="color:{_TEAL}">{rate}</b>&nbsp; · &nbsp;{data["games"]:,} 局</p>',
        f'<p>{desc}</p>', _muted(f"{patches} 机制权重仅供本地排序参考，不代表组合胜率。"),
        '<p>' + " &nbsp; · &nbsp; ".join(f'<a style="color:#a6d7ff" href="#{key}">{name}</a>'
                                        for key, name in (("links", "联动"), ("warn", "冲突"),
                                                          ("items", "装备"), ("heroes", "英雄"))) + "</p>",
        _section("links", f'正向联动牌 · {len(data["positive_synergies"])}'),
        _links_table(data["positive_synergies"]),
        _section("warn", f'冲突与禁用警示 · {len(data["conflicts"])}', _ALERT),
        _links_table(data["conflicts"]),
        _section("items", "关联装备机制"),
    ]
    items = []
    for rule in data["item_rules"]:
        names = "、".join(rule["items"])
        lines = [f'<b>{escape(names)}</b>', escape(rule["reason"]), _restrictions(rule)]
        items.append((_KINDS[rule["kind"]], "<br>".join(filter(None, lines))))
    parts.extend([_table(items), _section("heroes", "最佳契合英雄 Top 10"),
                  _muted("仅列该分段至少 250 局的样本，按平滑胜率排序，显示原始胜率。点击英雄查看排行。")])
    heroes = [
        (f'{i:02}', f'<a href="hero:{escape(h["hero_id"])}" style="color:#a6d7ff">{escape(h["hero_name"])}</a>',
         f'{h["win_rate"]:.1%}', f'{h["games"]:,} 局')
        for i, h in enumerate(data["best_heroes"], 1)
    ]
    parts.append(_table(heroes) if heroes else "<p>暂无满足样本门槛的英雄。</p>")
    return "".join(parts)


class AtlasView(QSplitter):
    hero_requested = Signal(str)

    def __init__(self, catalog):
        super().__init__(Qt.Horizontal)
        self.catalog = catalog
        self.current_id = None
        self._rows = []
        self._version = self._band = None
        self.setChildrenCollapsible(False)
        left = QWidget()
        layout = QVBoxLayout(left)
        layout.setContentsMargins(0, 0, 6, 0)
        filters = QHBoxLayout()
        self.query = QLineEdit()
        self.query.setPlaceholderText("搜索海克斯名称或 ID")
        self.query.setClearButtonEnabled(True)
        self.rarity = QComboBox()
        self.rarity.setAccessibleName("稀有度或联动筛选")
        for label, key in [("全部", ""), ("白银", "silver"), ("黄金", "gold"), ("棱彩", "prismatic"),
                           ("仅含联动规则", "linked")]:
            self.rarity.addItem(label, key)
        filters.addWidget(self.query, 1)
        filters.addWidget(self.rarity)
        layout.addLayout(filters)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["稀有度", "海克斯", "机制规则"])
        self.table.setMinimumWidth(315)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(38)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Fixed)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 60)
        self.table.setColumnWidth(2, 125)
        layout.addWidget(self.table)
        self.addWidget(left)
        self.detail = QTextBrowser()
        self.detail.setMinimumWidth(290)
        self.detail.setOpenLinks(False)
        self.detail.setOpenExternalLinks(False)
        self.addWidget(self.detail)
        self.setSizes([362, 620])
        self.setStretchFactor(1, 1)
        self.detail.anchorClicked.connect(self._follow)
        self.table.itemSelectionChanged.connect(lambda: self._select(self.table.currentRow()))
        self.query.textChanged.connect(self._filter)
        self.rarity.currentIndexChanged.connect(self._filter)

    def refresh(self, band="all"):
        """Lazy first build. Preserve selection and scroll across live polls."""
        if self.catalog is None:
            self.detail.setPlainText("暂无本地海克斯资料。")
            return
        store = self.catalog.store
        with self.catalog.lock, store._lock:
            version = (id(store.dataset), getattr(store.dataset, "revision", None), id(store.static))
            if self._version == version and self._band == band:
                return
            self._band = band
            changed = self._version != version
            if changed:
                self._version = version
                self._rows = atlas_rows(self.catalog)
        if changed:
            self._populate()
            self._filter()
        else:
            self._select(self.table.currentRow())

    def _populate(self):
        with QSignalBlocker(self.table):
            self.table.setRowCount(len(self._rows))
            for i, row in enumerate(self._rows):
                rarity, color = RARITY.get(row["rarity"], ("—", _MUTED))
                badge = f'{row["positive_count"]} 联动 · {row["conflict_count"]} 冲突'
                for col, text in enumerate((rarity, row["name"], badge)):
                    item = QTableWidgetItem(text)
                    item.setData(Qt.UserRole, row["id"])
                    item.setToolTip(f'{row["name"]} · {row["id"]} · {badge}')
                    if col != 1:
                        item.setForeground(QColor(color if col == 0 else _MUTED))
                    self.table.setItem(i, col, item)

    def _filter(self):
        text, kind = self.query.text().strip().casefold(), self.rarity.currentData()
        target = -1
        with QSignalBlocker(self.table):
            for i, row in enumerate(self._rows):
                matches = (not kind or kind == row["rarity"] or
                           kind == "linked" and (row["positive_count"] or row["conflict_count"]))
                visible = matches and (text in row["name"].casefold() or text in row["id"])
                self.table.setRowHidden(i, not visible)
                if visible and (target < 0 or row["id"] == self.current_id):
                    target = i
            self.table.setCurrentCell(target, 1)
        self._select(target)

    def _select(self, row):
        if row < 0:
            self.current_id = None
            self.detail.setPlainText("暂无匹配结果，请修改搜索词或筛选条件。")
            return
        self.current_id = self._rows[row]["id"]
        data = augment_atlas_detail(self.catalog, self.current_id, self._band)
        self.detail.setHtml(_detail_html(data))
        self.detail.verticalScrollBar().setValue(0)

    def focus_augment(self, aid):
        """A double click or a partner link must work through stale filters."""
        with QSignalBlocker(self.query), QSignalBlocker(self.rarity):
            self.query.clear()
            self.rarity.setCurrentIndex(0)
        self.current_id = str(aid)
        self._filter()
        self.table.scrollToItem(self.table.currentItem(), QAbstractItemView.PositionAtCenter)

    def _follow(self, url):
        if url.scheme() == "augment":
            self.focus_augment(url.path())
        elif url.scheme() == "hero":
            self.hero_requested.emit(url.path())
        elif url.hasFragment():
            self.detail.scrollToAnchor(url.fragment())
