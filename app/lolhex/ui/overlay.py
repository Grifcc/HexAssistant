"""游戏和选人阶段的透明标注层，登记绘制区域供本地识别排除。"""

from __future__ import annotations

import copy
import logging
import time

from PySide6.QtCore import QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPen, QPixmap, QRegion
from PySide6.QtWidgets import QWidget

from .. import cloud, recommend
from ..recommend import NODATA_NOTE
from ..vision import window as win

log = logging.getLogger(__name__)

RARITY_CN = {"silver": "白银", "gold": "黄金", "prismatic": "棱彩"}
VERDICT = {"best": ("首选", QColor(95, 211, 141)), "ok": ("可选", QColor(98, 168, 255)),
           "reroll": ("可考虑刷新", QColor(255, 122, 107)), "unknown": ("未知", QColor(150, 150, 150)),
           "nodata": ("无数据", QColor(150, 150, 150))}
# 某张卡没认出的前几秒写「识别中」：多是三选一刚弹出、卡还在翻，字没读全，1–2 秒内就能认出（1.1.4）。
# 过了这个时间还认不出（新卡、被挡住）才写「未知」
READING_S = 2.0


def _dpr() -> float:
    s = QGuiApplication.primaryScreen()
    return s.devicePixelRatio() if s else 1.0


def _logical(x: float) -> int:
    return int(round(x / _dpr()))


def _overflow(actual, rect) -> bool:
    """实际窗口超出要盖住的范围（哪怕 1 像素，可能已经伸到相邻显示器上）。"""
    return (actual.left < rect.left or actual.top < rect.top
            or actual.right > rect.right or actual.bottom > rect.bottom)


def _gap(actual, rect) -> int:
    """实际窗口比要盖住的范围小了多少像素（取各边最大）。"""
    return max(actual.left - rect.left, actual.top - rect.top,
               rect.right - actual.right, rect.bottom - actual.bottom, 0)


def _flags(widget: QWidget, click_through: bool) -> None:
    f = Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus
    if click_through:
        f |= Qt.WindowTransparentForInput
    widget.setWindowFlags(f)
    widget.setAttribute(Qt.WA_TranslucentBackground)
    widget.setAttribute(Qt.WA_ShowWithoutActivating)


def _pct(x) -> str:
    return "—" if x is None else f"{x * 100:.1f}%"


def _unit(height: int) -> float:
    """游戏画面里 1 个「1080P 像素」等于几个屏幕物理像素：标签按这个缩放，跟卡片一样大小，
    不管游戏分辨率、Windows 缩放是多少。"""
    return min(3.0, max(0.6, height / 1080))


def _rect_text(r) -> str:
    return f"{r.left},{r.top} {r.width}x{r.height}" if r else "无"


# 标签放在卡片下方时，标签底边在标题中心往下多少（1080P 像素）：卡片内框底边约在 248
BOTTOM_EDGE = 236
HINT_HEAD_H, HINT_ROW_H, HINT_NOTE_H = 24, 30, 28  # 命运之武器装备提示：标题行、每件装备、没有够格装备时那一行
HINT_ICON, HINT_PAD = 22, 8
HINT_TITLE = "首件传说装备"


def hint_title(hint) -> str:
    """命运之武器提示的标题；选了分段时带上用的是哪档（「前 5%」或「全体」）。"""
    band = hint.get("band_label")
    return f"{HINT_TITLE} · {band}" if band else HINT_TITLE


HINT_BG = QColor(16, 20, 28, 170)  # 半透明：只是浮在卡片空白处，不当遮罩用


class _Layer(QWidget):
    """盖在游戏或客户端上的透明层，对鼠标完全透明。

    按物理像素摆放（和截图同一套坐标），每次都读回窗口实际位置再画：以前按主显示器的缩放比例
    换算成 Qt 坐标再摆、从不核对，Windows 缩放不是 100%（例如 2K 屏 125%、游戏开 1080P 窗口）时
    有玩家看到标签放大、偏到卡片外面。位置或缩放有变化时记一行日志，方便查问题。"""

    name = "标注层"

    def __init__(self):
        super().__init__()
        _flags(self, click_through=True)
        self.origin = QPoint(0, 0)
        self.target_h = 1080
        self._diag = None
        self._fit: tuple | None = None  # (要盖住的, 摆完的实际位置)：分数缩放下摆不准时记住，不再反复重摆

    def hideEvent(self, e):
        win.set_drawn(type(self).__name__, [])
        super().hideEvent(e)

    def _publish(self, rects, k: float) -> None:
        """登记这次画在哪：rects 是画布坐标（QRect），乘 k 再加窗口左上角就是屏幕物理像素。
        识别截图会把这些地方涂掉（浮窗不再对截图隐身）。"""
        ox, oy, pad = self.origin.x(), self.origin.y(), 2
        win.set_drawn(type(self).__name__, [
            win.Rect(int(ox + r.x() * k) - pad, int(oy + r.y() * k) - pad,
                     int(r.width() * k) + 2 * pad, int(r.height() * k) + 2 * pad) for r in rects])

    def _scale(self) -> float:
        return self.devicePixelRatioF() if win.IS_WINDOWS else _dpr()

    def _place_qt(self, rect) -> None:
        geo = QRect(_logical(rect.left), _logical(rect.top), _logical(rect.width), _logical(rect.height))
        if self.geometry() != geo:
            self.setGeometry(geo)
        self.origin = QPoint(rect.left, rect.top)
        if not self.isVisible():
            self.show()

    def _place(self, rect, target_hwnd: int = 0, target_h: int | None = None) -> None:
        self.target_h = target_h or rect.height
        if not win.IS_WINDOWS:
            return self._place_qt(rect)
        if not self.isVisible():
            self.show()
        hwnd = int(self.winId())
        actual = win.window_rect(hwnd)
        if actual is None:  # 读不到窗口位置（没有真窗口的无界面测试等）：按 Qt 坐标摆
            return self._place_qt(rect)
        fit = self._fit if self._fit and self._fit[0] == rect else None
        if not cloud.feature("overlay_fit"):  # 云控关掉：按 1.1.1 每次对不上就重摆
            if actual != rect:
                win.set_window_rect(hwnd, rect)
                actual = win.window_rect(hwnd) or rect
        elif actual != rect and (fit is None or actual != fit[1]):
            # 缩放 1.25/1.5 时 Qt 按逻辑像素取整，窗口会比要求多出 1 像素（双屏时伸到另一块屏上），
            # 原来每次刷新都再 SetWindowPos 一次。往里收掉多出的部分再摆一次；同一个目标只调一轮，
            # 之后窗口还在这一轮摆出的位置就不再动
            win.set_window_rect(hwnd, rect)
            actual = win.window_rect(hwnd) or rect
            if _overflow(actual, rect):
                inner = win.Rect(rect.left, rect.top, rect.width - max(0, actual.right - rect.right),
                                 rect.height - max(0, actual.bottom - rect.bottom))
                win.set_window_rect(hwnd, inner)
                actual = win.window_rect(hwnd) or inner
            self._fit = (rect, actual)
        self.origin = QPoint(actual.left, actual.top)
        key = (rect, actual, round(self._scale(), 3))
        if key != self._diag:
            self._diag = key
            screens = "；".join(
                f"{sc.name()} {sc.geometry().x()},{sc.geometry().y()} {sc.geometry().width()}x{sc.geometry().height()}"
                f" 缩放{sc.devicePixelRatio():g}" for sc in QGuiApplication.screens())
            (log.warning if _overflow(actual, rect) or _gap(actual, rect) > 2 else log.info)(
                "%s：要盖住 %s，实际 %s，浮层缩放 %g；目标窗口 %s；本程序 %s；屏幕 %s", self.name,
                _rect_text(rect), _rect_text(actual), self._scale(), win.dpi_info(target_hwnd) or "?",
                win.dpi_info() or "?", screens)


class BadgeLayer(_Layer):
    """盖在三张卡标签那一块的透明层（不铺满游戏画面），只画三张卡的标签。"""

    name = "三选一标签"
    # 标签和装备提示最远画到标题框外多少（1080P 像素）：左右按最宽的装备提示 340 的一半再留余量，
    # 上方留够标签（可能两行），下方到卡片底边 BOTTOM_EDGE；装备提示都在卡片说明那块
    BAND_SIDE, BAND_ABOVE, BAND_BELOW = 200, 300, BOTTOM_EDGE + 40
    EDGE = 4  # 离游戏画面边缘至少留几个物理像素

    def __init__(self):
        super().__init__()
        self.snapshot: dict = {}
        self.icons = None
        self._painted = None

    def hideEvent(self, e):
        self._painted = None
        super().hideEvent(e)

    def band(self, rect, boxes) -> "win.Rect":
        """标签层的位置：三张卡标题框往外扩一圈，限制在游戏画面里、离边缘 EDGE 像素。

        以前铺满整个游戏画面，Windows 缩放 150% 时 2560 宽的层被 Qt 取整成 2561，多出的 1 像素
        压到右边的副屏上；置顶的透明窗口横跨两块屏，游戏选海克斯时明显掉帧，有时切出去再切回来才恢复
        （10-24 多个双屏玩家反馈，日志里「要盖住 0,0 2560x1440，实际 0,0 2561x1440」）。
        只盖中间这一块，取整多一两个像素也碰不到屏幕边缘，盖住的面积也小得多。"""
        unit = _unit(rect.height)
        known = [b for b in boxes or [] if b]
        x0, y0 = rect.left + self.EDGE, rect.top + self.EDGE
        x1, y1 = rect.right - self.EDGE, rect.bottom - self.EDGE
        if known:
            x0 = max(x0, int(min(b[0] for b in known) - self.BAND_SIDE * unit))
            x1 = min(x1, int(max(b[2] for b in known) + self.BAND_SIDE * unit))
            y0 = max(y0, int(min(b[1] for b in known) - self.BAND_ABOVE * unit))
            y1 = min(y1, int(max(b[3] for b in known) + self.BAND_BELOW * unit))
        if x1 - x0 < 50 or y1 - y0 < 50:  # 框不在画面里（异常）：退回整个画面（仍离边缘 EDGE）
            x0, y0 = rect.left + self.EDGE, rect.top + self.EDGE
            x1, y1 = rect.right - self.EDGE, rect.bottom - self.EDGE
        return win.Rect(x0, y0, x1 - x0, y1 - y0)

    def update_from(self, snap: dict, rect, hwnd: int = 0) -> None:
        self.snapshot = snap
        ev, offer = snap.get("evaluation"), snap.get("offer")
        if not ev or not offer or rect is None:
            self.hide()
            return
        self._place(self.band(rect, offer.get("boxes")), hwnd, target_h=rect.height)
        # 内容不变时不重画；单列刷新只更新显示变化的标签，避免另外两张一起闪。
        geometry = (offer.get("boxes"), offer.get("padded"), self.origin.x(), self.origin.y(),
                    self.target_h, round(self._scale(), 3), self.size())
        cards = {}
        factor = _unit(self.target_h) / self._scale()
        for r, label, color, lines, badge, hint_rect, *_ in self._badge_layout(snap):
            region = QRegion()
            for bounds in (badge, hint_rect):
                if bounds is not None:
                    logical = QRectF(bounds.x()*factor, bounds.y()*factor,
                                     bounds.width()*factor, bounds.height()*factor)
                    region |= logical.toAlignedRect().adjusted(-2, -2, 2, 2)
            hint = r.get("item_hint")
            hint_win = snap.get("settings", {}).get("show_winrate", True) if hint else None
            visual = (label, color.rgba(), lines, hint, hint_win, badge, hint_rect)
            cards[r["index"]] = (copy.deepcopy(visual), region)
        previous = self._painted
        self._painted = (copy.deepcopy(geometry), cards)
        if previous is None or previous[0] != geometry:
            self.update()
        else:
            dirty = QRegion()
            for index in previous[1].keys() | cards.keys():
                before, after = previous[1].get(index), cards.get(index)
                if before is None or after is None or before[0] != after[0]:
                    if before is not None:
                        dirty |= before[1]
                    if after is not None:
                        dirty |= after[1]
            if not dirty.isEmpty():
                self.update(dirty)

    def _badge_layout(self, snap):
        ev, offer = snap["evaluation"], snap["offer"]
        show_win = snap.get("settings", {}).get("show_winrate", True)
        # 选了放下方就一直放下方：以前先截图量描述写到哪、放不下整组回标题上方，卡片淡入时半透明，
        # 后面的血条和名字透出来被当成描述，刷新后常误判跳回上方，玩家以为设置没生效
        below = snap.get("settings", {}).get("badge_position") == "bottom"
        # 下面都按「1080P 像素」算：标签大小跟着卡片走
        unit = _unit(self.target_h)
        ox, oy = self.origin.x(), self.origin.y()
        f_big = QFont("Microsoft YaHei UI", 12, QFont.Bold)
        f_small = QFont("Microsoft YaHei UI", 9)
        fm_big, fm_small = QFontMetrics(f_big, self), QFontMetrics(f_small, self)
        boxes = offer.get("boxes") or []
        known = [b for b in boxes if b]
        items = []
        for r in ev["slots"]:
            i = r["index"]
            pending = offer.get("pending_columns") or ()
            if i < len(pending) and pending[i]:
                continue  # 不画待确认列的旧分数、评级及装备提示；另外两列保持可见。
            box = boxes[i] if i < len(boxes) else None
            if box is None and len(known) >= 2:
                continue
            if box is None:
                continue
            x0 = (box[0] - ox) / unit
            x1 = (box[2] - ox) / unit
            y0 = (box[1] - oy) / unit
            cx = (x0 + x1) / 2
            label, color = VERDICT.get(r["verdict"], VERDICT["unknown"])
            unread = offer.get("unread_since") or ()
            since = unread[i] if i < len(unread) and not r.get("augment_id") else None
            if since is not None and time.monotonic() - since < READING_S:
                label = "识别中…"
            if r["verdict"] == "best" and r.get("sample_warning"):
                label = "相对较好 · 仅供参考"
            if r.get("basis") == "excluded":  # 尊我为王这类：写明原因，免得以为是助手没数据
                label = NODATA_NOTE
            if r.get("thin") == "too_few":
                label = "样本太少 · 建议刷新"
            lines = []
            if r.get("score") is not None:
                s = f"{r['score']:+.1f}"
                if show_win and recommend.win_text(r):
                    s += " · " + recommend.win_text(r)
                lines.append(s)
            meta = []
            if r.get("rarity") and r.get("rank"):
                metric = "胜率" if r.get("rank_basis") == "hero_rarity_win_rate" else ""
                meta.append(f"{RARITY_CN.get(r['rarity'], '')}{metric}第{r['rank']}/{r.get('rank_total') or '?'}")
            if r.get("tier"):
                meta.append(f"{r['tier']}级")
            if r.get("basis") == "tier_only":
                meta.append("按官方层级")
            if r.get("basis") == "pbe" and r.get("pbe_games"):  # 新海克斯先用测试服数据：直接给局数和胜率，看得出高低
                meta.append(f"测试服 {r['pbe_games']} 局 胜率{_pct(r['pbe_win'])}")
            if r.get("thin") == "few" or r.get("sample_warning") and r.get("thin") != "too_few":
                meta.insert(0, "样本偏少")
            if not ev.get("hero_id"):  # 只在浮窗里写的话进游戏 5 秒就收起，玩家常常不知道是按全英雄算的
                meta.insert(0, "未识别英雄 · 按全英雄数据")
            if meta:
                lines.append(" · ".join(meta))
            # 标题框只是标题文字那么宽（还没校准时）：字长的（尊我为王那句）按字撑开，不让底框比字窄
            w = max(170.0, x1 - x0, fm_big.horizontalAdvance(label) + 20,
                    max((fm_small.horizontalAdvance(ln) for ln in lines), default=0) + 16)
            h = 30 + 18 * len(lines)
            yc = ((box[1] + box[3]) / 2 - oy) / unit
            items.append((r, label, color, lines, cx, w, h, y0, yc))
        result = []
        for r, label, color, lines, cx, w, h, y0, yc in items:
            if below:  # 描述文字下面、卡片底边上面那块空白
                rect = QRect(int(cx - w / 2), int(yc + BOTTOM_EDGE - h), int(w), int(h))
            else:  # 默认放在标题正上方（压在海克斯图标下半部分）：不挡名字、描述和下方的刷新按钮
                # 标题校准框上下各留了约 2/9 框高的空白；利用上侧空白下移，露出图标下方的技能键。
                # 保留 4 个基准像素的文字间距，小标题框不强行下移到文字里。
                title_pad = (boxes[r["index"]][3] - boxes[r["index"]][1]) / unit * 2 / 9
                shift = min(12.0, max(0.0, title_pad)) if offer.get("padded") else 0.0
                rect = QRect(int(cx - w / 2), int(y0 - 4 + shift - h), int(w), int(h))
            hint = r.get("item_hint")
            hr = self._item_hint_rect(hint, cx, y0, yc, rect, below, snap.get("settings", {}).get("show_winrate", True)) if hint else None
            result.append((r, label, color, lines, rect, hr, cx, y0, yc))
        return result

    def paintEvent(self, _):
        snap = self.snapshot
        if not snap.get("evaluation") or not snap.get("offer"):
            win.set_drawn(type(self).__name__, [])
            return
        show_win = snap.get("settings", {}).get("show_winrate", True)
        below = snap.get("settings", {}).get("badge_position") == "bottom"
        unit = _unit(self.target_h)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(unit / self._scale(), unit / self._scale())
        f_big = QFont("Microsoft YaHei UI", 12, QFont.Bold)
        f_small = QFont("Microsoft YaHei UI", 9)
        fm_small = QFontMetrics(f_small, self)
        drawn = []
        for r, label, color, lines, rect, hr, cx, y0, yc in self._badge_layout(snap):
            drawn.append(rect)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(10, 12, 16, 215))
            p.drawRoundedRect(rect, 6, 6)
            p.setPen(QPen(color, 2 if r["verdict"] == "best" else 1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 6, 6)
            p.setFont(f_big)
            p.setPen(color)
            p.drawText(QRect(rect.x(), rect.y() + 4, rect.width(), 24), Qt.AlignHCenter, label)
            p.setFont(f_small)
            p.setPen(QColor(225, 228, 235))
            for k, ln in enumerate(lines):
                p.drawText(QRect(rect.x() + 4, rect.y() + 28 + 18 * k, rect.width() - 8, 18), Qt.AlignHCenter, ln)
            hint = r.get("item_hint")
            if hint:
                self._paint_item_hint(p, hint, hr, fm_small, show_win)
                drawn.append(hr)
        p.end()
        self._publish(drawn, unit)

    @staticmethod
    def _item_hint_label(row):
        style = row.get("style")
        return f"{style} · {row['name']}" if style and style != "不拆" else row["name"]

    @staticmethod
    def _item_hint_stat(row, hint, show_win):
        """装备右侧那段数字：默认只有相对英雄基准的加减，其余字段由数据决定；局数一律不显示。"""
        parts = ["样本偏少"] if row.get("low_sample") else []
        if show_win and row.get("win") is not None:
            if hint.get("show_rate", True) is True:
                parts.append(f"胜率 {_pct(row['win'])}")
            if row.get("delta") is not None:
                parts.append(f"{round(row['delta'], 1) or 0.0:+.1f}")  # or 0.0：避免显示 -0.0
        if hint.get("show_pick_rate") is True and row.get("pick") is not None:
            parts.append(f"选取 {'<1%' if row['pick'] < 0.01 else f'{row['pick'] * 100:.0f}%'}")
        # 1.3.1：不显示具体局数（用户 12-02），数据里的 show_sample_size 不再管用
        return " · ".join(parts)

    def _item_hint_rect(self, hint, cx, y0, yc, badge, badge_below, show_win=True):
        """命运之武器的装备提示：大小只包住内容，不盖说明文字。
        标签在标题上方时，提示放卡片底部空白处；标签在底部时，那块空白放不下，提示改放标题上方的图标区域。"""
        title_bottom = int(2 * yc - y0 + 4)  # 标题框下沿
        bottom = badge.y() - 6 if badge_below else int(yc + BOTTOM_EDGE - 8)
        fm = QFontMetrics(QFont("Microsoft YaHei UI", 9), self)
        rows = hint["items"][:3]
        if not rows:  # 没有够格的装备：说明照常显示，只在底部写一行
            width = min(badge.width(), fm.horizontalAdvance(hint.get("note") or "") + 2 * HINT_PAD)
            return QRect(int(cx - width / 2), bottom - HINT_NOTE_H, width, HINT_NOTE_H)
        widest = max(fm.horizontalAdvance(hint_title(hint)), *(
            HINT_ICON + 6 + fm.horizontalAdvance(self._item_hint_label(row)) + 12 + fm.horizontalAdvance(self._item_hint_stat(row, hint, show_win))
            for row in rows))
        width = min(badge.width(), widest + 4 + 2 * HINT_PAD)  # +4：名字和数字各多留 2 像素，免得正好等宽被省略
        height = HINT_HEAD_H + HINT_ROW_H * len(rows) + 4
        top = int(y0 - 4 - height) if badge_below else max(title_bottom, bottom - height)
        return QRect(int(cx - width / 2), top, width, height)

    def _paint_item_hint(self, p, hint, rect, fm, show_win):
        p.setPen(Qt.NoPen)
        p.setBrush(HINT_BG)
        p.drawRoundedRect(rect, 6, 6)
        rows = hint["items"][:3]
        if not rows:
            p.setPen(QColor(170, 176, 190))
            p.drawText(rect, Qt.AlignCenter, hint.get("note") or "")
            return
        x, width = rect.x() + HINT_PAD, rect.width() - 2 * HINT_PAD
        p.setPen(QColor(231, 195, 90))
        p.drawText(QRect(x, rect.y() + 4, width, 18), Qt.AlignLeft, hint_title(hint))
        row_h = min(HINT_ROW_H, (rect.height() - HINT_HEAD_H - 4) // len(rows))
        for i, row in enumerate(rows):
            y = rect.y() + HINT_HEAD_H + i * row_h
            size = min(HINT_ICON, row_h - 4)
            path = self.icons.local("item", row["item"], row.get("icon")) if self.icons else None
            image = QPixmap(path) if path else QPixmap()
            if not image.isNull():
                p.drawPixmap(QRect(x, y, size, size), image)
            text_x = x + size + 6
            text_w = x + width - text_x
            stat = self._item_hint_stat(row, hint, show_win)
            # 多留 2 像素：Qt 量出的宽度和省略用的宽度正好相等时也会省略成「胜率 55.…」（字宽带小数时，如 125% 缩放）
            stat_w = min(fm.horizontalAdvance(stat) + 2, text_w) if stat else 0
            p.setPen(QColor(240, 240, 245))
            name_w = max(0, text_w - stat_w - 12)
            p.drawText(QRect(text_x, y + 2, name_w, 18), Qt.AlignLeft,
                       fm.elidedText(self._item_hint_label(row), Qt.ElideRight, name_w))
            delta = row.get("delta") if show_win else None
            p.setPen(QColor(190, 196, 208) if delta is None or round(delta, 1) == 0
                     else QColor(95, 211, 141) if delta > 0 else QColor(255, 122, 107))
            p.drawText(QRect(x + width - stat_w, y + 2, stat_w, 18), Qt.AlignRight,
                       fm.elidedText(stat, Qt.ElideRight, stat_w))


GRADE_COLOR = {"S": QColor(240, 200, 90), "A": QColor(95, 211, 141), "B": QColor(98, 168, 255),
               "C": QColor(200, 204, 214), "D": QColor(255, 122, 107)}


def win_color(win) -> QColor:
    if win is None:
        return QColor(150, 150, 150)
    if win >= 0.53:
        return QColor(95, 211, 141)
    if win >= 0.50:
        return QColor(98, 168, 255)
    if win >= 0.48:
        return QColor(225, 228, 235)
    return QColor(255, 122, 107)


def champ_select_summary(cs: dict, show_win: bool = True) -> str:
    """浮窗/主界面用的一行汇总：待选栏按胜率排序，和自己当前英雄比较。"""
    mine = next((t for t in cs.get("team") or [] if t["hero_id"] == cs.get("mine")), None)
    my_win = (mine or {}).get("win")
    bench = sorted(cs.get("bench") or [], key=lambda b: -(b.get("win") or 0))
    items = []
    for b in bench:
        txt = f"{b.get('name') or b['hero_id']} {b.get('grade') or ''}"
        if show_win and b.get("win") is not None:
            txt += f" {_pct(b['win'])}"
        if my_win is not None and b.get("win") is not None and b["win"] > my_win:
            txt = f"<b style='color:#5fd38d'>{txt} ↑{(b['win'] - my_win) * 100:.1f}</b>"
        items.append(txt)
    if cs.get("cards"):
        cards = sorted(cs["cards"], key=lambda c: -(c.get("win") or 0))
        return "开局选英雄：" + "、".join(
            f"{c.get('name') or c['hero_id']} {c.get('grade') or ''}{' ' + _pct(c.get('win')) if show_win else ''}"
            for c in cards)
    head = "待选栏"
    if mine:
        head += f"（你：{mine.get('name')} {mine.get('grade') or ''}{' ' + _pct(my_win) if show_win else ''}）"
    return f"{head}：" + "、".join(items)


class ChampSelectLayer(_Layer):
    """选英雄界面：在预选栏和我方每个英雄头像旁标评级（国服排名换算 S–D）与胜率；
    预选栏里胜率比自己当前英雄高的标绿，最高的那个加金框（值得换）。
    覆盖客户端窗口，对鼠标完全透明，不挡点击。"""

    name = "选英雄标注"

    def __init__(self):
        super().__init__()
        self.cs: dict | None = None
        self.show_win = True

    def update_from(self, snap: dict, rect, hwnd: int = 0) -> None:
        cs = snap.get("champ_select")
        if not cs or rect is None:
            self.cs = None
            self.hide()
            return
        self.show_win = snap.get("settings", {}).get("show_winrate", True)
        self._place(rect, hwnd)
        if cs != self.cs:
            self.cs = cs
            self.update()

    def paintEvent(self, _):
        cs = self.cs
        if not cs:
            win.set_drawn(type(self).__name__, [])
            return
        drawn = []
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        dpr = self._scale()
        bench = cs.get("bench") or []
        mine = next((t for t in cs.get("team") or [] if t["hero_id"] == cs.get("mine")), None)
        my_win = (mine or {}).get("win")
        better = [b for b in bench if b.get("win") is not None and my_win is not None and b["win"] > my_win]
        best = max(better, key=lambda b: b["win"]) if better else None
        # 开局英雄卡：胜率最高的那张加金框
        cards = [c for c in cs.get("cards") or [] if c.get("win") is not None]
        best_card = max(cards, key=lambda c: c["win"]) if len(cards) >= 2 else None
        ox, oy = self.origin.x(), self.origin.y()
        for kind in ("cards", "bench", "team"):
            for s in cs.get(kind) or []:
                x0, y0, x1, y1 = ((s["box"][0] - ox) / dpr, (s["box"][1] - oy) / dpr,
                                  (s["box"][2] - ox) / dpr, (s["box"][3] - oy) / dpr)
                pw = x1 - x0
                # 字号跟头像大小走：不同分辨率、缩放比例、客户端尺寸下比例一致
                px = max(9, int(pw * {"bench": 0.24, "team": 0.21, "cards": 0.1}[kind]))
                big = QFont("Microsoft YaHei UI")
                big.setPixelSize(px)
                big.setBold(True)
                small = QFont("Microsoft YaHei UI")
                small.setPixelSize(max(9, int(px * 0.85)))
                rate = s.get("win")  # 别叫 win：会把模块 win 变成局部变量，上面 cs 为空时 win.set_drawn 就会出错
                win_txt = _pct(rate) if self.show_win else ""
                grade = s.get("grade") or ""
                if kind == "bench":
                    color = QColor(95, 211, 141) if s in better else QColor(215, 218, 226)
                    r = QRect(int(x0 - 4), int(y1 + 2), int(pw + 8), int(px * 1.45))
                elif kind == "cards":  # 卡片正下方
                    color = win_color(rate)
                    r = QRect(int(x0 + pw * 0.07), int(y1 + 6), int(pw * 0.86), int(px * 3.0))
                else:
                    color = win_color(rate)
                    r = QRect(int(x1 + pw * 1.9), int((y0 + y1) / 2 - px * 1.5), int(pw * 1.2), int(px * 3.0))
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(10, 12, 16, 225))
                p.drawRoundedRect(r, 4, 4)
                drawn.append(r)
                if s is best or s is best_card:
                    gold = QPen(QColor(240, 200, 90), 2)
                    p.setPen(gold)
                    p.setBrush(Qt.NoBrush)
                    p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 4, 4)
                    frame = QRect(int(x0) - 2, int(y0) - 2, int(pw) + 4, int(y1 - y0) + 4)
                    p.drawRect(frame)
                    # 金框只登记四条边（中间是头像，识别要看）
                    drawn += [QRect(frame.x(), frame.y(), frame.width(), 2), QRect(frame.x(), frame.bottom() - 1, frame.width(), 2),
                              QRect(frame.x(), frame.y(), 2, frame.height()), QRect(frame.right() - 1, frame.y(), 2, frame.height())]
                line = QRect(r.x(), r.y() + (int(px * 0.15) if kind != "bench" else 0), r.width(), int(px * 1.45))
                # 第一行：评级字母（按评级着色）+ 胜率
                fm_w = QFontMetrics(big)
                gap = fm_w.horizontalAdvance(" ")
                tw = fm_w.horizontalAdvance(grade) + (gap if grade and win_txt else 0) + fm_w.horizontalAdvance(win_txt)
                x = line.x() + (line.width() - tw) / 2
                p.setFont(big)
                if grade:
                    p.setPen(GRADE_COLOR.get(grade, QColor(200, 200, 200)))
                    p.drawText(QRect(int(x), line.y(), fm_w.horizontalAdvance(grade) + 2, line.height()),
                               Qt.AlignVCenter | Qt.AlignLeft, grade)
                    x += fm_w.horizontalAdvance(grade) + gap
                if win_txt:
                    p.setPen(color)
                    p.drawText(QRect(int(x), line.y(), fm_w.horizontalAdvance(win_txt) + 2, line.height()),
                               Qt.AlignVCenter | Qt.AlignLeft, win_txt)
                if kind == "team":
                    is_me = s["hero_id"] == cs.get("mine")
                    sub = f"第{s['rank']}/{s.get('total') or '?'}" if s.get("rank") else ""
                    p.setFont(small)
                    p.setPen(QColor(240, 200, 90) if is_me else QColor(170, 176, 190))
                    p.drawText(QRect(r.x(), line.bottom(), r.width(), r.bottom() - line.bottom()),
                               Qt.AlignHCenter | Qt.AlignTop, ("我 · " if is_me else "") + sub)
                elif kind == "cards":
                    sub = f"胜率第{s['rank']}/{s.get('total') or '?'}" if s.get("rank") else ""
                    p.setFont(small)
                    p.setPen(QColor(240, 200, 90) if s is best_card else QColor(170, 176, 190))
                    p.drawText(QRect(r.x(), line.bottom(), r.width(), r.bottom() - line.bottom()),
                               Qt.AlignHCenter | Qt.AlignTop, "★ 推荐" if s is best_card else sub)
        p.end()
        self._publish(drawn, dpr)
