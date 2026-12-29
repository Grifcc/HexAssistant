"""The private Haidou desktop workspace. All IO is delegated to Controller."""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal, QUrl, QByteArray, QBuffer, QIODevice
from PySide6.QtGui import QDesktopServices
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QCompleter, QFileDialog,
    QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QPushButton, QScrollArea, QSizePolicy,
    QSpinBox, QSplitter, QStackedWidget, QTableWidget, QTableWidgetItem,
    QTextBrowser, QVBoxLayout, QWidget, QHeaderView, QCheckBox,
)

from .context import pending_transmute
from .recommendation import FIRST_GOLD_TICK, PASSIVE_GOLD_PER_SECOND

BG = "#0b1220"
SURFACE = "#111d30"
TEXT = "#e4edf8"
MUTED = "#91a4bd"

STYLE = """
QMainWindow#haidouMain { background: #0b1220; }
QMainWindow#haidouMain QWidget { font-family: 'Microsoft YaHei UI', 'Segoe UI'; font-size: 13px; color: #e4edf8; }
QMainWindow#haidouMain QLabel { background: transparent; }
QMainWindow#haidouMain QLabel[muted='true'] { color: #91a4bd; }
QMainWindow#haidouMain QFrame#sidebar { background: #0e1829; border-right: 1px solid #24334a; }
QMainWindow#haidouMain QFrame#card { background: #111d30; border: 1px solid #26364d; border-radius: 12px; }
QMainWindow#haidouMain QFrame#offerCard { background: #142137; border: 1px solid #2c405a; border-radius: 12px; }
QMainWindow#haidouMain QLabel#title { font-size: 24px; font-weight: 700; }
QMainWindow#haidouMain QLabel#accountName { font-size: 15px; font-weight: 600; }
QMainWindow#haidouMain QLabel#connected { color: #74e5ce; font-weight: 600; }
QMainWindow#haidouMain QLabel#estimate { font-size: 40px; font-weight: 700; color: #7ef0d9; }
QMainWindow#haidouMain QCheckBox { spacing: 8px; }
QMainWindow#haidouMain QLabel#sectionTitle { font-size: 16px; font-weight: 600; }
QMainWindow#haidouMain QLabel#brand { font-size: 21px; font-weight: 700; letter-spacing: 2px; }
QMainWindow#haidouMain QLabel#score { font-size: 29px; font-weight: 700; color: #63e5ce; }
QMainWindow#haidouMain QLabel#eyebrow { font-size: 11px; color: #63e5ce; letter-spacing: 2px; }
QMainWindow#haidouMain QLabel#banner { background: #142c34; color: #a9e8dc; border: 1px solid #24514f; border-radius: 8px; padding: 10px 14px; }
QMainWindow#haidouMain QLabel#ruleNotice { color: #f4cb78; }
QMainWindow#haidouMain QLabel#toast { background: #13243b; color: #c0dbf8; border-top: 1px solid #253b58; padding: 9px 18px; }
QMainWindow#haidouMain QListWidget#navigation { background: transparent; border: none; outline: none; }
QMainWindow#haidouMain QListWidget#navigation::item { height: 46px; border-radius: 8px; padding-left: 16px; margin: 4px 10px; color: #9daec5; }
QMainWindow#haidouMain QListWidget#navigation::item:selected { background: #183b42; color: #78f0d9; font-weight: 600; }
QMainWindow#haidouMain QListWidget#navigation::item:hover { background: #1b2b42; }
QMainWindow#haidouMain QPushButton { border: 1px solid #33485f; border-radius: 7px; background: #1b2b41; padding: 7px 13px; min-height: 20px; }
QMainWindow#haidouMain QPushButton:hover { border-color: #61c7bb; background: #253e51; }
QMainWindow#haidouMain QPushButton:pressed { background: #224e54; }
QMainWindow#haidouMain QPushButton:disabled { color: #63748a; background: #182438; border-color: #25354b; }
QMainWindow#haidouMain QPushButton[primary='true'] { background: #63e5ce; color: #09251f; border: 1px solid #63e5ce; font-weight: 600; }
QMainWindow#haidouMain QPushButton[primary='true']:hover { background: #8cf4df; }
QMainWindow#haidouMain QPushButton[primary='true']:disabled { color: #8195ab; background: #1b3043; border-color: #273950; }
QMainWindow#haidouMain QPushButton:checked { background: #183b42; color: #78f0d9; border-color: #367c76; font-weight: 600; }
QMainWindow#haidouMain QPushButton[chip='true'] { background: #1d4149; color: #b3f0e5; border-color: #37636a; }
QMainWindow#haidouMain QLineEdit, QMainWindow#haidouMain QComboBox, QMainWindow#haidouMain QSpinBox { background: #0d192a; border: 1px solid #30445c; border-radius: 6px; padding: 6px 9px; min-height: 22px; selection-background-color: #286b70; }
QMainWindow#haidouMain QLineEdit:focus, QMainWindow#haidouMain QComboBox:focus, QMainWindow#haidouMain QSpinBox:focus { border-color: #63e5ce; }
QMainWindow#haidouMain QComboBox QAbstractItemView { background: #15243a; color: #e4edf8; selection-background-color: #24535a; border: 1px solid #36526b; min-width: 160px; }
QMainWindow#haidouMain QComboBox::drop-down { width: 22px; border: none; }
QMainWindow#haidouMain QTableWidget { background: #101b2c; alternate-background-color: #132238; border: 1px solid #26384f; border-radius: 8px; gridline-color: #21334b; selection-background-color: #234854; selection-color: #e9fff9; outline: none; }
QMainWindow#haidouMain QTableWidget::item { padding: 6px; border: none; }
QMainWindow#haidouMain QHeaderView::section { background: #182a40; color: #9eb7cf; border: none; border-bottom: 1px solid #30455c; padding: 10px 8px; font-weight: 600; }
QMainWindow#haidouMain QTableCornerButton::section { background: #182a40; border: none; }
QMainWindow#haidouMain QScrollArea, QMainWindow#haidouMain QStackedWidget { border: none; background: transparent; }
QMainWindow#haidouMain QWidget#scrollContent, QMainWindow#haidouMain QWidget#scrollViewport { background: #0b1220; }
QMainWindow#haidouMain QWidget#selectedHolder, QMainWindow#haidouMain QWidget#chipViewport { background: #111d30; }
QMainWindow#haidouMain QTextBrowser { background: #0e192a; border: 1px solid #2b3c53; border-radius: 8px; padding: 12px; }
QMainWindow#haidouMain QScrollBar:vertical { background: #111d30; width: 9px; margin: 0; }
QMainWindow#haidouMain QScrollBar::handle:vertical { background: #34536b; border-radius: 4px; min-height: 24px; }
QMainWindow#haidouMain QScrollBar::add-line:vertical, QMainWindow#haidouMain QScrollBar::sub-line:vertical { height: 0; }
QMainWindow#haidouMain QSplitter::handle { background: #24364c; height: 5px; width: 5px; }
QToolTip { background: #182c42; color: #e4edf8; border: 1px solid #3c5a70; padding: 6px; }
"""


def app_icon() -> QIcon:
    return QIcon(str(Path(__file__).with_name("haidou.ico")))


def _label(text: str = "", *, muted=False, name="", wrap=False) -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(wrap)
    if muted:
        label.setProperty("muted", True)
    if name:
        label.setObjectName(name)
    return label


def _button(text: str, callback, *, primary=False) -> QPushButton:
    b = QPushButton(text)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if primary:
        b.setProperty("primary", True)
    b.clicked.connect(callback)
    return b


def _card(title="", note="") -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(18, 16, 18, 16)
    layout.setSpacing(12)
    if title:
        layout.addWidget(_label(title, name="sectionTitle"))
    if note:
        layout.addWidget(_label(note, muted=True, wrap=True))
    return frame, layout


def _combo() -> QComboBox:
    c = QComboBox()
    c.setEditable(True)
    c.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    c.setMaxVisibleItems(12)
    c.completer().setFilterMode(Qt.MatchFlag.MatchContains)
    c.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
    c.completer().setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    c.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return c


def _key(combo: QComboBox) -> str:
    if combo.isEditable() and combo.currentText() != combo.itemText(combo.currentIndex()):
        i = combo.findText(combo.currentText(), Qt.MatchFlag.MatchExactly)
        return str(combo.itemData(i) or "") if i >= 0 else ""
    return str(combo.currentData() or "")


def _rate(value) -> str:
    try:
        n = float(value)
        return f"{n * 100:.1f}%" if 0 <= n <= 1 else "—"
    except (ValueError, TypeError):
        return "—"


def _number(value) -> str:
    try:
        return f"{int(value):,}"
    except (ValueError, TypeError, OverflowError):
        return "—"


def _local_date(iso):
    from datetime import datetime
    try:
        return datetime.fromisoformat(iso).astimezone().strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OSError, OverflowError):
        return "—"


def _result(value):
    return "胜利" if value is True else "失败" if value is False else "—"


def _account_line(account):
    region = account.get("region") or "本机"
    parts = ["国服" if region == "TENCENT" else region]
    if account.get("level"):
        parts.append(f"等级 {account['level']}")
    return "  ·  ".join(parts)

class SortItem(QTableWidgetItem):
    def __init__(self, text: str, value=None):
        super().__init__(text)
        self.sort_value = text if value is None else value

    def __lt__(self, other):
        if isinstance(other, SortItem):
            try:
                return self.sort_value < other.sort_value
            except TypeError:
                return str(self.sort_value) < str(other.sort_value)
        return super().__lt__(other)


class DataTable(QTableWidget):
    """Only repopulate when the actual rows change, preserving selection/sort."""
    def __init__(self, headers, parent=None):
        super().__init__(0, len(headers), parent)
        self.setHorizontalHeaderLabels(headers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(38)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.horizontalHeader().setStretchLastSection(True)
        self.setSortingEnabled(True)
        self._signature = None
        self.refresh_count = 0

    def populate(self, rows: list[dict], fields: list[tuple[str, Any]]):
        signature = json.dumps(rows, ensure_ascii=False, sort_keys=True, default=str)
        if signature == self._signature:
            return
        self._signature = signature
        self.refresh_count += 1
        selected = self.currentItem()
        selected_key = self.item(self.currentRow(), 0).data(Qt.ItemDataRole.UserRole) if selected else None
        sorting = self.isSortingEnabled()
        self.setSortingEnabled(False)
        self.setRowCount(len(rows))
        for r, row in enumerate(rows):
            key = row.get("id", row.get("key", str(r)))
            for c, (field, formatter) in enumerate(fields):
                value = row.get(field)
                shown = formatter(value) if formatter else str(value if value is not None else "—")
                item = SortItem(shown, value if isinstance(value, (int, float)) else shown)
                item.setData(Qt.ItemDataRole.UserRole, key)
                item.setData(Qt.ItemDataRole.UserRole + 1, row)
                if shown and shown != "—":
                    item.setToolTip(str(value) if field == "source" and value else shown)
                self.setItem(r, c, item)
        self.setSortingEnabled(sorting)
        if selected_key is not None:
            for r in range(self.rowCount()):
                if self.item(r, 0).data(Qt.ItemDataRole.UserRole) == selected_key:
                    self.selectRow(r)
                    break
            else:
                self.setCurrentCell(-1, -1)


class OfferCard(QFrame):
    confirm = Signal(str)
    edited = Signal()

    def __init__(self, index: int):
        super().__init__()
        self.setObjectName("offerCard")
        self.index = index
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(9)
        layout.addWidget(_label(f"候选 {index + 1:02d}", name="eyebrow"))
        self.selector = _combo()
        self.selector.setMinimumWidth(130)
        self.selector.setPlaceholderText("搜索海克斯")
        layout.addWidget(self.selector)
        self.score = _label("—", name="score")
        rating = QHBoxLayout()
        self.grade = _label("")
        self.grade.hide()
        rating.addWidget(self.grade)
        rating.addWidget(self.score)
        rating.addStretch()
        layout.addLayout(rating)
        self.verdict = _label("等待候选", muted=True)
        layout.addWidget(self.verdict)
        self.stats = _label("识别或手动选择后显示评分", muted=True, wrap=True)
        layout.addWidget(self.stats)
        self.reasons = _label("", wrap=True)
        self.reasons.setMinimumHeight(48)
        layout.addWidget(self.reasons)
        layout.addStretch()
        self.confirm_button = _button("确认已选", self._confirm)
        self.confirm_button.setEnabled(False)
        layout.addWidget(self.confirm_button)
        self.selector.editTextChanged.connect(self.edited)

    def _confirm(self):
        aid = _key(self.selector)
        if aid:
            self.confirm.emit(aid)

    def update_result(self, result: dict | None, selected: set[str], dirty: bool):
        aid = _key(self.selector)
        self.confirm_button.setEnabled(bool(aid) and aid not in selected)
        self.confirm_button.setText("已确认" if aid and aid in selected else "确认已选")
        if dirty:
            self.grade.hide()
            self.score.setText("—")
            self.score.setToolTip("")
            self.verdict.setText("待应用")
            self.stats.setText("点击「更新推荐」应用手动候选")
            self.reasons.setText("")
            self.reasons.setToolTip("")
            return
        result = result or {}
        grade = result.get("grade")
        self.grade.setVisible(bool(grade))
        if grade and self.grade.text() != grade:
            self.grade.setText(grade)
            self.grade.setStyleSheet(f"background: {result['grade_color']}; color: #091423; "
                                     "font-size: 16px; font-weight: 700; padding: 4px 9px; border-radius: 5px;")
        value = result.get("priority", result.get("score"))
        self.score.setText(f"{value:+.1f}" if isinstance(value, (int, float)) else "—")
        self.score.setToolTip("综合排序分，含联动和样本修正。原始胜率单独显示。")
        verdict = str(result.get("verdict") or "暂无评分")
        cue = {"best": "★ 本轮首选", "ok": "可选", "reroll": "可考虑刷新",
               "unknown": "未知", "nodata": "暂无可靠数据"}.get(verdict, verdict)
        if result.get("already_confirmed"):
            cue = "已记录"
        elif result.get("disabled_by_selection"):
            cue = "无法生效 · 建议刷新"
        elif verdict == "best" and result.get("refresh_recommended"):
            cue = "★ 本轮保底 · 可考虑刷新"
        elif result.get("sample_warning") or (verdict == "best" and not grade):
            cue = "暂选 · 仅供参考" if verdict == "best" else "样本偏少"
        self.verdict.setText(cue)
        self.stats.setText(f"胜率 {_rate(result.get('win'))}  ·  {_number(result.get('games'))} 人次")
        reasons = result.get("reasons") or []
        hints = result.get("rule_reasons") or []
        visible = hints[:2] + [s for s in reasons if s not in hints]
        self.reasons.setText("\n".join(str(x) for x in visible[:3]))
        self.reasons.setToolTip("\n".join(str(x) for x in reasons))


class MainWindow(QMainWindow):
    PAGE_INFO = [
        ("对局推荐", "把当前英雄、候选和已选强化放在一起看。"),
        ("战绩与对手", "选择战绩可查这局的对手。进入游戏后也可以查看本局名单。"),
        ("版本数据", "按英雄、海克斯和装备查阅已采集样本。"),
        ("隐藏分查询", "查看第三方预估海斗分，按账号和区服保存查分记录。"),
        ("连接与设置", "管理本机连接、屏幕识别和公开统计数据。"),
    ]

    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.setObjectName("haidouMain")
        self.setWindowTitle("海斗助手 · 个人研究版")
        self.setWindowIcon(app_icon())
        self.resize(1280, 850)
        self.setMinimumSize(1040, 690)
        self.setStyleSheet(STYLE)
        self._refreshing = False
        self._offers_dirty = False
        self._hero_signature = None
        self._augment_signature = None
        self._selected_signature = None
        self._last_offer = None
        self._last_snapshot: dict = {}
        self._history_signature = self._score_owner = None
        self._preview = None
        self._build()
        self.controller.changed.connect(self.refresh)
        self.controller.message.connect(self.show_message)
        if hasattr(controller, "score_read"):
            controller.score_read.connect(self._score_detected)
        self.refresh()

    def _invoke(self, method, *args):
        try:
            return getattr(self.controller, method)(*args)
        except Exception as exc:
            self.show_message(f"操作未完成：{exc}")
            return None

    def _build(self):
        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        body = QHBoxLayout()
        body.setSpacing(0)
        outer.addLayout(body, 1)
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(210)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(0, 26, 0, 20)
        logo = QLabel()
        logo.setPixmap(app_icon().pixmap(50, 50))
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        side.addWidget(logo)
        brand = _label("海斗助手", name="brand")
        brand.setAlignment(Qt.AlignmentFlag.AlignCenter)
        side.addWidget(brand)
        side.addSpacing(12)
        self.account_name = _label("客户端未连接", name="accountName")
        self.account_meta = _label("点击下方连接", muted=True)
        for label in (self.account_name, self.account_meta):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setMaximumWidth(208)
            side.addWidget(label)
        self.account_button = _button("连接客户端", self._account_action)
        side.addWidget(self.account_button, 0, Qt.AlignmentFlag.AlignHCenter)
        side.addSpacing(12)
        self.navigation = QListWidget()
        self.navigation.setObjectName("navigation")
        for name, _ in self.PAGE_INFO:
            self.navigation.addItem(name)
        self.navigation.setCurrentRow(0)
        side.addWidget(self.navigation)
        self.overlay_switch = _button("开启局内浮窗", self._toggle_observation, primary=True)
        self.overlay_switch.setFixedWidth(170)
        self.overlay_switch.setToolTip("仅识别游戏窗口，切到其他应用时自动隐藏浮窗")
        side.addWidget(self.overlay_switch, 0, Qt.AlignmentFlag.AlignHCenter)
        side.addSpacing(6)
        self.sidebar_status = _label("尚未连接游戏", muted=True, wrap=True)
        self.sidebar_status.setMaximumHeight(86)
        self.sidebar_status.setContentsMargins(20, 0, 20, 0)
        side.addWidget(self.sidebar_status)
        self.version_label = _label("自用研究版", muted=True)
        self.version_label.setContentsMargins(20, 10, 20, 0)
        side.addWidget(self.version_label)
        body.addWidget(sidebar)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(26, 25, 26, 18)
        content_layout.setSpacing(16)
        header = QHBoxLayout()
        title_layout = QVBoxLayout()
        self.page_title = _label(self.PAGE_INFO[0][0], name="title")
        self.page_subtitle = _label(self.PAGE_INFO[0][1], muted=True)
        title_layout.addWidget(self.page_title)
        title_layout.addWidget(self.page_subtitle)
        header.addLayout(title_layout, 1)
        self.data_label = _label("加载本地数据…", muted=True)
        self.data_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(self.data_label)
        content_layout.addLayout(header)
        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_match_page())
        self.pages.addWidget(self._build_history_page())
        self.pages.addWidget(self._build_stats_page())
        self.pages.addWidget(self._build_skill_page())
        self.pages.addWidget(self._build_settings_page())
        content_layout.addWidget(self.pages, 1)
        body.addWidget(content, 1)
        self.toast = _label("先用「预览浮窗」试选海克斯。进入游戏前点左侧「开启局内浮窗」。", name="toast", wrap=True)
        outer.addWidget(self.toast)
        self.navigation.currentRowChanged.connect(self._change_page)

    def _scroll_page(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.viewport().setObjectName("scrollViewport")
        inner = QWidget()
        inner.setObjectName("scrollContent")
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(16)
        scroll.setWidget(inner)
        return scroll, layout

    def _build_match_page(self):
        page, layout = self._scroll_page()
        top, top_layout = _card()
        row = QHBoxLayout()
        row.addWidget(_label("当前英雄"))
        self.hero_combo = _combo()
        self.hero_combo.setObjectName("heroCombo")
        self.hero_combo.setMinimumWidth(240)
        self.hero_combo.activated.connect(self._hero_changed)
        self.hero_combo.lineEdit().returnPressed.connect(self._hero_changed)
        row.addWidget(self.hero_combo, 1)
        row.addWidget(_label("参考分段"))
        self.band_combo = QComboBox()
        for name, value in [("全体样本", "all"), ("娱乐", "casual"), ("中分", "mid"), ("前 5%", "high")]:
            self.band_combo.addItem(name, value)
        self.band_combo.currentIndexChanged.connect(lambda _: self._set_band())
        row.addWidget(self.band_combo)
        row.addWidget(_button("预览浮窗", self._preview_overlay))
        row.addWidget(_button("新的一局", self._reset_session))
        top_layout.addLayout(row)
        self.session_label = _label("手动模式 · 可先选择英雄和候选海克斯", muted=True)
        top_layout.addWidget(self.session_label)
        self.rule_notice = _label(name="ruleNotice", wrap=True)
        self.rule_notice.hide()
        top_layout.addWidget(self.rule_notice)
        self.next_item = _label(name="banner", wrap=True)
        top_layout.addWidget(self.next_item)
        layout.addWidget(top)

        toolbar = QHBoxLayout()
        self.offer_title = _label("海克斯三选一", name="sectionTitle")
        toolbar.addWidget(self.offer_title)
        toolbar.addStretch()
        self.demo_button = _button("联动演示", self._toggle_demo)
        self.demo_button.setCheckable(True)
        toolbar.addWidget(self.demo_button)
        self.card_count = QComboBox()
        self.card_count.addItem("三张候选", 3)
        self.card_count.addItem("四张候选", 4)
        self.card_count.currentIndexChanged.connect(self._count_changed)
        toolbar.addWidget(self.card_count)
        toolbar.addWidget(_button("截图分析", self._choose_image))
        toolbar.addWidget(_button("更新推荐", self._apply_offer, primary=True))
        layout.addLayout(toolbar)
        from .badges import RatingPreview
        self.demo, demo_layout = _card()
        demo_options = QHBoxLayout()
        demo_options.addWidget(_label("卡上评级预览", name="sectionTitle"))
        self.demo_example = QComboBox()
        self.demo_example.addItem("安妮 · 法强联动", ("1", ["1097", "1136", "1044"], "1030"))
        self.demo_example.addItem("安妮 · 大招冲突", ("1", ["1088", "1045", "1388"], "1004"))
        self.demo_example.addItem("艾希 · 同档比较", ("22", ["2103", "3131", "1328"], "1047"))
        demo_options.addWidget(self.demo_example)
        self.demo_apply = QCheckBox()
        self.demo_apply.setChecked(True)
        demo_options.addWidget(self.demo_apply)
        demo_options.addStretch()
        demo_options.addWidget(_label("仅演示，不写入本局", muted=True))
        demo_layout.addLayout(demo_options)
        self.demo_cards = RatingPreview()
        demo_layout.addWidget(self.demo_cards)
        self.demo_example.currentIndexChanged.connect(self._refresh_demo)
        self.demo_apply.toggled.connect(self._refresh_demo)
        layout.addWidget(self.demo)
        self.demo.hide()
        self.cards = [OfferCard(i) for i in range(4)]
        card_layout = QHBoxLayout()
        card_layout.setSpacing(10)
        for card in self.cards:
            card.confirm_button.pressed.connect(lambda c=card: self._remember_offer(c))
            card.confirm.connect(lambda aid, i=card.index: self._confirm_card(i, aid))
            card.edited.connect(self._offer_edited)
            card_layout.addWidget(card, 1)
        self.cards[3].hide()
        layout.addLayout(card_layout)
        self.advice = _label("选择候选，或开启识别后等待游戏中的海克斯卡牌。", name="banner", wrap=True)
        layout.addWidget(self.advice)

        selected, selected_layout = _card("本局已确认海克斯", "点击标签可撤回。候选出现或消失不会自动视为已选择。")
        self.selected_holder = QWidget()
        self.selected_holder.setObjectName("selectedHolder")
        self.selected_layout = QHBoxLayout(self.selected_holder)
        self.selected_layout.setContentsMargins(0, 0, 0, 0)
        self.selected_layout.setSpacing(8)
        chip_scroll = QScrollArea()
        chip_scroll.setWidgetResizable(True)
        chip_scroll.viewport().setObjectName("chipViewport")
        chip_scroll.setFixedHeight(53)
        chip_scroll.setWidget(self.selected_holder)
        selected_layout.addWidget(chip_scroll)
        manual = QHBoxLayout()
        self.add_augment = _combo()
        manual.addWidget(self.add_augment, 1)
        manual.addWidget(_button("全库补录", self._manual_confirm))
        self.extra_button = _button("＋ 额外强化", self._manual_extra)
        self.extra_button.setToolTip("记录 K/DA 等额外获得的强化，保留本轮候选")
        manual.addWidget(self.extra_button)
        self.roll_button = _button("记录质变结果", lambda: self._manual_extra(roll=True))
        manual.addWidget(self.roll_button)
        selected_layout.addLayout(manual)
        layout.addWidget(selected)

        equip, equip_layout = _card("装备建议", "区分统计参考与机制规则；联动优先级不等于真实条件胜率。")
        inventory = QHBoxLayout()
        inventory.addWidget(_label("已持有装备 ID"))
        self.inventory_edit = QLineEdit()
        self.inventory_edit.setPlaceholderText("用逗号分隔，例如 3006, 3031；连接后可自动更新")
        inventory.addWidget(self.inventory_edit, 1)
        inventory.addWidget(_label("金币"))
        self.gold_input = QSpinBox()
        self.gold_input.setRange(0, 999999)
        self.gold_input.setFixedWidth(112)
        inventory.addWidget(self.gold_input)
        inventory.addWidget(_button("应用状态", self._apply_inventory))
        equip_layout.addLayout(inventory)
        self.equipment_table = DataTable(["装备", "合成与金币", "静等时间", "参考胜率", "样本", "依据", "建议理由"])
        self.equipment_table.setSortingEnabled(False)
        self.equipment_table.setMinimumHeight(245)
        for col, width in enumerate([135, 204, 100, 90, 78, 85, 260]):
            self.equipment_table.setColumnWidth(col, width)
        equip_layout.addWidget(self.equipment_table)
        equip_layout.addWidget(_label(
            f"静等时间按每秒约 {PASSIVE_GOLD_PER_SECOND:g} 金估算，首笔按第 {FIRST_GOLD_TICK} 秒计。"
            "未获取游戏时间时按已开始跳钱估算。额外收入到账后再更新。", muted=True, wrap=True))
        self.equipment_empty = _label("选择英雄后显示可用装备建议。", muted=True)
        equip_layout.addWidget(self.equipment_empty)
        layout.addWidget(equip)
        layout.addStretch()
        return page

    def _build_history_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        tabs = QHBoxLayout()
        self.history_tabs = []
        for i, name in enumerate(("历史战绩", "本局对手", "这场的对手")):
            button = _button(name, lambda checked=False, n=i: self._switch_history(n))
            button.setCheckable(True)
            button.setChecked(i == 0)
            self.history_tabs.append(button)
            tabs.addWidget(button)
        tabs.addStretch()
        self.history_tabs[2].setEnabled(False)
        self.history_tabs[2].setToolTip("先在历史战绩中选择一场自己的对局")
        layout.addLayout(tabs)
        self.history_mode = 0
        self.history_stack = QStackedWidget()
        layout.addWidget(self.history_stack, 1)
        records = QWidget()
        self.history_stack.addWidget(records)
        layout = QVBoxLayout(records)
        layout.setContentsMargins(0, 0, 0, 0)
        toolbar = QHBoxLayout()
        self.history_query = QLineEdit()
        self.history_query.setPlaceholderText("搜索本地记录中的玩家 / 对局；连接后可尝试姓名#标签查询")
        self.history_sync = _button("查询 / 同步战绩", lambda: self._invoke("refresh_history", self.history_query.text().strip()), primary=True)
        self.history_query.returnPressed.connect(self.history_sync.click)
        self.all_local = QCheckBox("全部本地记录")
        self.all_local.setToolTip("默认显示当前账号的战绩。勾选后也显示其他玩家和导入的记录。")
        self.all_local.clicked.connect(self._refresh_history)
        toolbar.addWidget(self.all_local)
        toolbar.addWidget(self.history_query, 1)
        toolbar.addWidget(self.history_sync)
        toolbar.addWidget(_button("导入 JSON", self._import_history))
        layout.addLayout(toolbar)
        self.history_empty = _label("暂无本地战绩。连接客户端同步，或导入你已有的战绩 JSON。", name="banner", wrap=True)
        layout.addWidget(self.history_empty)
        self.history_table = DataTable(["玩家", "英雄", "结果", "K / D / A", "时间", "大区", "对局"])
        self.history_table.sortByColumn(4, Qt.SortOrder.DescendingOrder)
        for col, width in enumerate([150, 100, 70, 100, 165, 90, 110]):
            self.history_table.setColumnWidth(col, width)
        self.history_table.itemSelectionChanged.connect(self._show_history_detail)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.history_table)
        lower = QWidget()
        lower_layout = QHBoxLayout(lower)
        lower_layout.setContentsMargins(0, 6, 0, 0)
        details, details_layout = _card("对局详情")
        self.history_details = QTextBrowser()
        self.history_details.setOpenExternalLinks(False)
        self.history_details.setPlainText("选择一条战绩查看参与者和结算信息。")
        details_layout.addWidget(self.history_details)
        lower_layout.addWidget(details, 1)
        parties, parties_layout = _card("近期同队证据", "历史同队不等于本局组队；未标记也不表示单排。")
        self.premade_table = DataTable(["玩家关系", "同队场次", "最近时间"])
        self.premade_table.setColumnWidth(0, 215)
        self.premade_table.setColumnWidth(1, 90)
        self.premade_table.itemSelectionChanged.connect(self._show_premade_detail)
        parties_layout.addWidget(self.premade_table)
        self.premade_evidence = _label("暂无足够的共同对局证据。", muted=True, wrap=True)
        parties_layout.addWidget(self.premade_evidence)
        lower_layout.addWidget(parties, 1)
        split.addWidget(lower)
        split.setSizes([320, 290])
        layout.addWidget(split, 1)
        self._history_timer = QTimer(self)
        self._history_timer.setSingleShot(True)
        self._history_timer.setInterval(250)
        self._history_timer.timeout.connect(self._refresh_history)
        self.history_query.textChanged.connect(lambda: self._history_timer.start())
        rivals = QWidget()
        self.history_stack.addWidget(rivals)
        column = QVBoxLayout(rivals)
        column.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.rival_heading = _label("已公开的对手", name="sectionTitle")
        self.rival_sync = _button("同步全部对手", self._sync_rivals, primary=True)
        row.addWidget(self.rival_heading, 1)
        row.addWidget(self.rival_sync)
        column.addLayout(row)
        self.rival_note = _label(muted=True, wrap=True)
        column.addWidget(self.rival_note)
        self.rival_table = DataTable(["对手", "英雄", "场次", "胜 / 负", "胜率", "KDA", "数据状态"])
        for col, width in enumerate((200, 115, 70, 90, 96, 80, 130)):
            self.rival_table.setColumnWidth(col, width)
        self.rival_table.setSortingEnabled(False)
        self.rival_table.itemSelectionChanged.connect(self._rival_selected)
        self.rival_table.cellDoubleClicked.connect(lambda *_: self._sync_one())
        column.addWidget(self.rival_table, 5)
        line = QHBoxLayout()
        self.rival_caption = _label("选中玩家查看近 10 场", name="sectionTitle")
        line.addWidget(self.rival_caption, 1)
        self.rival_single = _button("更新该玩家", self._sync_one)
        line.addWidget(self.rival_single)
        column.addLayout(line)
        self.rival_hint = _label(muted=True, wrap=True)
        column.addWidget(self.rival_hint)
        self.rival_matches = DataTable(["时间", "英雄", "结果", "K / D / A", "队列", "对局号"])
        for col, width in enumerate((180, 125, 95, 128, 142, 140)):
            self.rival_matches.setColumnWidth(col, width)
        self.rival_matches.setSortingEnabled(False)
        column.addWidget(self.rival_matches, 6)
        return page

    def _build_stats_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.stats_kind = QComboBox()
        for name, value in [("英雄排行", "heroes"), ("海克斯排行", "augments"), ("装备排行", "items")]:
            self.stats_kind.addItem(name, value)
        self.stats_kind.setFixedWidth(170)
        row.addWidget(self.stats_kind)
        self.stats_query = QLineEdit()
        self.stats_query.setPlaceholderText("搜索名称或 ID")
        row.addWidget(self.stats_query, 1)
        row.addWidget(_button("刷新公开数据", lambda: self._invoke("refresh_data")))
        layout.addLayout(row)
        self.stats_note = _label("统计来自已采集样本，不代表全服实时全量。可点击表头排序。", name="banner", wrap=True)
        layout.addWidget(self.stats_note)
        self.stats_table = DataTable(["名称", "ID", "胜率", "样本", "口径 / 说明"])
        self.stats_table.sortByColumn(2, Qt.SortOrder.DescendingOrder)
        for col, width in enumerate([225, 85, 110, 150, 350]):
            self.stats_table.setColumnWidth(col, width)
        layout.addWidget(self.stats_table, 1)
        self.stats_empty = _label("暂无匹配结果。", muted=True)
        layout.addWidget(self.stats_empty)
        self._stats_timer = QTimer(self)
        self._stats_timer.setSingleShot(True)
        self._stats_timer.setInterval(180)
        self._stats_timer.timeout.connect(self._refresh_stats)
        self.stats_kind.currentIndexChanged.connect(self._refresh_stats)
        self.stats_query.textChanged.connect(lambda: self._stats_timer.start())
        return page

    def _build_skill_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        head, top = _card()
        identity = QHBoxLayout()
        self.score_name = _label("等待连接客户端", name="sectionTitle")
        identity.addWidget(self.score_name, 1)
        self.copy_player = _button("复制游戏 ID", self._copy_player)
        self.open_score = _button("去 Hexdata 查分 ↗", self._open_score, primary=True)
        identity.addWidget(self.copy_player)
        identity.addWidget(self.open_score)
        top.addLayout(identity)
        summary = QHBoxLayout()
        self.score_value = _label("—", name="estimate")
        self.score_description = _label(muted=True, wrap=True)
        summary.addWidget(self.score_value)
        summary.addSpacing(15)
        summary.addWidget(self.score_description, 1)
        top.addLayout(summary)
        top.addWidget(_label("查分会在浏览器打开 Hexdata。登录后输入游戏名和标签，按网站规则查询。助手不会自动提交账号或消耗查分次数。", muted=True, wrap=True))
        layout.addWidget(head)
        editor, form = _card("记录查询结果", "复制只含「隐藏分」标题和数字的截图，粘贴识别后核对。也可直接输入分数。")
        fields = QHBoxLayout()
        self.source_picker = QComboBox()
        self.source_picker.addItems(["HexBox", "Hexdata"])
        self.score_edit = QLineEdit()
        self.score_edit.setMaxLength(5)
        self.score_edit.setPlaceholderText("预估海斗分")
        self.paste_score = _button("粘贴识别", self._paste_score)
        self.save_score = _button("保存到当前账号", self._save_score, primary=True)
        fields.addWidget(self.source_picker)
        fields.addWidget(self.score_edit, 1)
        fields.addWidget(self.paste_score)
        fields.addWidget(self.save_score)
        form.addLayout(fields)
        layout.addWidget(editor)
        row = QHBoxLayout()
        self.skill_query = QLineEdit()
        self.skill_query.setPlaceholderText("搜索玩家、大区或来源")
        row.addWidget(self.skill_query, 1)
        row.addWidget(_button("导入估分 JSON", self._import_scores))
        layout.addLayout(row)
        self.skill_table = DataTable(["玩家", "区服", "预估值", "来源", "记录时间", "样本 / 范围"])
        self.skill_table.sortByColumn(4, Qt.SortOrder.DescendingOrder)
        for col, width in enumerate([170, 98, 90, 110, 162, 180]):
            self.skill_table.setColumnWidth(col, width)
        layout.addWidget(self.skill_table, 1)
        self.skill_empty = _label("没有匹配的查分记录。仅凭个人战绩不可估计官方隐藏分。", muted=True, wrap=True)
        layout.addWidget(self.skill_empty)
        self.skill_query.textChanged.connect(self._refresh_skills)
        return page

    def _build_settings_page(self):
        page, layout = self._scroll_page()
        connection, cl = _card("连接本机游戏客户端", "先打开并登录英雄联盟客户端。留空可自动查找，也可以指定客户端目录或 lockfile 文件。")
        row = QHBoxLayout()
        self.lockfile_edit = QLineEdit()
        self.lockfile_edit.setPlaceholderText("留空自动查找，或输入客户端目录 / lockfile 路径")
        row.addWidget(self.lockfile_edit, 1)
        self.choose_dir = _button("选择目录", self._choose_client_dir)
        self.choose_file = _button("选择文件", self._choose_lockfile)
        row.addWidget(self.choose_dir)
        row.addWidget(self.choose_file)
        self.connect_button = _button("连接客户端", lambda: self._invoke("connect_client", self.lockfile_edit.text().strip()), primary=True)
        self.lockfile_edit.returnPressed.connect(self.connect_button.click)
        row.addWidget(self.connect_button)
        cl.addLayout(row)
        self.connection_detail = _label("LCU：尚未连接\n对局接口：等待游戏", muted=True, wrap=True)
        cl.addWidget(self.connection_detail)
        self.auto_connect = QCheckBox("启动时自动连接已登录的客户端")
        self.auto_opponents = QCheckBox("观察期间自动查询已公开对手的近 10 场战绩，保存在本机")
        for check in (self.auto_connect, self.auto_opponents):
            check.clicked.connect(self._save_options)
            cl.addWidget(check)
        layout.addWidget(connection)
        observation, ol = _card("局内识别与浮窗", "游戏设置为无边框或窗口模式。开始观察会识别候选，并在对局中独立尝试同步装备与金币，无需等待上方客户端连接成功。已选海克斯仍需确认。")
        controls = QHBoxLayout()
        self.start_button = _button("开始观察", self._start_observation, primary=True)
        self.stop_button = _button("停止观察", lambda: self._invoke("stop_observation"))
        controls.addWidget(self.start_button)
        controls.addWidget(self.stop_button)
        controls.addWidget(_button("预览浮窗", self._preview_overlay))
        controls.addWidget(_button("选择截图分析", self._choose_image))
        controls.addStretch()
        ol.addLayout(controls)
        self.observation_detail = _label("屏幕识别尚未启动。", muted=True)
        ol.addWidget(self.observation_detail)
        layout.addWidget(observation)
        data, dl = _card("统计与资料", "保留每份数据的版本和日期。对局中使用同一份快照，更新不会混入当前推荐。")
        self.data_detail = _label("正在读取本地数据…", muted=True, wrap=True)
        dl.addWidget(self.data_detail)
        dr = QHBoxLayout()
        dr.addWidget(_button("检查公开统计更新", lambda: self._invoke("refresh_data")))
        dr.addStretch()
        dl.addLayout(dr)
        layout.addWidget(data)
        about, al = _card("个人研究版")
        al.addWidget(_label("基于 AramHex 的公开代码与聚合统计扩展。个人数据保存在本机独立目录。\n本工具与腾讯、Riot Games 无官方关联。统计推荐不能替代当前阵容与实际对局判断。", muted=True, wrap=True))
        layout.addWidget(about)
        layout.addStretch()
        return page

    def _toggle_demo(self):
        self.demo.setVisible(self.demo_button.isChecked())
        if self.demo_button.isChecked():
            self._refresh_demo()

    def _refresh_demo(self):
        from .recommendation import evaluate_offer
        catalog = self.controller.catalog
        hero, slots, selected = self.demo_example.currentData()
        self.demo_apply.setText(f"已选「{catalog.augment_name(selected)}」")
        with catalog.lock, catalog.store._lock:
            self.demo_cards.evaluation = evaluate_offer(catalog, {
                "champion_id": hero, "offer": slots,
                "band": self.band_combo.currentData(),
                "confirmed_augments": [selected] if self.demo_apply.isChecked() else [],
            })
        self.demo_cards.update()

    def _preview_overlay(self):
        from .preview import Preview
        from .overlay import EquipmentPanel
        self._close_preview()
        if self._last_snapshot.get("connection", {}).get("ocr") not in ("未启动", "已停止", None):
            self.show_message("请先停止屏幕观察，再预览浮窗。")
            return
        preview = Preview(self.controller, self.card_count.currentData())
        self._preview = EquipmentPanel(preview)
        snapshot = preview.snapshot()
        self._preview.update_from(snapshot)
        self._preview.place(self.geometry(), preview=True)
        gold = _number(snapshot["context"]["gold"])
        self.show_message(f"浮窗预览 · {gold} 金。直接点选一张海克斯，预览操作不会写入本局。")

    def _close_preview(self):
        if self._preview is not None:
            self._preview.close()
            self._preview.deleteLater()
            self._preview = None

    def closeEvent(self, event):
        self._close_preview()
        super().closeEvent(event)

    def _save_options(self):
        self._invoke("set_auto_options", self.auto_connect.isChecked(), self.auto_opponents.isChecked())

    def _toggle_observation(self):
        if self._last_snapshot.get("observing"):
            self.stop_button.click()
        else:
            self.start_button.click()

    def _account_action(self):
        if self._last_snapshot.get("connected"):
            self.navigation.setCurrentRow(3)
        else:
            self.connect_button.click()

    def _copy_player(self):
        account = self._last_snapshot.get("account") or {}
        if account.get("name"):
            QApplication.clipboard().setText(account["name"])
            self.show_message("已复制游戏 ID，可粘贴到查分页面。")

    def _open_score(self):
        if QDesktopServices.openUrl(QUrl("https://hexdata.com.cn/matchmaking-position")):
            if not self.score_edit.text():
                self.source_picker.setCurrentText("Hexdata")
        else:
            self.show_message("无法启动浏览器，请访问 https://hexdata.com.cn/matchmaking-position")

    def _score_detected(self, value):
        self.score_edit.setText(str(value))
        self.show_message("已填入识别结果，请核对玩家、分数及来源后保存。")

    def _paste_score(self):
        from .skill import score_from_text, SkillError
        clipboard = QApplication.clipboard()
        image = clipboard.image()
        if image.isNull():
            try:
                self._score_detected(score_from_text(clipboard.text()[:5000]))
            except SkillError as exc:
                self.show_message(str(exc))
            return
        if image.width() * image.height() > 24_000_000:
            self.show_message("图片过大，请只截取含标题和分数的部分。")
            return
        data = QByteArray()
        buf = QBuffer(data)
        buf.open(QIODevice.WriteOnly)
        image.save(buf, "PNG")
        buf.close()
        self._invoke("read_score_image", bytes(data))
        self.show_message("正在本机识别分数…")

    def _save_score(self):
        value = self.score_edit.text().strip()
        if not value.isdecimal() or not int(value):
            self.show_message("请填写查询到的正整数分数")
            return
        if self._invoke("record_estimate", int(value), self.source_picker.currentText()):
            self.score_edit.clear()
            self.skill_query.clear()

    def _refresh_account(self, snap):
        account = snap.get("account") or {}
        owner = (account.get("id"), account.get("region"))
        if owner != self._score_owner:
            self.score_edit.clear()
            if self.history_mode == 2:
                self._switch_history(0)
            self._score_owner = owner
        name = account.get("name") or "未连接客户端"
        self.account_name.setText(self.account_name.fontMetrics().elidedText(name, Qt.ElideRight, 192))
        self.account_name.setToolTip(name)
        self.account_meta.setText(_account_line(account) if account else "离线模式" if snap.get("offline") else "等待游戏大厅")
        score = snap.get("score") or {}
        self.account_button.setText(("预估分  " + str(score["score"]) if score else "查询隐藏分") if account
                                    else "正在连接…" if snap.get("connecting") else "连接客户端")
        self.account_button.setEnabled(not (snap.get("offline") or snap.get("connecting")))
        self.score_name.setText(name + "   ·   " + _account_line(account) if account else "等待连接客户端")
        self.score_value.setText(str(score.get("score", "—")))
        description = (f"{score['source']}  ·  {_local_date(score.get('as_of'))} 记录" if score else "当前账号还没有查分记录")
        self.score_description.setText(description + "\n第三方预估海斗分，非官方 MMR。")
        self.copy_player.setEnabled(bool(account.get("name")))
        self.open_score.setEnabled(not snap.get("offline"))
        for widget in (self.score_edit, self.save_score, self.paste_score, self.source_picker):
            widget.setEnabled(bool(account.get("id")) and not snap.get("score_busy"))
        self.auto_connect.setChecked(snap.get("auto_connect", True))
        self.auto_opponents.setChecked(snap.get("auto_opponents", True))
        self.auto_connect.setEnabled(not snap.get("offline"))
        self.auto_opponents.setEnabled(not snap.get("offline"))

    def _change_page(self, index):
        self.pages.setCurrentIndex(index)
        self.page_title.setText(self.PAGE_INFO[index][0])
        self.page_subtitle.setText(self.PAGE_INFO[index][1])
        self._refresh_active_page()

    def show_message(self, text: str):
        self.toast.setText(str(text))

    def _resume_offer_sync(self):
        # Controller operations can emit changed synchronously, even for the
        # same slots. Drop the local draft before invoking them.
        self._offers_dirty = False
        self._last_offer = None

    def _reset_session(self):
        self._resume_offer_sync()
        self._invoke("reset_session")

    def _start_observation(self):
        self._close_preview()
        self._resume_offer_sync()
        self._invoke("start_observation")

    def _hero_changed(self, *_):
        if self._refreshing:
            return
        hid = _key(self.hero_combo)
        if hid:
            self._resume_offer_sync()
            self._invoke("set_hero", hid)
        else:
            self.show_message("请从下拉结果中选择一个英雄。")

    def _set_band(self):
        if not self._refreshing:
            self._invoke("set_band", self.band_combo.currentData())
            if self.demo_button.isChecked():
                self._refresh_demo()

    def _offer_edited(self):
        if not self._refreshing:
            self._offers_dirty = True
            selected = {str(x) for x in (self._last_snapshot.get("context") or {}).get("confirmed_augments", [])}
            for card in self.cards:
                card.update_result(None, selected, True)

    def _count_changed(self, *_):
        four = self.card_count.currentData() == 4
        self.cards[3].setVisible(four)
        self.offer_title.setText("海克斯四选一" if four else "海克斯三选一")
        self._offer_edited()

    def _apply_offer(self):
        count = self.card_count.currentData()
        ids = [_key(card.selector) or None for card in self.cards[:count]]
        if not any(ids):
            self.show_message("请至少选择一个海克斯候选。")
            return
        self._resume_offer_sync()
        self._invoke("set_offer", ids)
        self.refresh()

    def _remember_offer(self, card):
        group = self._last_snapshot.get("context", {}).get("last_offer") or {}
        card.confirm_button.setProperty("pressedOffer", group.get("id"))

    def _confirm_card(self, index, aid):
        pressed_id = self.cards[index].confirm_button.property("pressedOffer")
        if self._offers_dirty:
            self._apply_offer()
            pressed_id = None
        group = self._last_snapshot.get("context", {}).get("last_offer")
        if pressed_id or group:
            self._invoke("confirm_augment", aid, pressed_id or group["id"], index)
        else:
            self._invoke("confirm_augment", aid)

    def _manual_confirm(self):
        aid = _key(self.add_augment)
        group = self._last_snapshot.get("context", {}).get("last_offer") or {}
        if aid:
            if group and not group.get("choice"):
                self._invoke("confirm_augment", aid, group["id"])
            else:
                self._invoke("confirm_augment", aid)
        else:
            self.show_message("请先选择要补录的海克斯。")

    def _manual_extra(self, *, roll=False):
        aid = _key(self.add_augment)
        if not aid:
            self.show_message("请先选择实际获得的额外强化。")
            return
        parent = pending_transmute(self._last_snapshot.get("context") or {}) if roll else None
        if not roll or parent:
            self._invoke("add_extra_augment", aid, parent)

    def _apply_inventory(self):
        raw = self.inventory_edit.text().replace("，", ",").replace(" ", ",")
        ids = [x.strip() for x in raw.split(",") if x.strip()]
        gold = self.gold_input.value()
        if any(not x.isdigit() for x in ids):
            self.show_message("装备 ID 需为数字，多件装备请用逗号分隔。")
            return
        self._invoke("set_items", ids)
        self._invoke("set_gold", gold)

    def _choose_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择游戏截图", "", "图片 (*.png *.jpg *.jpeg *.bmp)")
        if path:
            self._resume_offer_sync()
            self._invoke("scan_image", path)

    def _choose_lockfile(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择客户端 lockfile", "", "所有文件 (*)")
        if path:
            self.lockfile_edit.setText(path)

    def _choose_client_dir(self):
        path = QFileDialog.getExistingDirectory(self, "选择英雄联盟客户端目录")
        if path:
            self.lockfile_edit.setText(path)

    def _import_history(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入战绩", "", "JSON (*.json)")
        if path:
            self._invoke("import_history", path)

    def _import_scores(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入有来源的估分记录", "", "JSON (*.json)")
        if path:
            self._invoke("import_scores", path)

    @staticmethod
    def _replace_options(combo, rows, placeholder, wanted=None):
        previous = _key(combo) if wanted is None else str(wanted or "")
        old_text = combo.currentText()
        editing = combo.hasFocus() or (combo.lineEdit() is not None and combo.lineEdit().hasFocus())
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(placeholder, "")
        for key, text in rows:
            combo.addItem(text, str(key))
        index = combo.findData(previous)
        combo.setCurrentIndex(index if index >= 0 else 0)
        if editing and wanted is None:
            combo.setEditText(old_text)
        combo.blockSignals(False)

    def refresh(self):
        try:
            snap = self.controller.snapshot() or {}
        except Exception as exc:
            self.show_message(f"读取状态失败：{exc}")
            return
        self._last_snapshot = snap
        self._refreshing = True
        try:
            self._refresh_snapshot(snap)
        finally:
            self._refreshing = False
        self._refresh_active_page()

    def _refresh_snapshot(self, snap):
        self._refresh_account(snap)
        context = snap.get("context") or {}
        data = snap.get("data") or {}
        connection = snap.get("connection") or {}
        self.version_label.setText(f"v{snap.get('version', '0.1')}  ·  个人研究版")
        date = str(data.get("date") or "—")[:16].replace("T", " ")
        self.data_label.setText(f"PATCH {data.get('patch', '—')}  ·  第 {data.get('seq', '—')} 期\n数据截至 {date}")
        self.data_detail.setText(f"来源：{data.get('source', 'AramHex 公开统计')}\n版本：{data.get('patch', '—')} · 第 {data.get('seq', '—')} 期\n截至：{data.get('date', '—')}")
        self.sidebar_status.setText(str(snap.get("status_text") or "手动模式可用"))
        self.connection_detail.setText("\n".join(f"{label}：{self._status_text(connection.get(key))}" for key, label in [("lcu", "游戏客户端"), ("live", "对局数据")]))
        if snap.get("account"):
            account = snap["account"]
            self.connection_detail.setText(f"当前玩家：{account.get('name', '—')}  ·  {_account_line(account)}\n" + self.connection_detail.text())
        self.observation_detail.setText(f"屏幕识别：{self._status_text(connection.get('ocr'))}")
        observing = bool(snap.get("observing"))
        self.overlay_switch.setText("关闭局内浮窗" if observing else "开启局内浮窗")
        self.start_button.setEnabled(not observing)
        self.stop_button.setEnabled(observing)
        offline, connecting = snap.get("offline"), snap.get("connecting")
        for control in (self.lockfile_edit, self.choose_dir, self.choose_file, self.connect_button):
            control.setEnabled(not (offline or connecting))
        self.connect_button.setText("离线模式" if offline else "正在连接…" if connecting else
                                    "重新连接" if snap.get("connected") else "连接客户端")
        can_sync = snap.get("connected") and not (offline or connecting)
        self.history_sync.setEnabled(bool(can_sync) and not snap.get("history_busy"))
        self.history_sync.setToolTip("" if can_sync else "本地搜索仍可使用。同步战绩需先在「连接与设置」连接客户端。")
        heroes = snap.get("heroes") or []
        hero_options = [(str(h["id"]), f"{h.get('name', h['id'])} · {h.get('title', '')}".rstrip(" ·")) for h in heroes]
        signature = tuple(hero_options)
        hid = str(context.get("champion_id") or "")
        if signature != self._hero_signature:
            self._replace_options(self.hero_combo, hero_options, "搜索并选择英雄", hid)
            self._hero_signature = signature
        elif not self.hero_combo.hasFocus() and not self.hero_combo.lineEdit().hasFocus():
            i = self.hero_combo.findData(hid)
            if i >= 0 and i != self.hero_combo.currentIndex():
                self.hero_combo.setCurrentIndex(i)
        b = self.band_combo.findData(context.get("band") or "all")
        if b >= 0:
            self.band_combo.setCurrentIndex(b)
        choices = snap.get("augment_choices") or []
        aug_options = [(str(a["id"]), str(a.get("name") or a["id"])) for a in choices]
        aug_sig = tuple(aug_options)
        if aug_sig != self._augment_signature:
            for combo in [self.add_augment] + [c.selector for c in self.cards]:
                self._replace_options(combo, aug_options, "搜索海克斯")
            self._augment_signature = aug_sig
        group = context.get("last_offer") or {}
        offer = tuple(str(x) if x else "" for x in (context.get("offer") or group.get("slots") or []))
        if offer != self._last_offer and not self._offers_dirty:
            self._last_offer = offer
            self.card_count.setCurrentIndex(1 if len(offer) == 4 else 0)
            self.cards[3].setVisible(len(offer) == 4)
            for i, card in enumerate(self.cards):
                idx = card.selector.findData(offer[i] if i < len(offer) else "")
                card.selector.setCurrentIndex(max(0, idx))
        selected = snap.get("selected") or [{"id": aid, "name": aid} for aid in context.get("confirmed_augments", [])]
        selected_ids = {str(a.get("id")) for a in selected}
        extras = context.get("extra_augments", {})
        self.roll_button.setVisible(bool(pending_transmute(context)))
        selected_sig = (tuple((str(a.get("id")), str(a.get("name"))) for a in selected), tuple(extras.items()))
        if selected_sig != self._selected_signature:
            self._selected_signature = selected_sig
            while self.selected_layout.count():
                child = self.selected_layout.takeAt(0)
                if child.widget():
                    child.widget().hide()
                    child.widget().deleteLater()
            if not selected:
                self.selected_layout.addWidget(_label("尚未确认任何海克斯", muted=True))
            for a in selected:
                aid = str(a.get("id"))
                prefix = "＋" if aid in extras else ""
                chip = _button(f"{prefix}{a.get('name', aid)}  ×", lambda checked=False, x=aid: self._invoke("remove_augment", x))
                chip.setProperty("chip", True)
                chip.setToolTip("撤回这条记录及其质变结果" if aid in extras.values() else "撤回这条已选记录")
                self.selected_layout.addWidget(chip)
            self.selected_layout.addStretch()
        evaluation = snap.get("evaluation") or {}
        coverage = evaluation.get("rule_coverage") or {}
        self.rule_notice.setText(coverage.get("note") or "")
        self.rule_notice.setVisible(coverage.get("enabled", True) is False)
        slots = evaluation.get("slots") or []
        chosen = group.get("choice") if not self._offers_dirty else None
        if not self._offers_dirty:
            mode = "四选一" if len(offer) == 4 else "三选一"
            prefix = "最近一轮" if offer and not context.get("offer") else "海克斯"
            self.offer_title.setText(prefix + mode + (" · 已记录" if chosen else ""))
        for i, card in enumerate(self.cards):
            card.update_result(slots[i] if i < len(slots) else None, selected_ids, self._offers_dirty)
            if chosen:
                card.confirm_button.setEnabled(False)
                if _key(card.selector) != chosen:
                    card.confirm_button.setText("本轮已选")
        self.advice.setText("本轮已记录一张。如需重选，点下方已选名称撤回。" if chosen else
                            str(evaluation.get("advice") or "选择候选，或开启识别后等待游戏中的海克斯卡牌。"))
        phase = {"ingame": "对局中", "client": "客户端", "idle": "手动模式", "manual": "手动模式",
                 "champ_select": "选英雄", "ChampSelect": "选英雄"}.get(context.get("phase"), context.get("phase") or "手动模式")
        self.session_label.setText(f"{phase}  ·  等级 {context.get('level') or '—'}  ·  游戏时间 {self._game_time(context.get('game_time'))}  ·  已确认 {len(selected_ids)} 个强化")
        if not self.inventory_edit.hasFocus():
            self.inventory_edit.setText(", ".join(str(x) for x in context.get("items", [])))
        if not self.gold_input.hasFocus() and not self.gold_input.lineEdit().hasFocus():
            self.gold_input.setValue(int(context.get("gold") or 0))
        equipment = snap.get("equipment") or []
        if equipment:
            first = equipment[0]
            self.next_item.setText("   ·   ".join(x for x in [
                "下一件   " + first.get("name", "—"), first.get("cost_text"), first.get("wait_text"),
                first.get("component_hint"), first.get("short_reason")] if x))
        self.next_item.setVisible(bool(equipment))
        self.equipment_table.populate(equipment, [("name", None), ("cost_text", None),
            ("wait_seconds", lambda n: f"约 {n} 秒" if n else "—"),
            ("win_rate", _rate), ("games", _number), ("source", self._source_label), ("reason", None)])
        self.equipment_empty.setVisible(not equipment)

    @staticmethod
    def _game_time(value):
        try:
            n = int(value)
            return f"{n // 60:02d}:{n % 60:02d}"
        except (ValueError, TypeError):
            return "—"

    @staticmethod
    def _status_text(value):
        if isinstance(value, dict):
            return str(value.get("message") or value.get("status") or "未知")
        return str(value or "未连接")

    @staticmethod
    def _source_label(value):
        labels = {"observed": "统计", "stats": "统计", "rule": "机制规则", "fallback": "基础参考",
                  "build": "核心路线", "destiny": "命运参考", "三件套统计": "核心路线",
                  "机制规则": "机制规则", "单件装备统计": "单件统计", "鞋类持有统计": "鞋类统计",
                  "命运之武器条件统计": "命运参考", "命运之武器资料建议": "命运参考"}
        sources = []
        for part in str(value or "—").split("+"):
            part = part.strip()
            name = part.split(" · ")[0].split("（")[0]
            label = labels.get(name, part)
            if label not in sources:
                sources.append(label)
        if len(sources) == 1:
            return sources[0]
        short = {"机制规则": "规则", "核心路线": "路线", "命运参考": "命运",
                 "单件统计": "统计", "鞋类统计": "统计"}
        # Statistics are normally collected first, even when the stronger
        # recommendation comes from a route or an explicit mechanic.
        compact = dict.fromkeys(short.get(s, s) for s in sources)
        return "+".join(sorted(compact, key=lambda s: s == "统计"))

    def _refresh_active_page(self):
        index = self.pages.currentIndex()
        if index == 1:
            self._refresh_history()
        elif index == 2:
            self._refresh_stats()
        elif index == 3:
            self._refresh_skills()

    @staticmethod
    def _current_data(table):
        i = table.currentRow()
        item = table.item(i, 0) if i >= 0 else None
        return (item.data(Qt.ItemDataRole.UserRole + 1) or {}) if item else {}

    def _switch_history(self, index):
        self.history_mode = index
        for n, tab in enumerate(self.history_tabs):
            tab.setChecked(n == index)
        self.history_stack.setCurrentIndex(int(index != 0))
        self._refresh_history()

    def _sync_rivals(self):
        self._invoke("query_all_opponents", "live" if self.history_mode == 1 else "saved")

    def _sync_one(self):
        row = self._current_data(self.rival_table)
        if row.get("queryable"):
            self._invoke("query_opponent", row["key"])

    def _refresh_rivals(self):
        live = self.history_mode == 1
        match = self._current_data(self.history_table)
        if live:
            rows = self._last_snapshot.get("opponents") or []
            self.rival_heading.setText("本局对手")
        else:
            rows = (self._invoke("saved_opponents", match.get("key")) or []) if match else []
            self.rival_heading.setText(f"赛后复盘  ·  对局 {match.get('match_id', '—')}")
        note = "近 10 场 · 仅统计客户端返回和本机已有的战绩。单击查看明细，双击更新。"
        if not rows:
            note = ("进入对局并公开双方身份后显示名单。也可从历史战绩选择一场复盘。" if live
                    else "这场缺少本人的队伍或对手资料，请先同步自己的完整战绩。")
        self.rival_note.setText(note)
        self.rival_sync.setEnabled(any(r.get("queryable") for r in rows))
        cooked = [{**r, "record": f"{r['wins']} / {r['losses']}" if r.get("games") else "—",
                   "games": r.get("games") or None} for r in rows]
        self.rival_table.blockSignals(True)
        try:
            self.rival_table.populate(cooked, [("name", None), ("champion", None), ("games", None),
                ("record", None), ("win_rate", _rate), ("kda", lambda k: f"{k:.2f}" if k is not None else "—"),
                ("status", None)])
            if rows and self.rival_table.currentRow() < 0:
                self.rival_table.selectRow(0)
        finally:
            self.rival_table.blockSignals(False)
        self._rival_selected()

    def _rival_selected(self):
        row = self._current_data(self.rival_table)
        self.rival_single.setEnabled(bool(row.get("queryable")))
        self.rival_caption.setText(f"{row['name']}  ·  近期战绩" if row else "近期战绩")
        matches = (self._invoke("opponent_matches", row["key"]) or []) if row else []
        hint = row.get("details") or ("本机已有记录，可更新该玩家的近期战绩。" if matches else
                                      "尚无可显示的对局。请连接客户端后查询。")
        self.rival_hint.setText(hint)
        self.rival_hint.setVisible(bool(row) and (bool(row.get("details")) or row["status"] != "已同步"))
        self.rival_matches.populate(matches, [("started_at", _local_date), ("champion", None),
            ("win", _result), ("kda", None), ("queue", lambda q: "海克斯大乱斗" if str(q) in ("2400", "3270") else str(q or "—")),
            ("match_id", None)])

    def _refresh_history(self, *_):
        if self.history_mode:
            self._refresh_rivals()
            return
        snap = self._last_snapshot
        ctx = snap.get("context") or {}
        query = self.history_query.text().strip()
        self.all_local.setEnabled(not query and bool((snap.get("account") or {}).get("id")))
        show_all = self.all_local.isEnabled() and self.all_local.isChecked()
        signature = (snap.get("history_revision"), query, show_all,
                     (snap.get("account") or {}).get("id"), ctx.get("phase"),
                     tuple(p.get("id") for p in ctx.get("participants", [])))
        if signature == self._history_signature and "history_revision" in snap:
            return
        self._history_signature = signature
        rows = self._invoke("history_rows", query, True) if show_all else self._invoke("history_rows", query)
        rows = rows or []
        cooked = []
        for row in rows:
            r = dict(row)
            if r.get("kda") is None and any(k in r for k in ("kills", "deaths", "assists")):
                r["kda"] = f"{r.get('kills', 0)} / {r.get('deaths', 0)} / {r.get('assists', 0)}"
            cooked.append(r)
        self.history_table.blockSignals(True)
        try:
            self.history_table.populate(cooked, [("name", None), ("champion", None), ("win", _result),
                ("kda", None), ("started_at", _local_date), ("region", None), ("match_id", None)])
            if rows and self.history_table.currentRow() < 0:
                self.history_table.selectRow(0)
        finally:
            self.history_table.blockSignals(False)
        self._show_history_detail()
        self.history_empty.setVisible(not rows)
        parties = self._invoke("premade_rows") or []
        party_rows = []
        for i, row in enumerate(parties):
            r = dict(row)
            names = r.get("names", [])
            r["names"] = " ＋ ".join(str(x) for x in names) if isinstance(names, (list, tuple)) else str(names)
            r.setdefault("id", str(i))
            party_rows.append(r)
        self.premade_table.populate(party_rows, [("names", None), ("games", _number), ("last_seen", None)])
        if not parties:
            self.premade_evidence.setText("暂无足够的共同对局证据。")

    def _show_history_detail(self):
        self.history_tabs[2].setEnabled(False)
        i = self.history_table.currentRow()
        if i < 0 or self.history_table.item(i, 0) is None:
            self.history_details.clear()
            return
        key = self.history_table.item(i, 0).data(Qt.ItemDataRole.UserRole)
        detail = self._invoke("history_detail", key)
        if not detail:
            self.history_details.setPlainText("暂无详细记录。")
            return
        esc = lambda x: html.escape(str(x if x is not None else "—"))
        parts = [f"<p><b>对局 {esc(detail.get('id', key))}</b><br>{esc(detail.get('started_at'))} · {esc(detail.get('region'))} · 版本 {esc(detail.get('patch'))}</p>"]
        participants = detail.get("participants") or []
        self.history_tabs[2].setEnabled(bool(detail.get("self_player_id") and participants))
        mine = next((p.get("team") for p in participants if p.get("id") == detail.get("self_player_id")), "")
        for p in participants:
            result = "胜" if p.get("win") is True else "负" if p.get("win") is False else "未知"
            side = "本人" if p.get("id") == detail.get("self_player_id") else (
                "队友" if mine == p.get("team") else "对手") if mine and p.get("team") else "玩家"
            color = "#ff9c91" if side == "对手" else "#7eedda"
            equipment = "、".join(str(x) for x in p.get("items", [])) or "—"
            augments = "、".join(str(x) for x in p.get("augments", [])) or "—"
            parts.append(f"<p><b style='color:{color}'>{side}</b>　{esc(p.get('name'))} · {esc(p.get('champion'))} · "
                         f"{result} · {esc(p.get('kills', 0))}/{esc(p.get('deaths', 0))}/{esc(p.get('assists', 0))}"
                         f"<br><span style='color:#91a4bd'>装备　{esc(equipment)}<br>海克斯　{esc(augments)}</span></p>")
        if not participants:
            parts.append("<p>该记录没有参与者详情。</p>")
        self.history_details.setHtml("".join(parts))

    def _show_premade_detail(self):
        i = self.premade_table.currentRow()
        if i < 0 or self.premade_table.item(i, 0) is None:
            return
        row = self.premade_table.item(i, 0).data(Qt.ItemDataRole.UserRole + 1) or {}
        evidence = row.get("evidence") or []
        if isinstance(evidence, list):
            display = []
            for x in evidence[:6]:
                display.append(str(x.get("id", x.get("match_id", x))) if isinstance(x, dict) else str(x))
            self.premade_evidence.setText("共同对局：" + "、".join(display) if display else "仅有汇总记录，暂无逐局证据。")
        else:
            self.premade_evidence.setText(str(evidence))

    def _refresh_stats(self, *_):
        if self._refreshing:
            return
        rows = self._invoke("stats_rows", self.stats_kind.currentData(), self.stats_query.text().strip()) or []
        self.stats_table.populate(rows, [("name", None), ("id", None), ("win_rate", _rate), ("games", _number), ("note", None)])
        self.stats_empty.setVisible(not rows)
        self.stats_note.setText(f"{len(rows)} 条结果 · 当前英雄与分段在「对局推荐」中选择。统计反映已采集样本，不代表全服实时全量。")

    def _refresh_skills(self, *_):
        rows = self._invoke("skill_rows", self.skill_query.text().strip()) or []
        cooked = []
        for row in rows:
            r = dict(row)
            r.setdefault("name", r.get("player_name", r.get("player_id", "—")))
            r.setdefault("value", r.get("score", r.get("rating")))
            r.setdefault("as_of", r.get("date", r.get("timestamp")))
            r.setdefault("note", r.get("scope", f"样本 {_number(r.get('games', r.get('sample_count')))}"))
            cooked.append(r)
        self.skill_table.populate(cooked, [("name", None), ("region", None), ("value", None), ("source", None), ("as_of", _local_date), ("note", None)])
        self.skill_empty.setVisible(not rows)
