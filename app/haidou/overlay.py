"""Local HUD. Only an explicit search temporarily asks for keyboard focus."""
from __future__ import annotations

import json
import logging

from PySide6.QtCore import QEvent, QObject, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QPushButton, QScrollArea,
                               QSizePolicy, QVBoxLayout, QWidget)

from lolhex.ui.overlay import ChampSelectLayer
from lolhex.vision import window as win
from .badges import AboveCardBadges, free_side_width
from .context import TRANSMUTES, pending_transmute
from .ui import app_icon, _number, _rate
from .visuals import RARITY, augment_description, bundled_pixmap as _icon

log = logging.getLogger(__name__)
DRAW_KEY = "HaidouEquipmentPanel"
TOOL_FLAGS = Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
PANEL_STYLE = """
QWidget { font-family: 'Microsoft YaHei UI', 'Segoe UI'; color: #e8f1f7; font-size: 12px; }
QLabel, QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }
QLabel#dim { color: #99b1c6; font-size: 11px; }
QLabel#name { font-size: 13px; font-weight: 600; }
QLabel#hero { font-size: 15px; font-weight: 600; }
QLabel#coin { color: #f4cb78; font-weight: 600; }
QLabel#hint { color: #8aead8; font-size: 11px; }
QFrame#next { background: #143438; border-radius: 6px; }
QFrame#next QLabel#name { color: #93fbea; }
QPushButton { background: #192d42; border: 1px solid transparent; border-radius: 5px; padding: 0 4px; color: #c4d7e8; }
QPushButton#selected { color: #9ce9d8; background: #15373d; }
QPushButton#bonus, QPushButton#roll { color: #d3bcff; background: #2c2746; }
QPushButton#extra { color: #8ae6da; background: #112d38; font-size: 11px; }
QPushButton#extra:hover, QPushButton#roll:hover, QPushButton#bonus:hover { border-color: #78c9d0; }
QPushButton[slotButton="true"] { text-align: left; padding-left: 11px; font-size: 13px; font-weight: 600; }
QPushButton#topPick:enabled { color: #f6d492; background: #3d3325; }
QPushButton:checked { background: #173b44; color: #7befd8; border-color: #2d736e; font-weight: 600; }
QPushButton#primary { background: #54dec6; color: #0b2227; font-weight: 600; }
QPushButton#toggle { color: #aae6e5; font-size: 15px; }
QPushButton:hover { background: #2a465a; border-color: #5cdcc5; color: white; }
QPushButton#primary:hover { color: #0b2227; background: #84f2df; }
QPushButton:disabled { color: #7d9aad; background: #142536; }
QScrollBar:vertical { background: transparent; width: 5px; }
QScrollBar::handle:vertical { background: #395369; border-radius: 2px; min-height: 18px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QLineEdit { background: #0c1928; border: 1px solid #3a596f; border-radius: 5px; padding: 6px 8px; }
QLineEdit:focus { border-color: #54dec6; }
QListWidget { background: transparent; border: none; outline: 0; }
QListWidget::item { padding-left: 7px; border-radius: 4px; }
QListWidget::item:selected, QListWidget::item:hover { background: #244455; }
"""


def _native_available():
    return win.IS_WINDOWS and QGuiApplication.platformName() not in ("offscreen", "minimal")


class _Elided(QLabel):
    compact_text = ""

    def paintEvent(self, event):
        metrics = self.fontMetrics()
        if metrics.horizontalAdvance(self.text()) <= self.width():
            return super().paintEvent(event)
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(self.rect(), Qt.AlignLeft | Qt.AlignVCenter,
                         metrics.elidedText(self.compact_text or self.text(), Qt.ElideRight, self.width()))
        painter.end()


def _label(text="", role="", *, flexible=False):
    label = _Elided(text) if flexible else QLabel(text)
    label.setTextFormat(Qt.PlainText)
    label.setObjectName(role)
    if flexible:
        label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return label


def _button(text, callback, role="", height=26):
    btn = QPushButton(text)
    btn.setFocusPolicy(Qt.NoFocus)
    btn.setCursor(Qt.PointingHandCursor)
    btn.setFixedHeight(height)
    btn.setObjectName(role)
    btn.clicked.connect(callback)
    return btn


class _PanelFrame(QFrame):
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QColor(10, 21, 35, 247))
        painter.setPen(QPen(QColor("#3a5567"), 1))
        painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 10, 10)
        painter.end()


class _Picker(_PanelFrame):
    """Owned tool. The default non-activating HUD never needs a flag change."""
    def __init__(self, panel):
        super().__init__(panel, TOOL_FLAGS)
        self.panel = panel
        self.setWindowTitle("海斗助手 · 手动记录")
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_AlwaysShowToolTips)
        self.setStyleSheet(PANEL_STYLE)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(7)
        head = QHBoxLayout()
        self.title = _label("", "name")
        head.addWidget(self.title, 1)
        self.cancel = _button("返回  Esc", self.dismiss)
        head.addWidget(self.cancel)
        layout.addLayout(head)
        self.search = QLineEdit()
        self.search.setMaxLength(50)
        self.search.setClearButtonEnabled(True)
        self.search.setContextMenuPolicy(Qt.NoContextMenu)
        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self._enter)
        self.search.installEventFilter(self)
        layout.addWidget(self.search)
        self.filters = QWidget()
        row = QHBoxLayout(self.filters)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.rarity_buttons = {}
        for key, caption in [("", "全部"), ("silver", "白银"), ("gold", "黄金"), ("prismatic", "棱彩")]:
            btn = _button(caption, lambda _, k=key: self._choose_rarity(k))
            btn.setCheckable(True)
            self.rarity_buttons[key] = btn
            row.addWidget(btn, 1)
        layout.addWidget(self.filters)
        self.results = QListWidget()
        self.results.setFocusPolicy(Qt.NoFocus)
        self.results.setUniformItemSizes(True)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.results.itemClicked.connect(self._pick)
        layout.addWidget(self.results, 1)
        self.tip = _label("", "dim")
        layout.addWidget(self.tip)
        self.choices = []
        self.is_hero = False
        self.rarity = ""

    def configure(self, snapshot, is_hero, *, extra=False, granted_by=None):
        self.is_hero = is_hero
        self.extra = extra
        self.granted_by = granted_by
        group = snapshot.get("context", {}).get("last_offer") or {}
        self.offer_id = group.get("id") if not (extra or group.get("choice")) else None
        self.title.setText("记录质变结果" if granted_by else "记录额外强化" if extra else
                           "选择当前英雄" if is_hero else "补录已选海克斯")
        self.search.setPlaceholderText("搜索英雄名或称号" if is_hero else "输入名称、关键词或编号")
        self.filters.setVisible(not is_hero)
        self.choices = snapshot.get("heroes" if is_hero else "augment_choices") or []
        self.descriptions = {} if is_hero else {
            str(row["id"]): self.panel._description(row["id"]) for row in self.choices if row.get("id")
        }
        self.search.clear()
        self._choose_rarity(TRANSMUTES[granted_by][0] if granted_by else "")

    def _choose_rarity(self, key):
        self.rarity = key
        for k, btn in self.rarity_buttons.items():
            btn.setChecked(k == key)
        self._filter()

    def _filter(self):
        self.results.clear()
        query = self.search.text().casefold().strip()
        for choice in self.choices:
            key = str(choice.get("id") or "")
            name = str(choice.get("name") or key)
            rarity = choice.get("rarity")
            if not key or self.rarity and self.rarity != rarity:
                continue
            search_key = " ".join([name, key, str(choice.get("title") or "")]).casefold()
            if not all(part in search_key for part in query.split()):
                continue
            tag, color = RARITY.get(rarity, ("", "#dbe9fa"))
            if self.is_hero:
                caption = f"{name}   {choice.get('title') or ''}"
            else:
                caption = f"{tag}   {name}"
            item = QListWidgetItem(caption)
            item.setSizeHint(QSize(0, 28))
            item.setForeground(QColor(color))
            item.setData(Qt.UserRole, key)
            if description := self.descriptions.get(key):
                item.setToolTip(f"{name}\n{description}")
            if not self.is_hero and key in self.panel.selected_ids:
                item.setText(caption + "    已选")
                item.setFlags(Qt.NoItemFlags)
                item.setForeground(QColor("#688596"))
            self.results.addItem(item)
        count = self.results.count()
        tip = "按实际获得的强化点选，不占用本轮" if self.extra else "单击或回车记录，↑ ↓ 切换"
        self.tip.setText(f"{count} 项  ·  {tip}" if count else "没有匹配项，请更换关键词或品质")
        if count and query:
            self._move(1)

    def _move(self, step):
        index = self.results.currentRow() + step
        while 0 <= index < self.results.count():
            if self.results.item(index).flags() & Qt.ItemIsEnabled:
                self.results.setCurrentRow(index)
                return
            index += step

    def eventFilter(self, obj, event):
        if event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Down, Qt.Key_Up):
            self._move(1 if event.key() == Qt.Key_Down else -1)
            return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.dismiss()
        else:
            super().keyPressEvent(event)

    def _enter(self):
        self._pick(self.results.currentItem())

    def _pick(self, item):
        if item is None or not (item.flags() & Qt.ItemIsEnabled):
            return
        key = item.data(Qt.UserRole)
        self.dismiss()
        if self.extra:
            self.panel.record(key, "add_extra_augment", granted_by=self.granted_by)
            return
        self.panel.record(key, "set_hero" if self.is_hero else "confirm_augment",
                          offer_id=None if self.is_hero else self.offer_id)

    def dismiss(self):
        self.panel.close_picker(restore_focus=True)

    def closeEvent(self, event):
        # Alt+F4 closes the active picker, not the passive HUD under it.
        self.dismiss()
        super().closeEvent(event)


class _ItemRow(QFrame):
    def __init__(self, index):
        super().__init__()
        self.setObjectName("next" if index == 0 else "alternative")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(8)
        self.icon = _label()
        self.icon.setAlignment(Qt.AlignCenter)
        self.icon.setFixedSize(36 if index == 0 else 30, 36 if index == 0 else 30)
        self.icon.setScaledContents(True)
        layout.addWidget(self.icon)
        grid = QGridLayout()
        grid.setVerticalSpacing(1)
        grid.setHorizontalSpacing(4)
        grid.setColumnStretch(0, 1)
        self.name = _label("", "name", flexible=True)
        self.cost = _label("", "coin")
        self.reason = _label("", "dim", flexible=True)
        self.rate = _label("", "dim")
        self.wait_label = _label("", "hint")
        grid.addWidget(self.name, 0, 0)
        grid.addWidget(self.cost, 0, 1, Qt.AlignRight)
        grid.addWidget(self.reason, 1, 0)
        grid.addWidget(self.rate, 1, 1, Qt.AlignRight)
        grid.addWidget(self.wait_label, 1, 1, Qt.AlignRight)
        layout.addLayout(grid, 1)

    def display(self, item, index):
        pic = _icon(str(item.get("id") or ""))
        if pic.isNull():
            self.icon.setText(str(index + 1))
        else:
            self.icon.setPixmap(pic)
        self.name.setText(str(item.get("name") or item.get("id") or ""))
        gap = item.get("gold_gap")
        cost = item.get("remaining_price") or item.get("price")
        if gap is not None:
            price = f"差 {_number(gap)} 金" if gap > 0 else "金币够"
            if gap <= 0 and cost:
                price = f"可买 {_number(cost)} 金"
        else:
            price = f"{_number(cost)} 金" if cost else "—"
        self.cost.setText(price)
        reason = str(item.get("short_reason") or item.get("reason") or "出装参考")
        rate = _rate(item.get("win_rate"))
        self.rate.setText("样本少" if item.get("low_sample") else f"胜率 {rate}" if rate != "—" else "")
        wait = item.get("wait_text") or ""
        self.wait_label.setText(wait)
        self.wait_label.setVisible(bool(wait))
        self.rate.setVisible(not wait)
        # On the narrow four-card layout, drop the entire rate before eliding the reason.
        self.reason.compact_text = "已有散件" if reason == "已有合成散件" else reason
        self.reason.setText(" · ".join(filter(None, [reason, self.rate.text() if wait else ""])))
        tip = [self.name.text(), item.get("cost_text") or price, wait, item.get("reason"),
               f"{_number(item['games'])} 局 · {rate}" if item.get("games") else "", item.get("stat_scope")]
        self.setToolTip("\n".join(filter(None, tip)))


class _OpponentRow(QWidget):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.key = ""
        row = QGridLayout(self)
        row.setContentsMargins(0, 3, 0, 3)
        row.setVerticalSpacing(1)
        row.setHorizontalSpacing(5)
        row.setColumnStretch(1, 1)
        self.portrait = _label()
        self.portrait.setFixedSize(27, 27)
        self.portrait.setScaledContents(True)
        row.addWidget(self.portrait, 0, 0, 2, 1)
        self.title = _label("", "name", flexible=True)
        self.detail = _label("", "dim", flexible=True)
        row.addWidget(self.title, 0, 1)
        row.addWidget(self.detail, 1, 1, 1, 2)
        self.expand = _button("详情", self._toggle, height=20)
        self.expand.setFixedWidth(42)
        row.addWidget(self.expand, 0, 2)
        self.query = _button("查询", lambda: panel.record(self.key, "query_opponent"))
        self.query.setFixedWidth(49)
        row.addWidget(self.query, 0, 3, 2, 1)
        self.status = _label("", "hint", flexible=True)
        row.addWidget(self.status, 2, 1, 1, 3)
        self.history = _label("", "dim")
        self.history.hide()
        row.addWidget(self.history, 3, 1, 1, 3)

    def _toggle(self):
        for other in self.panel.opponent_rows:
            if other is not self:
                other._collapse()
        if not self.history.isVisible():
            self._show_history()
        else:
            self._collapse()
        self.panel._reposition()
        self.panel.scroll.ensureWidgetVisible(self, 0, 0)

    def _collapse(self):
        self.history.hide()
        self.history.clear()
        self.expand.setText("详情")

    def clear(self):
        self.key = ""
        self._collapse()
        self.query.setEnabled(False)
        for label in (self.portrait, self.title, self.detail, self.status):
            label.clear()
            label.setToolTip("")

    def _show_history(self):
        rows = self.panel.controller.opponent_matches(self.key)
        lines = []
        for match in rows[:10]:
            result = match.get("win")
            label = "胜" if result is True else "负" if result is False else "—"
            lines.append(f"{label}   {match.get('champion') or '未知英雄'}   {match.get('kda') or '—'}")
        self.history.setText("\n".join(lines) or "暂无场次详情")
        self.expand.setText("收起")
        self.history.show()

    def display(self, entry, portraits):
        key = str(entry.get("key") or "")
        games = entry.get("games")
        if key != self.key or not games:
            self._collapse()
        self.key = key
        name = str(entry.get("name") or "身份未公开")
        known = bool(entry.get("queryable") and key)
        champion = str(entry.get("champion") or "")
        icon = _icon(portraits.get(champion, ""), hero=True)
        self.portrait.setVisible(not icon.isNull())
        self.portrait.setPixmap(icon)
        self.title.setText(f"{champion}  ·  {name}" if champion else name)
        self.title.setToolTip(self.title.text())
        self.expand.setVisible(bool(games and key and hasattr(self.panel.controller, "opponent_matches")))
        status = entry.get("status") or ""
        self.status.setVisible(bool(games))
        self.status.setText(status)
        if games:
            result = f"{games} 场  {entry.get('wins', 0)}胜 {entry.get('losses', 0)}负"
            rate, kda = entry.get("win_rate"), entry.get("kda")
            if rate is not None:
                result += "  " + _rate(rate)
            if kda is not None:
                result += f"   KDA {kda:.1f}"
            self.detail.setText(result)
            if not self.history.isHidden():
                self._show_history()
        else:
            self.detail.setText(status or ("未返回战绩" if games == 0 else
                                "点击查询" if known else "身份未公开"))
        self.status.setToolTip(entry.get("details") or self.status.text())
        self.detail.setToolTip(entry.get("details") or self.detail.text())
        self.query.setEnabled(known)
        self.query.setText("更新" if games else "查询")


class EquipmentPanel(_PanelFrame):
    """Draggable panel, positioned and excluded from OCR in physical pixels."""
    MIN_SIDE_WIDTH = 206
    def __init__(self, controller):
        super().__init__()
        self.controller = controller
        self.expanded = True
        self._compact_for_cards = False
        self._keep_open = False
        self.target_hwnd = 0
        self._target = self._drag = None
        self._anchor = getattr(controller, "overlay_anchor", None)
        self._preview = False
        self._picker_focused = False
        self._signature = self._session = None
        self._recent = []
        self._snapshot = {}
        self.selected_ids = set()
        self.setObjectName("haidouOverlay")
        self.setWindowTitle("海斗助手 · 局内建议")
        self.setWindowIcon(app_icon())
        self.setWindowFlags(TOOL_FLAGS | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        # The game retains keyboard focus while a player hovers the HUD.
        self.setAttribute(Qt.WA_AlwaysShowToolTips)
        self.setFocusPolicy(Qt.NoFocus)
        self.setStyleSheet(PANEL_STYLE)
        self.setFixedWidth(304)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(7)
        self.head = QWidget()
        self.head.setCursor(Qt.OpenHandCursor)
        self.head.setToolTip("拖动可调整位置")
        self.head.installEventFilter(self)
        head = QHBoxLayout(self.head)
        head.setContentsMargins(0, 0, 0, 0)
        self.portrait = _label()
        self.portrait.setFixedSize(29, 29)
        self.portrait.setScaledContents(True)
        head.addWidget(self.portrait)
        self.hero = _label("等待英雄", "hero", flexible=True)
        head.addWidget(self.hero, 1)
        self.gold = _label("", "coin")
        head.addWidget(self.gold)
        for label in (self.gold, self.portrait, self.hero):
            label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.reset_pos_button = _button("归位", self._reset_position)
        self.reset_pos_button.setFixedWidth(40)
        self.reset_pos_button.setToolTip("恢复右侧自适应位置")
        self.reset_pos_button.setVisible(self._anchor is not None)
        head.addWidget(self.reset_pos_button)
        self.toggle_button = _button("−", self.toggle, "toggle")
        self.toggle_button.setFixedWidth(27)
        self.toggle_button.setToolTip("收起 / 展开建议")
        head.addWidget(self.toggle_button)
        self.close_preview = _button("×", self.close, "toggle")
        self.close_preview.setFixedWidth(24)
        self.close_preview.setToolTip("关闭预览")
        self.close_preview.hide()
        head.addWidget(self.close_preview)
        outer.addWidget(self.head)

        self.body = QWidget()
        body = QVBoxLayout(self.body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(6)
        tabs = QHBoxLayout()
        tabs.setSpacing(5)
        self.build_tab = _button("出装", lambda: self._set_page(False))
        self.opponent_tab = _button("对手", lambda: self._set_page(True))
        self.add_button = _button("全库补录", lambda: self.open_picker())
        self.add_button.setToolTip("仅在识别有误或漏掉整轮时使用")
        for btn in (self.build_tab, self.opponent_tab):
            btn.setCheckable(True)
            tabs.addWidget(btn, 1)
        self.build_tab.setChecked(True)
        tabs.addWidget(self.add_button, 1)
        body.addLayout(tabs)
        self.enemy_profile_label = _label("", "dim", flexible=True)
        self.enemy_profile_label.hide()
        body.addWidget(self.enemy_profile_label)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFocusPolicy(Qt.NoFocus)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.content = QWidget()
        self.scroll.setWidget(self.content)
        self.content.setAutoFillBackground(False)
        pages = QVBoxLayout(self.content)
        pages.setContentsMargins(0, 0, 0, 0)
        pages.setSpacing(0)
        self.build = QWidget()
        build = QVBoxLayout(self.build)
        build.setContentsMargins(0, 0, 0, 0)
        build.setSpacing(5)
        selected_head = QHBoxLayout()
        self.selected = _label("", "dim", flexible=True)
        selected_head.addWidget(self.selected, 1)
        self.extra_button = _button("＋ 额外强化", lambda: self.open_picker(extra=True), "extra", height=22)
        self.extra_button.setToolTip("记录 K/DA 等额外获得的强化，保留本轮候选")
        selected_head.addWidget(self.extra_button)
        build.addLayout(selected_head)
        self.selected_grid = QGridLayout()
        self.selected_grid.setSpacing(4)
        self.selected_buttons = []
        build.addLayout(self.selected_grid)
        self.roll_button = _button("", self._record_roll, "roll", height=25)
        self.roll_button.hide()
        build.addWidget(self.roll_button)
        self.offer_heading = _label("", "hint")
        build.addWidget(self.offer_heading)
        self.offer_buttons = []
        for i in range(4):
            button = _button("", lambda _, n=i: self._quick_pick(n), height=29)
            button.pressed.connect(lambda b=button: b.setProperty("pressedOffer", b.property("offerId")))
            button.setProperty("slotButton", True)
            button.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            self.offer_buttons.append(button)
            build.addWidget(button)
        self.equipment_heading = _label("下一件", "dim")
        build.addWidget(self.equipment_heading)
        self.choose_hero = _button("手动选择当前英雄", lambda: self.open_picker(True))
        build.addWidget(self.choose_hero)
        self.rows = [_ItemRow(i) for i in range(4)]
        self.equipment = [row.name for row in self.rows]
        self.component = _label("", "hint", flexible=True)
        self.alternatives = _label("备选装备", "dim")
        for i, row in enumerate(self.rows):
            build.addWidget(row)
            if i == 0:
                build.addWidget(self.component)
                build.addWidget(self.alternatives)
        pages.addWidget(self.build)
        self.opponents = QWidget()
        opp = QVBoxLayout(self.opponents)
        opp.setContentsMargins(0, 4, 0, 4)
        opp.setSpacing(4)
        self.opponent_help = _label("", "dim")
        opp.addWidget(self.opponent_help)
        self.opponent_rows = []
        self.opponents.hide()
        pages.addWidget(self.opponents)
        body.addWidget(self.scroll)
        self.notice = _label("", "hint")
        self.notice.setWordWrap(True)
        self.notice.hide()
        body.addWidget(self.notice)
        outer.addWidget(self.body)
        self.picker = _Picker(self)
        if hasattr(controller, "toggle_hud"):
            controller.toggle_hud.connect(self.toggle)
        if hasattr(controller, "history_cleared"):
            controller.history_cleared.connect(self._clear_history)

    def _set_page(self, opponents):
        self.build_tab.setChecked(not opponents)
        self.opponent_tab.setChecked(opponents)
        self.build.setVisible(not opponents)
        self.opponents.setVisible(opponents)
        self.notice.hide()
        self.scroll.verticalScrollBar().setValue(0)
        self._reposition()

    def _quick_pick(self, index):
        button = self.offer_buttons[index]
        self.record(button.property("augmentId"), "confirm_augment", button.property("pressedOffer"), index)

    def record(self, key, action, offer_id=None, index=None, *, granted_by=None):
        if not key:
            return
        try:
            # A click can arrive just after a client/hero change but before the
            # next 250 ms overlay refresh. Never carry this pick into a new game.
            snapshot = self.controller.snapshot()
            if self._session != self._session_key(snapshot):
                self.update_from(snapshot)
                return
            if action == "add_extra_augment":
                self.controller.add_extra_augment(str(key), granted_by)
            elif offer_id is not None:
                self.controller.confirm_augment(str(key), offer_id, index)
            else:
                getattr(self.controller, action)(str(key))
            self.notice.hide()
            self.update_from(self.controller.snapshot())
            if action != "query_opponent":
                self._set_page(False)
        except ValueError as exc:
            self.update_from(self.controller.snapshot())
            self.notice.setText(str(exc))
            self.notice.show()
            self._reposition()
        except Exception:
            self.notice.setText("操作未完成，请稍后重试")
            self.notice.show()
            self._reposition()

    def toggle(self):
        if self._compact_for_cards:
            self._keep_open = True
            self._compact_for_cards = False
        else:
            self.expanded = not self.expanded
        self.body.setVisible(self.expanded)
        self.gold.setVisible(self.expanded)
        self.toggle_button.setText("−" if self.expanded else "+")
        self._reposition()

    def _record_roll(self):
        if parent := pending_transmute(self._snapshot["context"]):
            self.open_picker(extra=True, granted_by=parent)

    def open_picker(self, hero=False, *, extra=False, granted_by=None):
        if not self.isVisible() or self._target is None:
            return
        self.picker.configure(self._snapshot, hero, extra=extra, granted_by=granted_by)
        self._picker_focused = False
        self.body.hide()
        if self._native:
            win.add_companion(int(self.picker.winId()))
        self._reposition(picking=True)
        self.picker.raise_()
        if self._native:
            handle = int(self.picker.winId())
            win.give_focus(handle)
            if win.foreground_window() != handle:
                self.picker.tip.setText("请先点入搜索框再输入，也可直接点选列表")
                self.picker.search.clearFocus()
                return
            self._picker_focused = True
        else:
            self.picker.activateWindow()
        self.picker.search.setFocus()

    @property
    def _native(self):
        return _native_available() and not self._preview

    def owns_picker(self, hwnd):
        return bool(self._native and hwnd and hwnd == self.target_hwnd and self.picker.isVisible()
                    and win.foreground_window() == int(self.picker.winId()))

    def close_picker(self, restore_focus=False):
        if not self.picker.isVisible():
            return
        if restore_focus and self.owns_picker(self.target_hwnd):
            win.give_focus(self.target_hwnd)
        self.picker.hide()
        self._picker_focused = False
        self.body.setVisible(self.expanded)
        self._reposition()

    @staticmethod
    def _session_key(snapshot):
        context = snapshot.get("context") or {}
        return context.get("session_id"), context.get("champion_id")

    def update_from(self, snapshot):
        self._snapshot = snapshot
        session = self._session_key(snapshot)
        if session != self._session:
            self.close_picker()
            self._recent = []
            self._signature = None
            self._session = session
            self.notice.hide()
            self._set_page(False)
        context = snapshot.get("context") or {}
        selected = snapshot.get("selected") or [{"id": key, "name": str(key)} for key in context.get("confirmed_augments", [])]
        slots = (snapshot.get("evaluation") or {}).get("slots") or []
        group = context.get("last_offer") or {}
        current = []
        for slot in slots[:4]:
            key = str(slot.get("id") or slot.get("augment_id") or "") if slot else ""
            row = slot or {}
            current.append((key, str(row.get("name") or key), row.get("verdict") == "best",
                            row.get("grade"), row.get("context_hint"), row.get("refresh_recommended")))
        if current or "last_offer" in context:
            self._recent = current
        hero_id = str(context.get("champion_id") or "")
        hero = next((h.get("name") for h in snapshot.get("heroes", []) if str(h.get("id")) == hero_id), hero_id)
        items = (snapshot.get("equipment") or [])[:4]
        opponents = snapshot.get("opponents") or []
        summary = (snapshot.get("enemy_profile") or {}).get("summary", "")
        gold = context.get("gold")
        signature = json.dumps([hero, context.get("band"), int(gold) if gold is not None else None,
                                current, group, bool(context.get("offer")), selected,
                                context.get("extra_augments"), items, opponents, summary, snapshot.get("preview"),
                                snapshot.get("hotkeys_enabled"), snapshot.get("hotkeys_unavailable")], default=str)
        if signature == self._signature:
            return
        self._signature = signature
        self.hero.setText(hero or "等待英雄")
        pixmap = _icon(hero_id, hero=True)
        self.portrait.setPixmap(pixmap if not pixmap.isNull() else app_icon().pixmap(32, 32))
        self.gold.setText(f"{_number(gold)} 金" if gold is not None else "")
        self.enemy_profile_label.compact_text = summary.replace("敌方阵容：", "敌方：", 1)
        self.enemy_profile_label.setText(summary)
        self.enemy_profile_label.setToolTip(summary)
        self.enemy_profile_label.setVisible(bool(summary))
        self._update_augments(selected, bool(context.get("offer", current)), group)
        self.choose_hero.setVisible(not hero_id)
        self.equipment_heading.setText("下一件" if items else "暂无可补装备" if hero_id else "等待识别英雄")
        self.alternatives.setVisible(len(items) > 1)
        for i, row in enumerate(self.rows):
            row.setVisible(i < len(items))
            if i < len(items):
                row.display(items[i], i)
        hint = items[0].get("component_hint") if items else ""
        self.component.setText(hint or "")
        self.component.setToolTip(hint or "")
        self.component.setVisible(bool(hint))
        self._update_opponents(opponents)
        self._reposition()

    def _description(self, aid):
        return augment_description(getattr(self.controller, "catalog", None), aid) if aid else ""

    def _update_augments(self, selected, current, group):
        self.selected_ids = {str(a.get("id")) for a in selected}
        self.selected.setText(f"已选 {len(selected)} · 点名称撤回" if selected else "尚未记录海克斯")
        state = self._snapshot.get("context") or {}
        extras = state.get("extra_augments", {})
        parent = pending_transmute(state)
        self.roll_button.setVisible(bool(parent))
        if parent:
            rarity, total = TRANSMUTES[parent]
            kind = RARITY[rarity][0] if rarity else f"混沌 {list(extras.values()).count(parent) + 1}/{total}"
            self.roll_button.setText(f"＋ 记录质变结果 · {kind}")
        while len(self.selected_buttons) < len(selected):
            button = _button("", self._undo, "selected", height=24)
            button.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            i = len(self.selected_buttons)
            self.selected_grid.addWidget(button, i // 2, i % 2)
            self.selected_buttons.append(button)
        for i, button in enumerate(self.selected_buttons):
            button.setVisible(i < len(selected))
            if i < len(selected):
                name = str(selected[i].get("name") or selected[i]["id"])
                aid = str(selected[i]["id"])
                button.setProperty("augmentId", aid)
                role = "bonus" if aid in extras else "selected"
                if role != button.objectName():
                    button.setObjectName(role)
                    button.style().unpolish(button)
                    button.style().polish(button)
                button.setText(("＋" if aid in extras else "") + name + "  ×")
                tip = f"撤回记录「{name}」"
                if aid in extras.values():
                    tip += "及其质变结果"
                button.setToolTip("\n".join(filter(None, (self._description(aid), tip))))
        has_pick = group.get("choice") if group else any(key in self.selected_ids for key, *_ in self._recent)
        show = bool(self._recent and not has_pick)
        mode = "四选一" if len(self._recent) == 4 else "三选一"
        self.offer_heading.setText(("本轮" if current else "最近一轮") + mode + "  ·  点你选的那张")
        self.offer_heading.setVisible(show)
        self.add_button.setText("识别有误？" if show else "全库补录")
        hotkeys = self._snapshot.get("hotkeys_enabled", False)
        unavailable = self._snapshot.get("hotkeys_unavailable", ())
        for i, button in enumerate(self.offer_buttons):
            key, name, best, grade, reason, refresh = (self._recent[i] if i < len(self._recent)
                                                      else ("", "", False, None, None, False))
            button.setVisible(show and i < len(self._recent))
            button.setProperty("augmentId", key)
            button.setProperty("offerId", group.get("id"))
            button.setEnabled(show and bool(key) and key not in self.selected_ids)
            role = "topPick" if best else ""
            if role != button.objectName():
                button.setObjectName(role)
                button.style().unpolish(button)
                button.style().polish(button)
            label = name if key else ("识别中…" if current else "未识别，点「识别有误？」补录")
            mark = "★ 保底" if best and refresh else "★" if best else ""
            badge = "  ".join(filter(None, (mark, grade)))
            number = str(i + 1)
            prefix = f"[Alt+{number}]" if hotkeys and number not in unavailable else number
            button.setText("已记录：" + name if key in self.selected_ids else
                           "  ".join(filter(None, (prefix, badge, label))))
            tip = f"记录第 {i + 1} 张「{name}」，不操作游戏" if key else "此卡位尚未识别"
            button.setToolTip("\n".join(filter(None, (self._description(key), reason, tip))))

    def _undo(self):
        self.record(self.sender().property("augmentId"), "remove_augment")

    def _clear_history(self):
        # The HUD may be hidden with its refresh timer stopped on disconnect.
        self._snapshot = {"context": {}}
        self._signature = None
        self._update_opponents([])

    def _update_opponents(self, opponents):
        self.opponent_help.setText("对手 · 近期战绩" if opponents else "等待客户端公开对手名单")
        preview = self._snapshot.get("preview")
        if preview:
            self.opponent_help.setText("预览模式不读取或缓存对手历史战绩")
        portraits = {h.get("name"): str(h.get("id")) for h in self._snapshot.get("heroes", [])} if opponents else {}
        while len(self.opponent_rows) < len(opponents):
            row = _OpponentRow(self)
            self.opponents.layout().addWidget(row)
            self.opponent_rows.append(row)
        for i, row in enumerate(self.opponent_rows):
            row.setVisible(i < len(opponents))
            if i < len(opponents):
                row.display(opponents[i], portraits)
                row.query.setVisible(not preview)
            else:
                row.clear()

    def _reposition(self, picking=None):
        if self._target and self.isVisible():
            self.place(self._target, self.target_hwnd, self._preview, picking=picking)

    def _save_anchor(self):
        if not self._preview and hasattr(self.controller, "set_overlay_anchor"):
            self.controller.set_overlay_anchor(self._anchor)

    def _reset_position(self):
        self._anchor = self._drag = None
        self.reset_pos_button.hide()
        self._save_anchor()
        self._reposition()

    def eventFilter(self, obj, event):
        if obj is self.head and self._target:
            if event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
                self._drag = event.position().toPoint() + self.head.pos()
                return True
            if event.type() == QEvent.MouseMove and self._drag and event.buttons() & Qt.LeftButton:
                scale = 1 if self._preview else self.devicePixelRatioF() or 1
                point = event.globalPosition()
                x, y = win.cursor_pos() if self._native else (point.x() * scale, point.y() * scale)
                r = self._target
                left = (x - self._drag.x() * scale - r.left) / r.width
                top = (y - self._drag.y() * scale - r.top) / r.height
                self._anchor = (min(1.0, max(0.0, left)), min(1.0, max(0.0, top)))
                self._reposition()
                return True
            if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton and self._drag is not None:
                self._drag = None
                if self._anchor is not None:
                    self._save_anchor()
                return True
        return super().eventFilter(obj, event)

    def place(self, rect, hwnd=0, preview=False, *, picking=None):
        # A preview stays entirely in Qt's logical desktop coordinates. In
        # particular, a secondary monitor's origin must not be scaled by DPR.
        if preview and isinstance(rect, QRect):
            rect = win.Rect(*rect.getRect())
        if preview != self._preview:
            self._drag = None
            self._anchor = None if preview else getattr(self.controller, "overlay_anchor", None)
        self._target, self.target_hwnd, self._preview = rect, hwnd, preview
        self.close_preview.setVisible(preview)
        self.reset_pos_button.setVisible(self._anchor is not None)
        if picking is None:
            picking = self.picker.isVisible()
        # Coordinates from the game are physical. Qt widget sizes are logical.
        # A move between monitors may update the device ratio synchronously.
        for _ in range(2):
            scale = 1.0 if preview else self.devicePixelRatioF() or 1.0
            margin = max(3, round(min(rect.width, rect.height) * .014))
            avail_w = int((rect.width - margin * 2) / scale)
            avail_h = int((rect.height - margin * 2) / scale)
            count = len(self._snapshot.get("context", {}).get("offer") or [])
            beside = not preview and count in (3, 4) and not self._anchor
            if not beside:
                self._keep_open = False
            available = (free_side_width(rect, count) - margin) / scale if beside else avail_w
            # On narrow screens, leave only a reversible header above the
            # cards. Restore the normal shop and the last group on dismissal.
            compact = self.expanded and available < self.MIN_SIDE_WIDTH and not (picking or self._keep_open)
            if compact != self._compact_for_cards:
                self._compact_for_cards = compact
                self.body.setVisible(self.expanded and not compact and not picking)
                self.gold.setVisible(self.expanded and not compact)
                self.toggle_button.setText("−" if self.expanded and not compact else "+")
            expanded = self.expanded and not compact
            collapsed_width = (185 if preview else 159) + (46 if self._anchor is not None else 0)
            width = min(304 if expanded else collapsed_width, avail_w)
            if beside and available >= self.MIN_SIDE_WIDTH and not picking:
                width = min(width, int(available))
            self.setFixedWidth(max(130, width))
            page = self.opponents if self.opponent_tab.isChecked() else self.build
            page.layout().activate()
            hint_height = 0 if self.enemy_profile_label.isHidden() else (
                self.enemy_profile_label.sizeHint().height() + self.body.layout().spacing())
            self.scroll.setFixedHeight(min(max(40, avail_h - 116 - hint_height), page.sizeHint().height()))
            self.body.layout().activate()
            self.layout().activate()
            self.resize(self.width(), self.sizeHint().height())
            if picking:
                self.picker.setFixedSize(self.width(), min(392, max(180, avail_h)))
            surface = self.picker if picking else self
            w, h = round(surface.width() * scale), round(surface.height() * scale)
            x = rect.right - w - margin
            y = rect.top + (margin if beside and not expanded else max(margin, round(.057 * rect.height)))
            if self._anchor:
                x = rect.left + round(rect.width * self._anchor[0])
                y = rect.top + round(rect.height * self._anchor[1])
            x = max(rect.left + margin, min(x, rect.right - w - margin))
            y = max(rect.top + margin, min(y, rect.bottom - h - margin))
            target = win.Rect(x, y, w, h)
            for widget in ([self, self.picker] if picking else [self]):
                bounds = win.Rect(x, y, round(widget.width() * scale), round(widget.height() * scale))
                if self._native:
                    handle = int(widget.winId())
                    if not widget.isVisible():
                        win.add_companion(handle)
                        win.set_no_activate(handle, widget is self)
                        win.set_window_rect(handle, bounds)
                        widget.show()
                    if win.window_rect(handle) != bounds:
                        win.set_window_rect(handle, bounds)
                else:
                    widget.move(round(x / scale), round(y / scale))
                    if not widget.isVisible():
                        widget.show()
            if preview or self.devicePixelRatioF() == scale:
                break
        if not self._preview:
            actual = win.window_rect(int(surface.winId())) if self._native else None
            win.set_drawn(DRAW_KEY, [actual or target])

    def hideEvent(self, event):
        self._drag = None
        self.picker.hide()
        self.body.setVisible(self.expanded and not self._compact_for_cards)
        if not self._preview:
            win.set_drawn(DRAW_KEY, [])
        super().hideEvent(event)

    def closeEvent(self, event):
        self._clear_history()
        self.picker.close()
        if not self._preview:
            win.set_drawn(DRAW_KEY, [])
        super().closeEvent(event)


class GameOverlay(QObject):
    """Owns only the reusable drawing layers and the personal equipment panel."""
    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.engine = controller.engine
        self.badges = AboveCardBadges()
        self.badges.icons = getattr(self.engine, "icons", None)
        self.champ = ChampSelectLayer()
        self.panel = EquipmentPanel(controller)
        self._closed = False
        self._last_error = None
        self._panel_key = None
        if hasattr(controller, "changed"):
            controller.changed.connect(self._invalidate_panel)
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self._tick)
        if _native_available():
            win.watch_foreground()
        self.timer.start()

    def _invalidate_panel(self):
        # Account and opponent history can change outside the game session.
        self._panel_key = None

    def set_active(self, active):
        if self._closed or self.timer.isActive() == active:
            return
        if active:
            self._invalidate_panel()
            self.timer.start()
        else:
            self.timer.stop()
            self._hide()

    def _hide(self):
        self.badges.hide()
        self.champ.hide()
        self.panel.hide()

    def _tick(self):
        if self._closed:
            return
        if not self.engine.observing:
            self._hide()
            return
        try:
            game = win.find_game_window()
            grect = win.client_rect(game) if game else None
            active_game = grect if grect and (self.panel.owns_picker(game) or win.is_foreground(game)) else None
            client = win.find_client_window() if not grect else 0
            crect = win.client_rect(client) if client else None
            active_client = crect if crect and (self.panel.owns_picker(client) or win.is_foreground(client)) else None
            if not active_game and not active_client:
                self._hide()
                return
            if self.panel.picker.isVisible() and self.panel._native:
                if self.panel.owns_picker(game or client):
                    self.panel._picker_focused = True
                elif self.panel._picker_focused:
                    self.panel.close_picker()
            engine_snapshot = self.engine.snapshot()
            self.badges.update_from(engine_snapshot, active_game, game or 0)
            self.champ.update_from(engine_snapshot, active_client, client or 0)
            # Champion selection already has card/bench ratings. The shop HUD
            # obscures the rightmost card in smaller client windows.
            if active_game is None:
                self.panel.hide()
                return
            key = engine_snapshot.get("state_key")
            if key is None or key != self._panel_key or not self.panel.isVisible():
                self.panel.update_from(self.controller.snapshot())
                self._panel_key = key
            # Foreground, DPI and game coordinates can change independently.
            self.panel.place(active_game, game)
            self._last_error = None
        except Exception as exc:
            self._hide()
            error = type(exc).__name__ + ": " + str(exc)
            if error != self._last_error:
                log.exception("局内提示暂时不可用")
                self.controller.message.emit("局内提示暂时不可用，可继续在主界面查看建议。")
            self._last_error = error

    def preview(self, rect, snapshot=None, engine_snapshot=None):
        """Explicit test/manual preview, independent of a real game window."""
        self.timer.stop()
        self._hide()
        self.panel.update_from(snapshot if snapshot is not None else self.controller.snapshot())
        self.panel.place(rect, preview=True)
        if engine_snapshot is not None:
            self.badges.update_from(engine_snapshot, rect)
            self.champ.update_from(engine_snapshot, rect)
        return self.panel

    def end_preview(self):
        self._hide()
        if not self._closed:
            self.timer.start()

    def close(self):
        if self._closed:
            return
        self._closed = True
        self.timer.stop()
        for widget in (self.badges, self.champ, self.panel):
            widget.close()
