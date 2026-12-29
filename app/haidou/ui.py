"""The private Haidou desktop workspace. All IO is delegated to Controller."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer, QUrl, Signal, QByteArray, QBuffer, QIODevice, QSize, QSignalBlocker
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QKeySequence, QPainter, QPainterPath, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QAbstractSpinBox, QApplication, QComboBox, QCompleter, QFileDialog,
    QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QTextEdit,
    QProgressBar, QSpinBox, QSplitter, QStackedWidget, QTabWidget, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget, QHeaderView, QCheckBox,
)

from .app_updater import RELEASE_PAGE
from .champ_select import compare_champ_select
from .context import pending_transmute
from .history_view import MatchDetails
from .recommendation import FIRST_GOLD_TICK, MAYHEM_QUEUES, PASSIVE_GOLD_PER_SECOND
from .visuals import RARITY, augment_description, bundled_pixmap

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
QMainWindow#haidouMain QFrame#dataUpdateBar { background: #142c34; border: 1px solid #24514f; border-radius: 8px; }
QMainWindow#haidouMain QProgressBar { background: #0d192a; border: none; border-radius: 4px; }
QMainWindow#haidouMain QProgressBar::chunk { background: #63e5ce; border-radius: 4px; }
QMainWindow#haidouMain QFrame#card { background: #111d30; border: 1px solid #26364d; border-radius: 12px; }
QMainWindow#haidouMain QFrame#offerCard { background: #142137; border: 1px solid #2c405a; border-radius: 12px; }
QMainWindow#haidouMain QLabel#title { font-size: 24px; font-weight: 700; }
QMainWindow#haidouMain QLabel#accountName { font-size: 15px; font-weight: 600; }
QMainWindow#haidouMain QLabel#connected { color: #74e5ce; font-weight: 600; }
QMainWindow#haidouMain QCheckBox { spacing: 8px; }
QMainWindow#haidouMain QLabel#sectionTitle { font-size: 16px; font-weight: 600; }
QMainWindow#haidouMain QLabel#brand { font-size: 21px; font-weight: 700; letter-spacing: 2px; }
QMainWindow#haidouMain QLabel#score { font-size: 23px; font-weight: 700; color: #63e5ce; }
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
QMainWindow#haidouMain QLabel#version, QMainWindow#haidouMain QPushButton#updateLink { font-size: 12px; }
QMainWindow#haidouMain QPushButton#updateLink { color: #70d5c5; border: 0; padding: 2px; background: transparent; }
QMainWindow#haidouMain QPushButton#updateLink:hover { color: #a9fff0; text-decoration: underline; }
QMainWindow#haidouMain QLineEdit, QMainWindow#haidouMain QComboBox, QMainWindow#haidouMain QSpinBox { background: #0d192a; border: 1px solid #30445c; border-radius: 6px; padding: 6px 9px; min-height: 22px; selection-background-color: #286b70; }
QMainWindow#haidouMain QLineEdit:focus, QMainWindow#haidouMain QComboBox:focus, QMainWindow#haidouMain QSpinBox:focus { border-color: #63e5ce; }
QMainWindow#haidouMain QComboBox QAbstractItemView { background: #15243a; color: #e4edf8; selection-background-color: #24535a; border: 1px solid #36526b; min-width: 160px; }
QMainWindow#haidouMain QTableWidget { background: #101b2c; alternate-background-color: #132238; border: 1px solid #26384f; border-radius: 8px; gridline-color: #21334b; selection-background-color: #234854; selection-color: #e9fff9; outline: none; }
QMainWindow#haidouMain QTableWidget::item { padding: 6px; border: none; }
QMainWindow#haidouMain QHeaderView::section { background: #182a40; color: #9eb7cf; border: none; border-bottom: 1px solid #30455c; padding: 10px 8px; font-weight: 600; }
QMainWindow#haidouMain QTableCornerButton::section { background: #182a40; border: none; }
QMainWindow#haidouMain QScrollArea, QMainWindow#haidouMain QStackedWidget { border: none; background: transparent; }
QMainWindow#haidouMain QWidget#scrollContent, QMainWindow#haidouMain QWidget#scrollViewport { background: #0b1220; }
QMainWindow#haidouMain QWidget#selectedHolder, QMainWindow#haidouMain QWidget#chipViewport { background: #111d30; }
QMainWindow#haidouMain QWidget#matchPage QPushButton { padding: 4px 10px; }
QMainWindow#haidouMain QWidget#matchPage QComboBox, QMainWindow#haidouMain QWidget#matchPage QSpinBox { padding: 4px 8px; }
QMainWindow#haidouMain QWidget#matchPage QLabel#banner { padding: 6px 12px; }
QMainWindow#haidouMain QWidget#matchPage QPushButton#inventorySlot { background: #0d192a; padding: 0; min-height: 38px; border: 1px dashed #49617d; color: #91a4bd; font-size: 19px; }
QMainWindow#haidouMain QWidget#matchPage QPushButton#inventorySlot[occupied='true'] { border: 1px solid #456078; }
QMainWindow#haidouMain QWidget#matchPage QPushButton#inventorySlot:hover { border-color: #63e5ce; }
QMainWindow#haidouMain QScrollArea#chips QScrollBar:horizontal { height: 6px; background: transparent; }
QMainWindow#haidouMain QScrollArea#chips QScrollBar::handle:horizontal { background: #39536b; border-radius: 3px; }
QMainWindow#haidouMain QScrollArea#chips QScrollBar::add-line:horizontal, QMainWindow#haidouMain QScrollArea#chips QScrollBar::sub-line:horizontal { width: 0; }
QMainWindow#haidouMain QTextBrowser { background: #0e192a; border: 1px solid #2b3c53; border-radius: 8px; padding: 12px; }
QMainWindow#haidouMain QScrollBar:vertical { background: #111d30; width: 9px; margin: 0; }
QMainWindow#haidouMain QScrollBar::handle:vertical { background: #34536b; border-radius: 4px; min-height: 24px; }
QMainWindow#haidouMain QScrollBar::add-line:vertical, QMainWindow#haidouMain QScrollBar::sub-line:vertical { height: 0; }
QMainWindow#haidouMain QSplitter::handle { background: #24364c; height: 5px; width: 5px; }
QToolTip { background: #182c42; color: #e4edf8; border: 1px solid #3c5a70; padding: 6px; }
"""


def app_icon() -> QIcon:
    return QIcon(str(Path(__file__).with_name("haidou.ico")))


def _portrait(hid, ratio):
    source = bundled_pixmap(hid, hero=True)
    if source.isNull():
        return app_icon().pixmap(QSize(32, 32), ratio)
    size = round(32 * ratio)
    result = QPixmap(size, size)
    result.fill(Qt.transparent)
    path = QPainterPath()
    path.addRoundedRect(0, 0, size, size, 7 * ratio, 7 * ratio)
    with QPainter(result) as painter:
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        painter.setClipPath(path)
        painter.drawPixmap(result.rect(), source)
    result.setDevicePixelRatio(ratio)
    return result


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


def _match_card():
    frame, layout = _card()
    layout.setContentsMargins(12, 9, 12, 9)
    layout.setSpacing(6)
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
        self.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.horizontalHeader().setStretchLastSection(True)
        self.setSortingEnabled(True)
        self._signature = None
        self.refresh_count = 0

    def populate(self, rows: list[dict], fields: list[tuple[str, Any] | tuple[str, Any, Any]]):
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
            for c, (field, formatter, *decorators) in enumerate(fields):
                value = row.get(field)
                shown = formatter(value) if formatter else str(value if value is not None else "—")
                item = SortItem(shown, value if isinstance(value, (int, float)) else shown)
                item.setData(Qt.ItemDataRole.UserRole, key)
                item.setData(Qt.ItemDataRole.UserRole + 1, row)
                if shown and shown != "—":
                    item.setToolTip(str(value) if field == "source" and value else shown)
                for decorate in decorators:
                    decorate(row, item)
                self.setItem(r, c, item)
        self.setSortingEnabled(sorting)
        if selected_key is not None:
            for r in range(self.rowCount()):
                if self.item(r, 0).data(Qt.ItemDataRole.UserRole) == selected_key:
                    self.selectRow(r)
                    break
            else:
                self.setCurrentCell(-1, -1)

    def clear_rows(self):
        # Drop both Qt's per-cell row data and our serialized change detector.
        with QSignalBlocker(self):
            self.setRowCount(0)
        self._signature = None


class _OfferReasons(QLabel):
    """Keep two scan lines at either three or four cards per row."""
    def __init__(self):
        super().__init__()
        self.setTextFormat(Qt.PlainText)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self._lines = []

    def show_lines(self, lines):
        self._lines = lines
        self._fit()

    def _fit(self):
        metrics = self.fontMetrics()
        self.setFixedHeight(metrics.lineSpacing() * 2 + 2)
        self.setText("\n".join(metrics.elidedText(text, Qt.ElideRight, self.width()) for text in self._lines))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()


class OfferCard(QFrame):
    confirm = Signal(str)
    edited = Signal()

    def __init__(self, index: int):
        super().__init__()
        self.setObjectName("offerCard")
        self.index = index
        layout = QVBoxLayout(self)
        layout.setContentsMargins(11, 9, 11, 10)
        layout.setSpacing(5)
        header = QHBoxLayout()
        self.caption = _label(f"候选 {index + 1:02d}", name="eyebrow")
        header.addWidget(self.caption)
        header.addStretch()
        self.verdict = _label("等待候选", muted=True)
        self.verdict.setWordWrap(True)
        header.addWidget(self.verdict)
        layout.addLayout(header)
        self.selector = _combo()
        self.selector.setMinimumWidth(130)
        self.selector.setPlaceholderText("搜索海克斯")
        layout.addWidget(self.selector)
        self.score = _label("—", name="score")
        self.rating = QHBoxLayout()
        self.grade = _label("")
        self.grade.hide()
        self.rating.addWidget(self.grade)
        self.rating.addWidget(self.score)
        self.rating.addStretch()
        self.stats = _label(muted=True)
        self.stats.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.stats.setStyleSheet("font-size: 12px;")
        self.stats.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.rating.addWidget(self.stats, 1)
        layout.addLayout(self.rating)
        self._compact = self._best = False
        self.reasons = _OfferReasons()
        layout.addWidget(self.reasons)
        self.confirm_button = _button("确认已选", self._confirm)
        self.confirm_button.setEnabled(False)
        layout.addWidget(self.confirm_button)
        self.selector.editTextChanged.connect(self.edited)
        self.selector.currentIndexChanged.connect(self.edited)
        self.selector.activated.connect(self.edited)
        self.selector.lineEdit().returnPressed.connect(self.edited)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.width() < 240
        if compact != self._compact:
            self._compact = compact
            if compact:
                self.layout().insertWidget(3, self.stats)
                self.stats.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                self.stats.setText(self.stats.text().replace("\n", "  ·  "))
            else:
                self.rating.addWidget(self.stats, 1)
                self.stats.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.stats.setText(self.stats.text().replace("  ·  ", "\n"))

    def _confirm(self):
        aid = _key(self.selector)
        if aid:
            self.confirm.emit(aid)

    def update_result(self, result: dict | None, selected: set[str], dirty: bool, description="", rarity=""):
        aid = _key(self.selector)
        label, color = RARITY.get(rarity, ("", "#63e5ce"))
        self.caption.setText(f"候选 {self.index + 1:02d}  {label}".rstrip())
        if self.caption.styleSheet() != f"color: {color};":
            self.caption.setStyleSheet(f"color: {color};")
        self.setToolTip(description)
        self.selector.setToolTip(description)
        best = bool(aid and (result or {}).get("verdict") == "best" and not dirty)
        if self._best != best:
            self._best = best
            self.setStyleSheet("QFrame#offerCard { border-color: #4ebba9; background: #132a38; }" if best else "")
            self.verdict.setStyleSheet("color: #63e5ce; font-weight: 600;" if best else "")
        self.confirm_button.setEnabled(bool(aid) and aid not in selected)
        self.confirm_button.setText("已确认" if aid and aid in selected else "确认已选")
        if dirty or not aid:
            self.grade.hide()
            self.score.setText("—")
            self.score.setToolTip("")
            self.verdict.setText("输入中" if dirty else "等待候选")
            self.stats.setText("")
            self.reasons.show_lines(["请从搜索结果中选择海克斯" if dirty else "选择海克斯后立即评分"])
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
        sep = "  ·  " if self._compact else "\n"
        self.stats.setText(f"胜率 {_rate(result.get('win'))}{sep}{_number(result.get('games'))} 人次")
        reasons = result.get("reasons") or []
        hints = result.get("rule_reasons") or []
        visible = hints + [s for s in reasons if s not in hints and not s.startswith("本英雄胜率 ")]
        self.reasons.show_lines(visible[:2])
        self.reasons.setToolTip("\n".join(filter(None, [description, *reasons])))


class MainWindow(QMainWindow):
    HISTORY_EMPTY = "尚未加载战绩。请连接英雄联盟客户端后点击「实时查询战绩」通过本机官方接口实时读取（本软件不缓存、不落盘任何历史战绩）。"
    PAGE_INFO = [
        ("对局推荐", "把当前英雄、候选和已选强化放在一起看。"),
        ("战绩与对手", "通过本机客户端实时查询战绩，在个人档案中复盘本次查询结果。"),
        ("版本数据", "查阅英雄、海克斯和装备排行，探索强化联动。"),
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
        self._offer_drafts = set()
        self._portrait_key = None
        self._item_metadata = None
        self._hero_signature = None
        self._bench_signature = None
        self._manual_bench = []
        self._live_bench = False
        self._augment_signature = None
        self._selected_signature = None
        self._last_offer = None
        self._last_snapshot: dict = {}
        self._history_signature = self._account_owner = None
        self._preview = None
        self._build()
        self.paste_shortcut = QShortcut(QKeySequence("Ctrl+V"), self)
        self.paste_shortcut.setAutoRepeat(False)
        self.paste_shortcut.activated.connect(self._paste_screenshot)
        self.pages.currentChanged.connect(self._sync_paste_shortcut)
        QApplication.instance().focusChanged.connect(self._sync_paste_shortcut)
        self._sync_paste_shortcut()
        self.controller.changed.connect(self.refresh)
        self.controller.message.connect(self.show_message)
        if hasattr(controller, "app_progress_changed"):
            controller.app_progress_changed.connect(self._set_app_progress)
        if hasattr(self.controller, "history_cleared"):
            self.controller.history_cleared.connect(self._clear_history_views)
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
        version_row = QHBoxLayout()
        version_row.setContentsMargins(18, 6, 16, 0)
        self.version_label = _label(muted=True, name="version")
        self.update_link = _button("检查更新", self._open_app_update)
        self.update_link.setObjectName("updateLink")
        version_row.addWidget(self.version_label, 1)
        version_row.addWidget(self.update_link)
        side.addLayout(version_row)
        body.addWidget(sidebar)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(20, 13, 18, 10)
        content_layout.setSpacing(10)
        header = QHBoxLayout()
        self.page_title = _label(self.PAGE_INFO[0][0], name="title")
        self.page_subtitle = _label(self.PAGE_INFO[0][1], muted=True)
        header.addWidget(self.page_title)
        header.addSpacing(10)
        header.addWidget(self.page_subtitle, 1)
        self.data_label = _label("加载本地数据…", muted=True)
        self.data_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(self.data_label)
        content_layout.addLayout(header)
        self.data_update_bar = QFrame()
        self.data_update_bar.setObjectName("dataUpdateBar")
        bar = QHBoxLayout(self.data_update_bar)
        bar.setContentsMargins(14, 6, 8, 6)
        self.data_update_notice = _label(wrap=True)
        self.data_update_now = _button("立即更新数据", lambda: self._invoke("apply_data_update"), primary=True)
        self.data_update_later = _button("稍后", lambda: self._invoke("dismiss_data_update"))
        bar.addWidget(self.data_update_notice, 1)
        bar.addWidget(self.data_update_now)
        bar.addWidget(self.data_update_later)
        self.data_update_bar.hide()
        content_layout.addWidget(self.data_update_bar)
        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_match_page())
        self.pages.addWidget(self._build_history_page())
        self.pages.addWidget(self._build_stats_page())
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
        page.setObjectName("matchPage")
        layout.setSpacing(8)
        top, top_layout = _match_card()
        row = QHBoxLayout()
        row.addWidget(_label("当前英雄"))
        self.hero_portrait = _label()
        self.hero_portrait.setFixedSize(32, 32)
        row.addWidget(self.hero_portrait)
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
        self.bench_toggle = _button("备战席对比", lambda: self._refresh_bench(self._last_snapshot))
        self.bench_toggle.setCheckable(True)
        row.addWidget(self.bench_toggle)
        row.addWidget(_button("预览浮窗", self._preview_overlay))
        row.addWidget(_button("新的一局", self._reset_session))
        top_layout.addLayout(row)
        self.session_label = _label("手动模式 · 可先选择英雄和候选海克斯", muted=True)
        session = QHBoxLayout()
        session.addWidget(self.session_label)
        self.enemy_profile_label = _label(name="connected", wrap=True)
        self.enemy_profile_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.enemy_profile_label.setToolTip("根据已公开的敌方英雄与装备估计，仅供出装参考。")
        session.addWidget(self.enemy_profile_label, 1)
        top_layout.addLayout(session)
        self.rule_notice = _label(name="ruleNotice", wrap=True)
        self.rule_notice.hide()
        top_layout.addWidget(self.rule_notice)
        self.next_item = _label(name="banner", wrap=True)
        top_layout.addWidget(self.next_item)
        layout.addWidget(top)
        self.bench_card = self._build_bench_card()
        layout.addWidget(self.bench_card)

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
        self.scan_button = _button("截图分析", self._choose_image)
        toolbar.addWidget(self.scan_button)
        self.paste_button = _button("粘贴截图", self._paste_screenshot)
        self.paste_button.setToolTip("Ctrl+V · 支持完整游戏截图或截取 1～4 张海克斯卡牌")
        toolbar.addWidget(self.paste_button)
        self.clear_offer_button = _button("清空候选", self._clear_offer)
        self.apply_offer_button = _button("更新推荐", self._apply_offer, primary=True)
        toolbar.addWidget(self.clear_offer_button)
        toolbar.addWidget(self.apply_offer_button)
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
            card.edited.connect(lambda c=card: self._offer_edited(c))
            card_layout.addWidget(card, 1)
        self.cards[3].hide()
        layout.addLayout(card_layout)
        self.advice = _label("选择候选，或开启识别后等待游戏中的海克斯卡牌。", name="banner", wrap=True)
        layout.addWidget(self.advice)

        selected, selected_layout = _match_card()
        confirmed = QHBoxLayout()
        confirmed.addWidget(_label("本局已确认海克斯", name="sectionTitle"))
        self.selected_holder = QWidget()
        self.selected_holder.setObjectName("selectedHolder")
        self.selected_layout = QHBoxLayout(self.selected_holder)
        self.selected_layout.setContentsMargins(0, 0, 0, 0)
        self.selected_layout.setSpacing(8)
        chip_scroll = QScrollArea()
        chip_scroll.setObjectName("chips")
        chip_scroll.setWidgetResizable(True)
        chip_scroll.viewport().setObjectName("chipViewport")
        chip_scroll.setFixedHeight(38)
        chip_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        chip_scroll.setWidget(self.selected_holder)
        confirmed.addWidget(chip_scroll, 1)
        confirmed.addWidget(_label("点击标签撤回", muted=True))
        selected_layout.addLayout(confirmed)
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

        equip, equip_layout = _match_card()
        heading = QHBoxLayout()
        heading.addWidget(_label("装备建议", name="sectionTitle"))
        heading.addWidget(_label("胜率来自统计样本，机制联动仅用于排序", muted=True))
        heading.addStretch()
        self.hide_player_name = QCheckBox("隐藏玩家 ID")
        self.hide_player_name.setChecked(True)
        self.hide_player_name.setToolTip("取消勾选会在图片中显示当前账号的游戏名和标签。")
        heading.addWidget(self.hide_player_name)
        self.share_button = _button("复制套路分享卡", self._share_card)
        self.share_button.setToolTip("复制当前英雄、已确认强化和出装。按住 Shift 点击可另存为 PNG。")
        heading.addWidget(self.share_button)
        equip_layout.addLayout(heading)
        inventory = QHBoxLayout()
        inventory.setSpacing(6)
        self.inventory_edit = QLineEdit(equip)  # Compatibility mirror for ID-based callers.
        self.inventory_edit.hide()
        self.inventory_slots = []
        for index in range(6):
            slot = _button("+", lambda checked=False, i=index: self._inventory_clicked(i))
            slot.setObjectName("inventorySlot")
            slot.setFixedSize(40, 40)
            slot.setIconSize(QSize(32, 32))
            self.inventory_slots.append(slot)
            inventory.addWidget(slot)
        inventory.addSpacing(4)
        self.item_picker = _combo()
        self.item_picker.setAccessibleName("装备搜索")
        self.item_picker.setMinimumWidth(146)
        self.item_picker.lineEdit().setPlaceholderText("搜索装备名称或 ID")
        inventory.addWidget(self.item_picker, 1)
        self.add_item_button = _button("添加装备", self._add_item)
        self.clear_items_button = _button("清空装备", lambda: self._invoke("set_items", []))
        inventory.addWidget(self.add_item_button)
        inventory.addWidget(self.clear_items_button)
        inventory.addSpacing(8)
        inventory.addWidget(_label("金币"))
        self.gold_input = QSpinBox()
        self.gold_input.setButtonSymbols(QSpinBox.ButtonSymbols.PlusMinus)
        self.gold_input.setRange(0, 999999)
        self.gold_input.setFixedWidth(104)
        self.gold_input.setKeyboardTracking(False)
        self._gold_timer = QTimer(self)
        self._gold_timer.setSingleShot(True)
        self._gold_timer.setInterval(300)
        self._gold_timer.timeout.connect(self._apply_gold)
        self.gold_input.valueChanged.connect(lambda: self._gold_timer.start())
        self.gold_input.editingFinished.connect(self._finish_gold_input)
        inventory.addWidget(self.gold_input)
        equip_layout.addLayout(inventory)
        self.equipment_table = DataTable(["装备", "合成与金币", "静等时间", "参考胜率", "样本", "依据", "建议理由"])
        self.equipment_table.setSortingEnabled(False)
        self.equipment_table.setIconSize(QSize(28, 28))
        self.equipment_table.verticalHeader().setDefaultSectionSize(42)
        self.equipment_table.setMinimumHeight(298)
        for col, width in enumerate([177, 194, 84, 79, 88, 78]):
            self.equipment_table.setColumnWidth(col, width)
        self.equipment_table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Fixed)
        self.equipment_empty = _label(muted=True)
        equip_layout.addWidget(self.equipment_empty)
        equip_layout.addWidget(self.equipment_table)
        equip_layout.addWidget(_label(
            f"静等时间按每秒约 {PASSIVE_GOLD_PER_SECOND:g} 金估算，首笔按第 {FIRST_GOLD_TICK} 秒计。"
            "未获取游戏时间时按已开始跳钱估算。额外收入到账后再更新。", muted=True, wrap=True))
        layout.addWidget(equip)
        layout.addStretch()
        return page

    def _build_bench_card(self):
        frame, layout = _match_card()
        head = QHBoxLayout()
        head.addWidget(_label("选人阶段 · 备战席英雄对比", name="sectionTitle"))
        self.bench_info = _label(muted=True)
        head.addWidget(self.bench_info)
        head.addStretch()
        self.bench_picker = _combo()
        self.bench_picker.setMinimumWidth(168)
        self.bench_picker.setAccessibleName("搜索对比英雄")
        self.bench_picker.lineEdit().returnPressed.connect(self._add_bench_hero)
        self.bench_add = _button("加入对比", self._add_bench_hero)
        self.bench_clear = _button("清空", self._clear_bench)
        for control in (self.bench_picker, self.bench_add, self.bench_clear):
            head.addWidget(control)
        layout.addLayout(head)
        table = self.bench_table = DataTable(["英雄", "胜率", "排名", "评级", "核心海克斯 · 至少 250 局", "本地推荐"])
        table.setSortingEnabled(False)
        table.setIconSize(QSize(32, 32))
        table.verticalHeader().setDefaultSectionSize(46)
        table.horizontalHeader().setStretchLastSection(False)
        table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        for index, width in ((0, 148), (1, 74), (2, 64), (3, 56), (5, 120)):
            table.setColumnWidth(index, width)
        table.horizontalHeaderItem(3).setToolTip("以 50% 为基准，结合胜率的 95% Wilson 区间分为 S、A、B、C、D 档。")
        layout.addWidget(table)
        self.bench_empty = _label(muted=True, wrap=True)
        layout.addWidget(self.bench_empty)
        frame.hide()
        return frame

    def _add_bench_hero(self):
        hid = _key(self.bench_picker)
        current = self._last_snapshot["context"].get("champion_id")
        if not hid:
            self.show_message("请从搜索结果中选择对比英雄。")
        elif hid == current or hid in self._manual_bench:
            self.show_message("这位英雄已在对比中。")
        elif len(self._manual_bench) >= 16:
            self.show_message("最多可添加 16 位对比英雄，请先清空再添加。")
        else:
            self._manual_bench.append(hid)
            self.bench_picker.setCurrentIndex(0)
            self._refresh_bench(self._last_snapshot)

    def _clear_bench(self):
        self._manual_bench.clear()
        self._refresh_bench(self._last_snapshot)

    def _select_bench_hero(self, hid):
        if not self._live_bench and hid in self._manual_bench:
            previous = self._last_snapshot["context"].get("champion_id")
            self._manual_bench.remove(hid)
            if previous and previous not in self._manual_bench:
                self._manual_bench.append(previous)
        self._resume_offer_sync()
        self._invoke("set_hero", hid)
        if self._last_snapshot["context"].get("champion_id") == hid:
            self.show_message("已切换助手推荐英雄。游戏内的选择需自行操作。")

    def _refresh_bench(self, snap):
        context = snap.get("context") or {}
        current = context.get("champion_id")
        live_ids = context.get("bench_champion_ids") or []
        live = context.get("phase") == "champ_select" and bool(current or live_ids)
        if live != self._live_bench:
            self._live_bench = live
            self._manual_bench.clear()
            self.bench_toggle.setChecked(live)
        self.bench_card.setVisible(self.bench_toggle.isChecked())
        if not self.bench_toggle.isChecked():
            return
        ids = live_ids if live else self._manual_bench
        data = snap.get("data") or {}
        key = (live, current, tuple(ids), context.get("band"), data.get("patch"), data.get("seq"),
               data.get("static_patch"), self.devicePixelRatioF())
        if key == self._bench_signature:
            return
        for control in (self.bench_picker, self.bench_add, self.bench_clear):
            control.setVisible(not live)
        self.bench_clear.setEnabled(bool(self._manual_bench))
        self.bench_info.setText(self.band_combo.currentText() + (" · 含队友已选，仅切换助手推荐" if live else ""))
        catalog = self.controller.catalog
        with catalog.lock, catalog.store._lock:
            rows = compare_champ_select(catalog, {**context, "bench_champion_ids": ids})
        self._bench_signature = key
        self.bench_empty.setVisible(not rows)
        self.bench_empty.setText("当前分段暂无可比较的英雄数据。" if live or ids or current else
                                 "选择当前英雄，或在右侧搜索英雄加入对比。")
        table = self.bench_table
        table.setVisible(bool(rows))
        table.populate(rows, [
            ("name", None), ("win_rate", _rate), ("rank", lambda n: f"#{n}"), ("tier_grade", None),
            ("top_augments", lambda items: " · ".join(a["name"] for a in items) or "暂无足够样本"),
        ])
        for i, hero in enumerate(rows):
            hid = hero["id"]
            name = table.item(i, 0)
            name.setIcon(QIcon(_portrait(hid, self.devicePixelRatioF())))
            name.setToolTip(f"{hero['name']} · {hero['title']}")
            table.item(i, 1).setToolTip(f"{_number(hero['games'])} 局 · {_rate(hero['win_rate'])}")
            table.item(i, 4).setToolTip("\n".join(
                f"{a['name']}  {RARITY.get(a['rarity'], ('',))[0]}  {_rate(a['win_rate'])}"
                for a in hero["top_augments"]))
            if hero["is_current"]:
                for col in range(5):
                    table.item(i, col).setForeground(QColor("#78f0d9"))
                action = _label("当前英雄", name="connected")
                action.setAlignment(Qt.AlignCenter)
            else:
                action = _button("设为当前英雄", lambda checked=False, h=hid: self._select_bench_hero(h))
                action.setToolTip(f"只将助手的推荐切换为{hero['name']}，不会操作游戏。")
            table.setCellWidget(i, 5, action)
        height = table.verticalHeader().defaultSectionSize() * min(6, len(rows))
        table.setFixedHeight(table.horizontalHeader().sizeHint().height() + height + 2 * table.frameWidth())
        table.scrollToTop()

    def _build_history_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        tabs = QHBoxLayout()
        self.history_tabs = []
        for i, name in enumerate(("历史战绩", "本局对手", "这场的对手", "个人档案")):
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
        self._history_player = None
        self._filter_history_text = True
        self.history_query = QLineEdit()
        self.history_query.setClearButtonEnabled(True)
        self.history_query.setPlaceholderText("输入完整 姓名#标签 向客户端实时查询（留空查询当前登录账号）；也可筛选下方当前结果")
        self.history_sync = _button("实时查询战绩", lambda: self._invoke(
            "refresh_history", self._history_player or self.history_query.text().strip()), primary=True)
        self.history_query.returnPressed.connect(self.history_sync.click)
        toolbar.addWidget(self.history_query, 1)
        toolbar.addWidget(self.history_sync)
        layout.addLayout(toolbar)
        self.history_empty = _label(self.HISTORY_EMPTY, name="banner", wrap=True)
        layout.addWidget(self.history_empty)
        self.history_table = DataTable(["玩家", "英雄", "结果", "K / D / A", "时间", "大区", "对局"])
        self.history_table.sortByColumn(4, Qt.SortOrder.DescendingOrder)
        for col, width in enumerate([145, 94, 65, 96, 150, 86, 100]):
            self.history_table.setColumnWidth(col, width)
        self.history_table.itemSelectionChanged.connect(self._show_history_detail)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.history_table)
        self.history_views = QTabWidget()
        self.history_views.setStyleSheet("""
            QTabWidget::pane { border: none; }
            QTabBar::tab { background: #111d30; color: #91a4bd; padding: 7px 16px; }
            QTabBar::tab:selected { background: #183b42; color: #63e5ce; border-bottom: 2px solid #63e5ce; }
        """)
        self.history_details = MatchDetails()
        self.history_details.playerClicked.connect(self._open_history_player)
        self.history_details.setPlainText("选择一条战绩查看参与者和结算信息。")
        self.history_views.addTab(self.history_details, "对局详情")
        parties, parties_layout = _card(note="仅基于当前实时读取的近 20 场战绩即时计算，不落盘缓存；历史同队不等于本局组队。")
        self.premade_table = DataTable(["玩家关系", "同队场次", "最近时间"])
        self.premade_table.setColumnWidth(0, 215)
        self.premade_table.setColumnWidth(1, 90)
        self.premade_table.itemSelectionChanged.connect(self._show_premade_detail)
        parties_layout.addWidget(self.premade_table)
        self.premade_evidence = _label("暂无足够的共同对局证据。", muted=True, wrap=True)
        parties_layout.addWidget(self.premade_evidence)
        self.history_views.addTab(parties, "近期同队证据")
        split.addWidget(self.history_views)
        split.setSizes([165, 445])
        layout.addWidget(split, 1)
        self._history_timer = QTimer(self)
        self._history_timer.setSingleShot(True)
        self._history_timer.setInterval(250)
        self._history_timer.timeout.connect(self._refresh_history)
        self.history_query.textChanged.connect(self._history_search_changed)
        rivals = QWidget()
        self.history_stack.addWidget(rivals)
        column = QVBoxLayout(rivals)
        column.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.rival_heading = _label("已公开的对手", name="sectionTitle")
        self.rival_sync = _button("实时查询全部对手", self._sync_rivals, primary=True)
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
        self.rival_single = _button("刷新该玩家", self._sync_one)
        line.addWidget(self.rival_single)
        column.addLayout(line)
        self.rival_hint = _label(muted=True, wrap=True)
        column.addWidget(self.rival_hint)
        self.rival_matches = DataTable(["时间", "英雄", "结果", "K / D / A", "队列", "对局号"])
        for col, width in enumerate((180, 125, 95, 128, 142, 140)):
            self.rival_matches.setColumnWidth(col, width)
        self.rival_matches.setSortingEnabled(False)
        column.addWidget(self.rival_matches, 6)
        from .archive_view import PersonalArchive
        self.archive = PersonalArchive()
        self.archive.all_queues.clicked.connect(self._refresh_history)
        self.history_stack.addWidget(self.archive)
        return page

    def _build_stats_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        filters = QGridLayout()
        filters.setVerticalSpacing(4)
        filters.setHorizontalSpacing(12)
        self.stats_kind = QComboBox()
        for name, value in [("英雄排行", "heroes"), ("海克斯排行", "augments"),
                            ("装备排行", "items"), ("联动图鉴", "atlas")]:
            self.stats_kind.addItem(name, value)
        self.stats_kind.setMinimumWidth(130)
        self.stats_band = QComboBox()
        for i in range(self.band_combo.count()):
            self.stats_band.addItem(self.band_combo.itemText(i), self.band_combo.itemData(i))
        self.stats_band.setMinimumWidth(114)
        self.stats_hero = _combo()
        self.stats_hero.setEnabled(False)
        self._stats_hero_signature = None
        self.stats_query = QLineEdit()
        self.stats_query.setPlaceholderText("搜索名称或 ID")
        self.stats_query.setClearButtonEnabled(True)
        self._ranking_filters = []
        for col, (title, control) in enumerate([
            ("浏览类型", self.stats_kind), ("分段筛选", self.stats_band),
            ("英雄范围", self.stats_hero), ("榜内搜索", self.stats_query),
        ]):
            caption = _label(title, muted=True)
            filters.addWidget(caption, 0, col)
            if control in (self.stats_hero, self.stats_query):
                self._ranking_filters.extend((caption, control))
            control.setAccessibleName(title)
            filters.addWidget(control, 1, col)
        self.stats_check_data = _button("检查数据库更新", lambda: self._invoke("check_data_update"))
        filters.addWidget(self.stats_check_data, 1, 4)
        filters.setColumnStretch(2, 3)
        filters.setColumnStretch(3, 2)
        layout.addLayout(filters)
        self.stats_note = _label(name="banner", wrap=True)
        layout.addWidget(self.stats_note)
        self.stats_table = DataTable(["名称", "ID", "胜率", "样本", "稀有度", "口径 / 说明"])
        self.stats_table.setIconSize(QSize(28, 28))
        self.stats_table.verticalHeader().setDefaultSectionSize(42)
        self.stats_table.sortByColumn(2, Qt.SortOrder.DescendingOrder)
        for col, width in enumerate([210, 85, 100, 130, 96]):
            self.stats_table.setColumnWidth(col, width)
        self.stats_table.setColumnHidden(4, True)
        self.stats_table.cellDoubleClicked.connect(self._open_atlas_row)
        layout.addWidget(self.stats_table, 1)
        self.stats_empty = _label("暂无匹配结果。", muted=True)
        layout.addWidget(self.stats_empty)
        from .atlas_view import AtlasView
        self.atlas = AtlasView(getattr(self.controller, "catalog", None))
        self.atlas.hero_requested.connect(self._open_hero_stats)
        layout.addWidget(self.atlas, 1)
        self.atlas.hide()
        self._stats_timer = QTimer(self)
        self._stats_timer.setSingleShot(True)
        self._stats_timer.setInterval(180)
        self._stats_timer.timeout.connect(self._refresh_stats)
        self.stats_kind.currentIndexChanged.connect(self._stats_kind_changed)
        self.stats_band.currentIndexChanged.connect(self._refresh_stats)
        self.stats_hero.currentIndexChanged.connect(self._refresh_stats)
        self.stats_hero.lineEdit().editingFinished.connect(self._finish_stats_hero)
        self.stats_query.textChanged.connect(lambda: self._stats_timer.start())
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
        self.auto_opponents = QCheckBox("观察期间通过本机客户端接口自动实时查询已公开对手的近 10 场战绩（不落盘缓存）")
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
        self.hotkeys_enabled = QCheckBox("启用局内无焦点快捷键（观察期间：Alt+1~4 记录选牌、Alt+Z 撤回、Alt+H 折叠浮窗）")
        self.hotkeys_enabled.clicked.connect(lambda checked: self._invoke("set_hotkeys_enabled", checked))
        ol.addWidget(self.hotkeys_enabled)
        self.observation_detail = _label("屏幕识别尚未启动。", muted=True)
        ol.addWidget(self.observation_detail)
        layout.addWidget(observation)
        data, dl = _card("统计与资料", "启动时仅检查版本清单，确认后才下载。选人和对局期间保持当前快照。")
        self.data_detail = _label("正在读取本地数据…", muted=True, wrap=True)
        dl.addWidget(self.data_detail)
        dr = QHBoxLayout()
        dr.addWidget(_label("启动检查频率"))
        self.data_check_mode = QComboBox()
        for text, mode in (("每天首次启动", "daily"), ("每次启动", "startup"), ("仅手动检查", "manual")):
            self.data_check_mode.addItem(text, mode)
        self.data_check_mode.setAccessibleName("启动检查频率")
        self.data_check_mode.currentIndexChanged.connect(
            lambda: self._invoke("set_data_check_mode", self.data_check_mode.currentData()))
        dr.addWidget(self.data_check_mode)
        self.check_data_button = _button("检查最新数据", lambda: self._invoke("check_data_update"))
        self.apply_data_button = _button("下载并应用新数据库", lambda: self._invoke("apply_data_update"), primary=True)
        dr.addWidget(self.check_data_button)
        dr.addWidget(self.apply_data_button)
        dr.addStretch()
        dl.addLayout(dr)
        self.data_check_status = _label(wrap=True)
        dl.addWidget(self.data_check_status)
        layout.addWidget(data)
        self.app_update_card, al = _card("软件版本与更新")
        self.app_version = _label(muted=True)
        self.app_update_status = _label(wrap=True)
        self.app_progress = QProgressBar()
        self.app_progress.setRange(0, 100)
        self.app_progress.setTextVisible(False)
        self.app_progress.setFixedHeight(8)
        self.app_progress_text = _label(muted=True)
        for control in (self.app_version, self.app_update_status, self.app_progress, self.app_progress_text):
            al.addWidget(control)
        actions = QHBoxLayout()
        self.check_app_button = _button("检查软件更新", lambda: self._invoke("check_app_update"))
        self.download_app_button = _button("下载更新", lambda: self._invoke("download_app_update"), primary=True)
        self.cancel_app_button = _button("取消下载", lambda: self._invoke("cancel_app_download"))
        self.restart_button = _button("立即重启并应用更新", lambda: self._invoke("restart_to_update"), primary=True)
        self.release_button = _button("打开 GitHub 发布页", lambda: QDesktopServices.openUrl(QUrl(RELEASE_PAGE)))
        for button in (self.check_app_button, self.download_app_button, self.cancel_app_button,
                       self.restart_button, self.release_button):
            actions.addWidget(button)
        actions.addStretch()
        al.addLayout(actions)
        layout.addWidget(self.app_update_card)
        about, al = _card("个人研究版")
        al.addWidget(_label("基于 AramHex 的公开代码与聚合统计扩展。玩家战绩仅实时展示，不落盘缓存。\n本工具与腾讯、Riot Games 无官方关联。统计推荐不能替代当前阵容与实际对局判断。", muted=True, wrap=True))
        layout.addWidget(about)
        layout.addStretch()
        return page

    def _open_app_update(self):
        self.navigation.setCurrentRow(3)
        state = self._last_snapshot.get("app_update", {})
        if not (state.get("release") or {}).get("sha256") and not self._last_snapshot.get("offline"):
            self._invoke("check_app_update")
        self.pages.currentWidget().ensureWidgetVisible(self.app_update_card)

    def _refresh_updates(self, snap):
        offline = bool(snap.get("offline"))
        data = snap.get("data_update", {})
        with QSignalBlocker(self.data_check_mode):
            self.data_check_mode.setCurrentIndex(self.data_check_mode.findData(data.get("mode", "daily")))
        pending = data.get("pending_data_update")
        applying = data.get("applying", False)
        busy = offline or data.get("checking", False) or applying
        self.stats_check_data.setEnabled(not busy)
        self.check_data_button.setEnabled(not busy)
        self.data_update_bar.setVisible(bool(pending and not data.get("dismissed")))
        self.apply_data_button.setVisible(bool(pending))
        day = data.get("last_data_check_day")
        lines = ["上次检查 " + day if day else "尚未检查数据更新"]
        if pending:
            size = pending["total_bytes"] / 2**20
            notice = (f"发现新版海斗数据库：Patch {pending['patch']} · 第 {pending['seq']} 期"
                      f"（截至 {pending['date'][:10]}，约 {size:.1f} MiB）")
            if data.get("held"):
                notice += "  请赛后更新。"
            lines.append(notice)
            self.data_update_notice.setText(notice)
        self.data_update_now.setText("正在更新…" if applying else "立即更新数据")
        for button in (self.data_update_now, self.apply_data_button):
            button.setEnabled(bool(pending and not busy and not data.get("held")))
            button.setToolTip("选人和对局期间暂停更新" if data.get("held") else "")
        if offline:
            lines.append("离线模式不检查更新。")
        elif data.get("status"):
            lines.append(data["status"])
        self.data_check_status.setText("\n".join(lines))

        app = snap.get("app_update", {})
        release = app.get("release") or {}
        downloading, ready = app.get("downloading", False), app.get("ready", False)
        checking = app.get("checking", False)
        mode = "独立单文件版" if app.get("frozen") else "源码运行模式"
        self.app_version.setText(f"当前版本 v{snap.get('version')}  ·  {mode}")
        self.update_link.setText("可更新" if release.get("sha256") else "检查更新")
        self.update_link.setToolTip(f"查看 v{release['version']}" if release else "前往连接与设置，检查软件更新")
        details = []
        if release:
            details.append(f"新版 v{release['version']}  ·  {release['size'] / 2**20:.1f} MiB")
            if release.get("notes"):
                details.append(release["notes"])
        details.append("离线模式不检查更新。" if offline else app.get("status", ""))
        block = app.get("restart_block", "")
        if block and (ready or not app.get("frozen")):
            details.append(block)
        self.app_update_status.setText("\n".join(details))
        self.check_app_button.setEnabled(not (offline or checking or downloading))
        self.check_app_button.setText("正在检查…" if checking else "检查软件更新")
        self.download_app_button.setVisible(bool(release and not downloading and not ready))
        self.download_app_button.setEnabled(bool(release.get("sha256") and not checking and not offline))
        self.cancel_app_button.setVisible(downloading)
        self.cancel_app_button.setEnabled(not app.get("cancelling"))
        self.app_progress.setVisible(downloading)
        self.app_progress_text.setVisible(downloading)
        if downloading:
            self._set_app_progress(app["downloaded"], release["size"])
        self.restart_button.setVisible(ready)
        self.restart_button.setEnabled(ready and not block and not checking)
        self.restart_button.setToolTip(block)

    def _set_app_progress(self, done, total):
        percent = done * 100 // total
        self.app_progress.setValue(percent)
        self.app_progress_text.setText(f"已下载 {done / 2**20:.1f} / {total / 2**20:.1f} MiB · {percent}%")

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
        if self._last_snapshot.get("account"):
            self.navigation.setCurrentRow(3)
        else:
            self.connect_button.click()

    def _clipboard_png(self, image, hint):
        if image.width() * image.height() > 24_000_000:
            self.show_message("图片过大，" + hint)
            return
        data = QByteArray()
        buf = QBuffer(data)
        ok = buf.open(QIODevice.WriteOnly) and image.save(buf, "PNG")
        buf.close()
        if not ok:
            self.show_message("无法读取剪贴板图片，请重新截图。")
            return
        return bytes(data)

    def _sync_paste_shortcut(self, *_):
        focus = QApplication.focusWidget()
        editing = (isinstance(focus, (QLineEdit, QAbstractSpinBox, QPlainTextEdit, QTextEdit))
                   or isinstance(focus, QComboBox) and focus.isEditable())
        self.paste_shortcut.setEnabled(self.pages.currentIndex() == 0 and not editing)

    def _paste_screenshot(self):
        if self._last_snapshot.get("scan_busy"):
            self.show_message("正在识别上一张截图，请稍候。")
            return
        image = QApplication.clipboard().image()
        if image.isNull():
            self.show_message("剪贴板中没有图片。可用 Win+Shift+S 截取海克斯卡牌后再粘贴。")
            return
        data = self._clipboard_png(image, "请缩小范围，只截取候选卡牌。")
        if data:
            self._resume_offer_sync()
            self._invoke("scan_clipboard_image", data)

    def _share_card(self):
        from .share_card import render_share_card

        snap = self._last_snapshot
        context = snap.get("context") or {}
        if not context.get("champion_id"):
            self.show_message("请先选择英雄再生成分享卡。")
            return
        hide = self.hide_player_name.isChecked() or not (snap.get("account") or {}).get("name")
        save = bool(QApplication.keyboardModifiers() & Qt.ShiftModifier)
        image = render_share_card(snap, hide_player_name=hide)
        privacy = "（已脱敏玩家 ID）" if hide else "（包含玩家 ID）"
        if save:
            path, _ = QFileDialog.getSaveFileName(self, "保存套路分享卡", "海斗助手-套路分享卡.png", "PNG 图片 (*.png)")
            if not path:
                return
            if not path.lower().endswith(".png"):
                path += ".png"
            if not image.save(path, "PNG"):
                self.show_message("分享卡保存失败，请检查保存位置是否可写。")
                return
            self.show_message("已保存本局套路分享卡" + privacy)
        else:
            QApplication.clipboard().setImage(image)
            self.show_message("已复制本局套路分享卡到剪贴板" + privacy)

    def _refresh_account(self, snap):
        account = snap.get("account") or {}
        owner = (account.get("id"), account.get("region"))
        if owner != self._account_owner:
            self.hide_player_name.setChecked(True)
            if self.history_mode == 2:
                self._switch_history(0)
            self._account_owner = owner
        name = account.get("name") or "未连接客户端"
        self.account_name.setText(self.account_name.fontMetrics().elidedText(name, Qt.ElideRight, 192))
        self.account_name.setToolTip(name)
        self.account_meta.setText(_account_line(account) if account else "离线模式" if snap.get("offline") else "等待游戏大厅")
        self.account_button.setText("连接与设置" if account
                                    else "正在连接…" if snap.get("connecting") else "连接客户端")
        self.account_button.setEnabled(not (snap.get("offline") or snap.get("connecting")))
        self.auto_connect.setChecked(snap.get("auto_connect", True))
        self.auto_opponents.setChecked(snap.get("auto_opponents", True))
        self.hotkeys_enabled.setChecked(snap.get("hotkeys_enabled", True))
        self.auto_connect.setEnabled(not snap.get("offline"))
        self.auto_opponents.setEnabled(not snap.get("offline"))

    def _change_page(self, index):
        leaving_history = self.pages.currentIndex() == 1 and index != 1
        self.pages.setCurrentIndex(index)
        if leaving_history and hasattr(self.controller, "dismiss_history"):
            self._clear_history_views()
            self.controller.dismiss_history()
        self.page_title.setText(self.PAGE_INFO[index][0])
        self.page_subtitle.setText(self.PAGE_INFO[index][1])
        self._refresh_active_page()

    def show_message(self, text: str):
        self.toast.setText(str(text))

    @property
    def _offers_dirty(self):
        return bool(self._offer_drafts)

    def _resume_offer_sync(self):
        # Controller operations can emit changed synchronously, even for the
        # same slots. Drop the local draft before invoking them.
        self._offer_drafts.clear()
        self._last_offer = None

    def _reset_session(self):
        self._manual_bench.clear()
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

    def _offer_edited(self, card):
        if self._refreshing:
            return
        combo = card.selector
        if combo.currentText() != combo.itemText(combo.currentIndex()):
            text = combo.currentText().strip()
            index = combo.findData(text) if text.isdigit() else combo.findText(text)
            if index < 0:
                self._offer_drafts.add(card.index)
                card.update_result(None, set(), True)
                return
            with QSignalBlocker(combo):
                combo.setCurrentIndex(index)
                combo.setEditText(combo.itemText(index))
        was_draft = card.index in self._offer_drafts
        self._offer_drafts.discard(card.index)
        if not self._commit_selectors() and was_draft:
            self._refresh_cards(self._last_snapshot)

    def _commit_selectors(self, *, force=False):
        count = self.card_count.currentData()
        ids = [_key(card.selector) or None for card in self.cards[:count]]
        if not any(ids):
            ids = []
        # Qt can send editTextChanged, currentIndexChanged and activated for
        # one choice. Keep just one rating pass and one offer identity.
        if not force and tuple(x or "" for x in ids) == self._last_offer:
            return False
        self._invoke("set_offer", ids)
        return True

    def _count_changed(self, *_):
        four = self.card_count.currentData() == 4
        self.cards[3].setVisible(four)
        self.offer_title.setText("海克斯四选一" if four else "海克斯三选一")
        if not self._refreshing:
            self._offer_drafts.discard(3)
            with QSignalBlocker(self.cards[3].selector):
                self.cards[3].selector.setCurrentIndex(0)
                self.cards[3].selector.setEditText(self.cards[3].selector.itemText(0))
            self._commit_selectors()

    def _apply_offer(self):
        if not any(_key(c.selector) for c in self.cards[:self.card_count.currentData()]):
            self.show_message("请至少选择一个海克斯候选。")
            return
        self._commit_selectors(force=True)

    def _clear_offer(self):
        self._resume_offer_sync()
        self._invoke("set_offer", [])

    def _remember_offer(self, card):
        group = self._last_snapshot.get("context", {}).get("last_offer") or {}
        card.confirm_button.setProperty("pressedOffer", group.get("id"))

    def _confirm_card(self, index, aid):
        pressed_id = self.cards[index].confirm_button.property("pressedOffer")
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

    def _add_item(self):
        items = list(self._last_snapshot["context"].get("items", []))
        if len(items) >= 6:
            return
        text = self.item_picker.currentText().strip()
        iid = _key(self.item_picker)
        if not iid:
            if text in self._item_metadata:
                iid = text
            else:
                matches = [key for key, row in self._item_metadata.items() if row.get("name") == text]
                if len(matches) == 1:
                    iid = matches[0]
        if not iid:
            self.show_message("请从下拉列表选择装备，或输入完整名称、装备 ID。")
            return
        self.item_picker.setCurrentIndex(self.item_picker.findData(iid))
        self._invoke("set_items", items + [iid])

    def _inventory_clicked(self, index):
        items = list(self._last_snapshot["context"].get("items", []))
        if index >= len(items):
            self.item_picker.setFocus()
            self.item_picker.lineEdit().selectAll()
            self.item_picker.showPopup()
            return
        items.pop(index)
        self._invoke("set_items", items)

    def _apply_gold(self):
        self._gold_timer.stop()
        value = self.gold_input.value()
        if not self._refreshing and value != int(self._last_snapshot["context"].get("gold") or 0):
            self._invoke("set_gold", value)

    def _finish_gold_input(self):
        if self._gold_timer.isActive():
            self._apply_gold()
        else:
            # The live balance can advance while this field merely has focus.
            # Leaving it untouched must not write an older value back.
            self._sync_gold(self._last_snapshot.get("context") or {})

    def _sync_gold(self, context):
        with QSignalBlocker(self.gold_input):
            self.gold_input.setValue(int(context.get("gold") or 0))

    def _apply_inventory(self):
        self._gold_timer.stop()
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
        if (self._last_snapshot.get("context") or {}).get("session_id") != (snap.get("context") or {}).get("session_id"):
            self._resume_offer_sync()
            self.hide_player_name.setChecked(True)
            self._gold_timer.stop()
            self._sync_gold(snap.get("context") or {})
        if snap.get("history_busy") and not self._last_snapshot.get("history_busy"):
            self._clear_history_views(new_query=True)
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
        self.version_label.setText(f"v{snap.get('version', '0.1')} · 个人研究版")
        self._refresh_updates(snap)
        date = str(data.get("date") or "—")[:16].replace("T", " ")
        self.data_label.setText(f"PATCH {data.get('patch', '—')}  ·  第 {data.get('seq', '—')} 期\n数据截至 {date}")
        self.data_detail.setText(f"来源：{data.get('source', 'AramHex 公开统计')}\n版本：{data.get('patch', '—')} · 第 {data.get('seq', '—')} 期\n截至：{data.get('date', '—')}")
        self.sidebar_status.setText(str(snap.get("status_text") or "手动模式可用"))
        self.connection_detail.setText("\n".join(f"{label}：{self._status_text(connection.get(key))}" for key, label in [("lcu", "游戏客户端"), ("live", "对局数据")]))
        if snap.get("account"):
            account = snap["account"]
            self.connection_detail.setText(f"当前玩家：{account.get('name', '—')}  ·  {_account_line(account)}\n" + self.connection_detail.text())
        self.observation_detail.setText(f"屏幕识别：{self._status_text(connection.get('ocr'))}")
        scanning = snap.get("scan_busy", False)
        self.scan_button.setEnabled(not scanning)
        self.paste_button.setEnabled(not scanning)
        self.scan_button.setText("识别中…" if scanning else "截图分析")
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
        self.history_sync.setToolTip("" if can_sync else "请先在「连接与设置」连接客户端后实时查询战绩。")
        heroes = snap.get("heroes") or []
        hero_options = [(str(h["id"]), f"{h.get('name', h['id'])} · {h.get('title', '')}".rstrip(" ·")) for h in heroes]
        signature = tuple(hero_options)
        hid = str(context.get("champion_id") or "")
        self.share_button.setEnabled(bool(hid))
        if signature != self._hero_signature:
            self._replace_options(self.hero_combo, hero_options, "搜索并选择英雄", hid)
            self._replace_options(self.bench_picker, hero_options, "搜索对比英雄")
            self._hero_signature = signature
        elif not self.hero_combo.hasFocus() and not self.hero_combo.lineEdit().hasFocus():
            i = self.hero_combo.findData(hid)
            if i >= 0 and i != self.hero_combo.currentIndex():
                self.hero_combo.setCurrentIndex(i)
        portrait_key = hid, self.hero_portrait.devicePixelRatioF()
        if portrait_key != self._portrait_key:
            self._portrait_key = portrait_key
            self.hero_portrait.setPixmap(_portrait(*portrait_key))
        b = self.band_combo.findData(context.get("band") or "all")
        if b >= 0:
            self.band_combo.setCurrentIndex(b)
        self._refresh_bench(snap)
        self._sync_stats_filters(context, signature)
        choices = snap.get("augment_choices") or []
        aug_options = [(str(a["id"]), str(a.get("name") or a["id"])) for a in choices]
        aug_sig = tuple((a["id"], a.get("name"), a.get("rarity")) for a in choices)
        if aug_sig != self._augment_signature:
            for combo in [self.add_augment] + [c.selector for c in self.cards]:
                self._replace_options(combo, aug_options, "搜索海克斯")
            self._augment_signature = aug_sig
            self._rarities = {str(a["id"]): a.get("rarity") for a in choices}
            self._last_offer = None
        group = context.get("last_offer") or {}
        offer = tuple(str(x) if x else "" for x in (context.get("offer") or group.get("slots") or []))
        if offer != self._last_offer:
            self._last_offer = offer
            four = len(offer) == 4 or 3 in self._offer_drafts or (not offer and self.card_count.currentData() == 4)
            self.card_count.setCurrentIndex(1 if four else 0)
            self.cards[3].setVisible(four)
            for i, card in enumerate(self.cards):
                if i in self._offer_drafts:
                    continue
                idx = card.selector.findData(offer[i] if i < len(offer) else "")
                card.selector.setCurrentIndex(max(0, idx))
                card.selector.setEditText(card.selector.itemText(card.selector.currentIndex()))
        selected = snap.get("selected") or [{"id": aid, "name": aid} for aid in context.get("confirmed_augments", [])]
        extras = context.get("extra_augments", {})
        self.roll_button.setVisible(bool(pending_transmute(context)))
        catalog = getattr(self.controller, "catalog", None)
        selected_sig = (tuple((str(a["id"]), a.get("name"), a.get("rarity") or self._rarities.get(str(a["id"])),
                               augment_description(catalog, a["id"])) for a in selected), tuple(extras.items()))
        if selected_sig != self._selected_signature:
            self._selected_signature = selected_sig
            while self.selected_layout.count():
                child = self.selected_layout.takeAt(0)
                if child.widget():
                    child.widget().hide()
                    child.widget().deleteLater()
            if not selected:
                self.selected_layout.addWidget(_label("尚未确认任何海克斯", muted=True))
            for aid, name, rarity, description in selected_sig[0]:
                prefix = "＋" if aid in extras else ""
                color = "#d3bcff" if prefix else RARITY.get(rarity, ("", "#63e5ce"))[1]
                tint = QColor(color)
                chip = _button(f"{prefix}{name or aid}  ×", lambda checked=False, x=aid: self._invoke("remove_augment", x))
                chip.setProperty("chip", True)
                chip.setStyleSheet(f"QPushButton {{ color: {color}; border-color: {color}; "
                                   f"background: rgba({tint.red()}, {tint.green()}, {tint.blue()}, 24); }}"
                                   "QPushButton:hover { background: #35465b; }")
                undo = "撤回这条记录及其质变结果" if aid in extras.values() else "撤回这条已选记录"
                chip.setToolTip("\n".join(filter(None, [description, undo])))
                self.selected_layout.addWidget(chip)
            self.selected_layout.addStretch()
        self._refresh_cards(snap)
        phase = {"ingame": "对局中", "client": "客户端", "idle": "手动模式", "manual": "手动模式",
                 "champ_select": "选英雄", "ChampSelect": "选英雄"}.get(context.get("phase"), context.get("phase") or "手动模式")
        self.session_label.setText(f"{phase}  ·  等级 {context.get('level') or '—'}  ·  游戏时间 {self._game_time(context.get('game_time'))}  ·  已确认 {len(selected)} 个强化")
        summary = (snap.get("enemy_profile") or {}).get("summary", "")
        self.enemy_profile_label.setText(summary)
        self.enemy_profile_label.setVisible(bool(summary))
        self._refresh_inventory(context, catalog)
        self._refresh_equipment(snap.get("equipment") or [])

    def _refresh_cards(self, snap):
        context = snap.get("context") or {}
        group = context.get("last_offer") or {}
        selected_ids = {str(aid) for aid in context.get("confirmed_augments", [])}
        catalog = getattr(self.controller, "catalog", None)
        evaluation = snap.get("evaluation") or {}
        coverage = evaluation.get("rule_coverage") or {}
        self.rule_notice.setText(coverage.get("note") or "")
        self.rule_notice.setVisible(coverage.get("enabled", True) is False)
        slots = evaluation.get("slots") or []
        chosen = group.get("choice")
        mode = "四选一" if self.card_count.currentData() == 4 else "三选一"
        prefix = "最近一轮" if group and not context.get("offer") else "海克斯"
        self.offer_title.setText(prefix + mode + (" · 已记录" if chosen else ""))
        for i, card in enumerate(self.cards):
            aid = _key(card.selector)
            card.update_result(slots[i] if i < len(slots) else None, selected_ids, i in self._offer_drafts,
                               augment_description(catalog, aid), self._rarities.get(aid))
            if chosen:
                card.confirm_button.setEnabled(False)
                if aid != chosen:
                    card.confirm_button.setText("本轮已选")
        self.advice.setText("本轮已记录一张。如需重选，点下方已选名称撤回。" if chosen else
                            str(evaluation.get("advice") or "选择候选，或开启识别后等待游戏中的海克斯卡牌。"))

    @staticmethod
    def _item_text(iid, row):
        price = row.get("total", row.get("price"))
        cost = f"{price} 金" if price is not None else "价格未知"
        return f"{row.get('name') or '未知装备'} · {cost}  #{iid}"

    def _refresh_inventory(self, context, catalog):
        store = getattr(catalog, "store", None)
        metadata = catalog.item_metadata() if hasattr(catalog, "item_metadata") else None
        if not metadata:
            metadata = getattr(store, "items", {})
        changed = metadata is not self._item_metadata
        if changed:
            self._item_metadata = metadata
            options = [(iid, self._item_text(iid, row)) for iid, row in metadata.items() if row.get("name")]
            self._replace_options(self.item_picker, options, "")
            for i in range(1, self.item_picker.count()):
                self.item_picker.setItemIcon(i, QIcon(bundled_pixmap(self.item_picker.itemData(i))))
        items = [str(x) for x in context.get("items", [])]
        self.inventory_edit.setText(", ".join(items))
        self.add_item_button.setEnabled(len(items) < 6)
        self.clear_items_button.setEnabled(bool(items))
        for i, slot in enumerate(self.inventory_slots):
            iid = items[i] if i < len(items) else ""
            if not changed and slot.property("itemId") == iid:
                continue
            slot.setProperty("itemId", iid)
            slot.setProperty("occupied", bool(iid))
            slot.style().unpolish(slot)
            slot.style().polish(slot)
            row = metadata.get(iid) or getattr(store, "items", {}).get(iid, {})
            tip = self._item_text(iid, row) + "\n点击移除此装备" if iid else f"空装备栏 {i + 1} · 点击选择装备"
            slot.setAccessibleName(tip)
            slot.setToolTip(tip)
            pic = bundled_pixmap(iid) if iid else QPixmap()
            slot.setIcon(QIcon(pic))
            fallback = (row.get("name") or "?")[:1] if iid else "+"
            slot.setText(fallback if pic.isNull() else "")
        if not self.gold_input.hasFocus() and not self._gold_timer.isActive():
            self._sync_gold(context)

    def _refresh_equipment(self, equipment):
        if equipment:
            first = equipment[0]
            self.next_item.setText("   ·   ".join(x for x in [
                "下一件   " + first.get("name", "—"), first.get("cost_text"), first.get("wait_text"),
                first.get("component_hint"), first.get("short_reason")] if x))
        self.next_item.setVisible(bool(equipment))
        self.equipment_table.populate(equipment, [
            ("name", None, lambda row, item: item.setIcon(QIcon(bundled_pixmap(row["id"])))),
            ("cost_text", None),
            ("wait_seconds", lambda n: f"约 {n} 秒" if n else "—"),
            ("win_rate", _rate), ("games", _number), ("source", self._source_label, self._source_color),
            ("reason", None, lambda row, item: item.setText(row.get("reason_summary") or item.text()))])
        if not equipment:
            context = self._last_snapshot.get("context") or {}
            self.equipment_empty.setText("选择英雄后显示可用装备建议。" if not context.get("champion_id") else
                                         "当前装备栏已满，暂无可合成的推荐装备。" if len(context.get("items", [])) >= 6 else
                                         "暂无适合当前英雄和装备的建议。")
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
    def _source_color(row, item):
        colors = {"机制联动": "#63e5ce", "属性契合": "#caadff", "命运首件": "#f6cf7b",
                  "命运参考": "#f6cf7b", "核心路线": "#a6d7ff"}
        item.setForeground(QColor(colors.get(item.text(), "#c1d6ea")))

    @staticmethod
    def _source_label(value):
        # The most specific evidence gets the badge. The original, complete
        # source list stays in the tooltip, independent of collection order.
        source = str(value or "")
        for key, label in (("命运之武器条件统计", "命运首件"), ("命运之武器资料建议", "命运参考"),
                           ("已选海克斯", "机制联动"), ("装备属性", "属性契合"), ("机制规则", "机制联动"),
                           ("三件套统计", "核心路线"), ("鞋类持有统计", "鞋类统计"), ("单件装备统计", "单件统计")):
            if key in source:
                return label
        return {"rule": "机制联动", "build": "核心路线", "destiny": "命运参考",
                "observed": "单件统计", "stats": "单件统计"}.get(source, "基础参考" if source else "—")

    def _refresh_active_page(self):
        index = self.pages.currentIndex()
        if index == 1:
            self._refresh_history()
        elif index == 2:
            self._refresh_stats()

    @staticmethod
    def _current_data(table):
        i = table.currentRow()
        item = table.item(i, 0) if i >= 0 else None
        return (item.data(Qt.ItemDataRole.UserRole + 1) or {}) if item else {}

    def _clear_rival_views(self):
        self.rival_table.clear_rows()
        self.rival_matches.clear_rows()
        self.rival_caption.clear()
        self.rival_heading.clear()
        self.rival_hint.clear()
        self.rival_single.setEnabled(False)
        self.rival_sync.setEnabled(False)

    def _clear_history_views(self, *, new_query=False):
        # Hidden tabs also own Qt items, selection keys and player links.
        self._history_signature = None
        self._history_timer.stop()
        self._filter_history_text = False
        if not new_query:
            self._last_snapshot.update(opponents=[], history_busy=False, history_count=0)
            if self._last_snapshot.get("context"):
                self._last_snapshot["context"].update(participants=[], player_identity=None)
            self._history_player = None
        # setText also discards the line edit's undo/redo history.
        with QSignalBlocker(self.history_query):
            self.history_query.setText(self.history_query.text() if new_query else "")
        self.history_table.clear_rows()
        self.history_details.clear()
        self.history_empty.setText(self.HISTORY_EMPTY)
        self.history_empty.show()
        self.premade_table.clear_rows()
        self.premade_evidence.clear()
        self.history_views.setTabText(1, "近期同队证据")
        self.history_tabs[2].setEnabled(False)
        self.archive.clear()
        self._clear_rival_views()
        if self.history_mode == 2:
            # Do not re-read the outgoing batch while hiding this page.
            self._set_history_mode(0)

    def _switch_history(self, index):
        if self.history_mode in (1, 2) and index != self.history_mode:
            if self.history_mode == 2:
                self._invoke("clear_saved_opponents")
            self._clear_rival_views()
        self._set_history_mode(index)
        self._refresh_history()

    def _set_history_mode(self, index):
        self.history_mode = index
        for n, tab in enumerate(self.history_tabs):
            tab.setChecked(n == index)
        # Live and historical opponents share the same page.
        self.history_stack.setCurrentIndex((0, 1, 1, 2)[index])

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
        note = "通过本机客户端接口实时读取近 10 场战绩，不落盘缓存。单击查看明细，双击刷新。"
        if not rows:
            note = ("进入对局并公开双方身份后显示名单。也可从历史战绩选择一场复盘。" if live
                    else "这场缺少本人的队伍或对手资料，请先实时查询自己的战绩。")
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
        hint = row.get("details") or ("可实时刷新该玩家的近期战绩。" if matches else
                                      "尚无可显示的对局。请连接客户端后查询。")
        self.rival_hint.setText(hint)
        self.rival_hint.setVisible(bool(row) and (bool(row.get("details")) or row["status"] != "已同步"))
        self.rival_matches.populate(matches, [("started_at", _local_date), ("champion", None),
            ("win", _result), ("kda", None), ("queue", lambda q: "海克斯大乱斗" if str(q) in MAYHEM_QUEUES else str(q or "—")),
            ("match_id", None)])

    def _history_search_changed(self):
        self._history_player = None
        self._filter_history_text = True
        self._history_timer.start()

    def _open_history_player(self, player):
        self.history_query.setText(player.get("name") or player["id"])
        self._history_timer.stop()
        self._history_player = player
        self._filter_history_text = True
        self._refresh_history()

    def _refresh_history(self, *_):
        if self.history_mode == 3:
            self.archive.refresh(self._last_snapshot, lambda all_queues: self._invoke("personal_archive", all_queues))
            return
        if self.history_mode:
            self._refresh_rivals()
            return
        snap = self._last_snapshot
        ctx = snap.get("context") or {}
        query = (self._history_player or self.history_query.text().strip()) if self._filter_history_text else ""
        account = snap.get("account") or {}
        signature = (snap.get("history_revision"), query,
                     account.get("id"), account.get("region"), ctx.get("phase"),
                     tuple(p.get("id") for p in ctx.get("participants", [])))
        if signature == self._history_signature and "history_revision" in snap:
            return
        self._history_signature = signature
        rows = self._invoke("history_rows", query) or []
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
        if not rows:
            self.history_empty.setText("本次查询结果中没有匹配的战绩。可清空筛选，或输入完整姓名#标签实时查询。"
                                       if query else self.HISTORY_EMPTY)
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
        self.history_views.setTabText(1, f"近期同队证据 · {len(parties)}")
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
        local = {**detail, "started_at": _local_date(detail.get("started_at"))}
        mine = self.history_details.set_match(local, self._last_snapshot.get("augment_choices") or [])
        self.history_tabs[2].setEnabled(mine)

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

    def _sync_stats_filters(self, context, hero_options):
        # Seed the filters once. Subsequent client polls must not change the
        # browsing scope or replace a hero search the user is typing.
        if self._stats_hero_signature is None:
            with QSignalBlocker(self.stats_band):
                self.stats_band.setCurrentIndex(max(0, self.stats_band.findData(context.get("band"))))
        if self._stats_hero_signature != hero_options:
            self._replace_options(self.stats_hero, hero_options, "全英雄总榜")
            self._stats_hero_signature = hero_options

    def _open_atlas_row(self, row, column):
        if self.stats_kind.currentData() != "augments":
            return
        aid = self.stats_table.item(row, column).data(Qt.UserRole)
        self.stats_kind.setCurrentIndex(self.stats_kind.findData("atlas"))
        self.atlas.focus_augment(aid)

    def _open_hero_stats(self, hid):
        # Browsing the atlas must never change the active match.
        with QSignalBlocker(self.stats_query):
            self.stats_query.setText(hid)
        self.stats_kind.setCurrentIndex(self.stats_kind.findData("heroes"))

    def _stats_kind_changed(self):
        kind = self.stats_kind.currentData()
        atlas = kind == "atlas"
        for widget in (*self._ranking_filters, self.stats_table, self.stats_note):
            widget.setVisible(not atlas)
        self.stats_empty.hide()
        self.atlas.setVisible(atlas)
        with QSignalBlocker(self.stats_band), QSignalBlocker(self.stats_hero):
            if kind == "items":
                self._stats_saved_band = self.stats_band.currentIndex()
                self.stats_band.setCurrentIndex(0)
                self.stats_band.setItemText(0, "全体分段")
            elif not self.stats_band.isEnabled():
                self.stats_band.setItemText(0, self.band_combo.itemText(0))
                self.stats_band.setCurrentIndex(self._stats_saved_band)
            self.stats_band.setEnabled(kind != "items")
            self.stats_hero.setEnabled(kind in ("items", "augments"))
            if kind == "heroes":
                self.stats_hero.setCurrentIndex(0)
        self.stats_table.setColumnHidden(4, kind != "augments")
        self._refresh_stats()

    def _finish_stats_hero(self):
        combo = self.stats_hero
        text = combo.currentText().strip()
        if self._refreshing or text == combo.itemText(combo.currentIndex()):
            return
        index = combo.findData(text)
        if index < 0:
            index = combo.findText(text)
        if index < 0:
            index = combo.findText(text + " · ", Qt.MatchFlag.MatchStartsWith)
        if index < 0:
            self.show_message("请从英雄范围的下拉列表中选择英雄。")
            index = combo.currentIndex()
        combo.setCurrentIndex(index)
        combo.setEditText(combo.itemText(combo.currentIndex()))

    @staticmethod
    def _stats_rarity(row, item):
        label, color = RARITY.get(row.get("rarity"), ("—", MUTED))
        item.setText(label)
        item.setToolTip(label)
        item.setForeground(QColor(color))

    def _refresh_stats(self, *_):
        if self._refreshing:
            return
        kind = self.stats_kind.currentData()
        if kind == "atlas":
            self.atlas.refresh(self.stats_band.currentData())
            return
        if kind == "items" and not self.stats_hero.currentData() and self.stats_hero.count() > 1:
            hero_id = (self._last_snapshot.get("context") or {}).get("champion_id")
            with QSignalBlocker(self.stats_hero):
                self.stats_hero.setCurrentIndex(max(1, self.stats_hero.findData(str(hero_id))))
        hero_id = self.stats_hero.currentData()
        rows = self._invoke("stats_rows", kind, self.stats_query.text().strip(),
                            self.stats_band.currentData(), hero_id) or []

        def decorate_name(row, item):
            if kind != "augments":
                item.setIcon(QIcon(bundled_pixmap(row["id"], hero=kind == "heroes")))

        self.stats_table.populate(rows, [
            ("name", None, decorate_name), ("id", None), ("win_rate", _rate), ("games", _number),
            ("rarity", None, self._stats_rarity), ("note", None),
        ])
        self.stats_empty.setText("暂无可用英雄，无法查看装备排行。" if kind == "items" and not hero_id else "暂无匹配结果。")
        self.stats_empty.setVisible(not rows)
        scope = self.stats_hero.itemText(self.stats_hero.currentIndex()).split(" · ")[0]
        tip = "双击海克斯查看联动图鉴。" if kind == "augments" else "可点击表头排序。"
        self.stats_note.setText(f"{scope}  ·  {self.stats_band.currentText()}  ·  {len(rows)} 条结果"
                                f"     仅统计已采集样本，{tip}")
