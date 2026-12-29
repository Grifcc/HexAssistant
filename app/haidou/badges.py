"""Place the rating strip outside the game cards in the personal overlay."""
from __future__ import annotations

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QWidget

from lolhex.recommend import win_text
from lolhex.ui.overlay import BadgeLayer, RARITY_CN, _unit
from lolhex.vision import window as win
from lolhex.vision.card_geometry import CARD_SPACING_H


def free_side_width(rect, count):
    """Space to the right of the last card in physical game pixels."""
    # Cards are slightly under 0.30 of the viewport height across. Include
    # some room for the glow and the small offset of the default title boxes.
    right = rect.width / 2 + rect.height * ((count - 1) * CARD_SPACING_H / 2 + .166)
    return max(0, int(rect.width - right))


def _font(size, bold=False):
    font = QFont("Microsoft YaHei UI")
    font.setPixelSize(size)  # The painter already scales from a 1080p canvas.
    font.setBold(bold)
    return font


def _heading(row, fallback):
    """Keep the absolute grade separate from this offer's recommendation."""
    if not row.get("augment_id"):
        return "", fallback, ""
    name = row.get("name", "")
    if row.get("already_confirmed"):
        return "", name, "已记录"
    cue = ""
    if row["verdict"] == "best":
        if row.get("refresh_recommended"):
            cue = "★ 保底 · 可刷"
        elif row.get("sample_warning") or not row.get("grade"):
            cue = "★ 暂选"
        else:
            cue = "★ 本轮首选"
    elif row.get("disabled_by_selection"):
        cue = "无法生效"
    elif row.get("refresh_recommended"):
        cue = "可刷新"
    elif row["verdict"] == "nodata":
        cue = "暂无数据"
    return row.get("grade") or "", name, cue


def _details(row, snap, fallback):
    """Reserve the first line for effects of this build or reliability notes."""
    if row.get("already_confirmed") or not row.get("augment_id"):
        return []
    context = row.get("context_hint")
    warning = {"tier_only": "仅有官方层级", "pbe": "测试服数据", "rare": "样本不足",
               "excluded": fallback}.get(row.get("basis"), "")
    if not snap["evaluation"].get("hero_id"):
        warning = "未识别英雄 · 全英雄统计"
    elif not warning and (row.get("thin") or row.get("sample_warning")):
        warning = "样本偏少"
    rank = ""
    if row.get("rank") and row.get("rarity"):
        rarity = RARITY_CN.get(row["rarity"], "")
        detail = "胜率" if not context and row.get("rank_basis") == "hero_rarity_win_rate" else ""
        rank = f"{rarity}{detail}第 {row['rank']}/{row.get('rank_total') or '?'}"
    stats = []
    if context and warning:
        stats.append(warning)
    if snap.get("settings", {}).get("show_winrate", True):
        stats.append(win_text(row))
    if row.get("priority") is not None:
        stats.append(f"排序 {row['priority']:+.1f}")
    elif not row.get("disabled_by_selection") and row.get("score") is not None and row.get("basis") != "rare":
        stats.append(f"基础 {row['score']:+.1f}")
    if context and rank and not warning:
        stats.append(rank)
    info = context or " · ".join(filter(None, (warning, rank)))
    lines = [s for s in (info, "  ·  ".join(filter(None, stats))) if s]
    hint = row.get("item_hint") or {}
    names = " · ".join(item["name"] for item in hint.get("items", [])[:3])
    if extra := names or hint.get("note"):
        lines.append(extra)
    return lines


class AboveCardBadges(BadgeLayer):
    # Real KIWI frame at 3840 x 2160: card top ~384, title centre ~886.
    # Anchor to the OCR title band and leave a gap outside the glowing frame.
    TITLE_TO_EDGE = 252
    GAP = 18
    MAX_HEIGHT = 124

    def band(self, rect, boxes):
        horizontal = super().band(rect, boxes)
        self._band_right = horizontal.right
        titles = [(box[1] + box[3]) / 2 for box in boxes or [] if box]
        # Use a shared baseline for the full row, including partially read
        # columns. Keep that baseline stable while a single slot rerolls.
        title_y = min(titles, default=rect.top + .41 * rect.height)
        self._bottom = round(title_y - (self.TITLE_TO_EDGE + self.GAP) * rect.height / 1080)
        top = max(rect.top + self.EDGE, int(self._bottom - (self.MAX_HEIGHT + 6) * _unit(rect.height)))
        bottom = min(rect.bottom - self.EDGE, self._bottom + 6)
        return win.Rect(horizontal.left, top, horizontal.width, max(1, bottom - top))

    def _badge_layout(self, snap):
        rows = super()._badge_layout(snap)
        if not rows:
            return []
        unit = _unit(self.target_h)
        baseline = int((self._bottom - self.origin.y()) / unit)
        # Include pending columns so a single reroll won't move other cards.
        centers = sorted((b[0] + b[2]) / 2 for b in snap["offer"]["boxes"] if b)
        spacing = min(((b - a) / unit for a, b in zip(centers, centers[1:])), default=360)
        result = []
        fm = QFontMetrics(_font(14), self)
        for r, fallback, _, _, _, _, cx, y0, yc in rows:
            side = min(cx, (self._band_right - self.origin.x()) / unit - cx)
            width = int(min(306, spacing - 10, side * 2 - 4))
            if width < 150:
                continue
            visual, color, lines = _card_content(r, snap, fallback, fm, width, baseline)
            height = 41 + len(lines) * 20
            if baseline < height:
                # Never move a rating onto the card if an OCR box is implausibly high.
                continue
            bounds = QRect(round(cx - width / 2), baseline - height, width, height)
            # BadgeLayer compares the visible label, color, lines and bounds
            # before scheduling a repaint. Keep all header text in that key.
            label = "  ".join(filter(None, visual["_header"]))
            result.append((visual, label, color, lines, bounds, None, cx, y0, yc))
        return result

    def paintEvent(self, _):
        if not self.snapshot.get("evaluation") or not self.snapshot.get("offer"):
            win.set_drawn(type(self).__name__, [])
            return
        unit = _unit(self.target_h)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.scale(unit / self._scale(), unit / self._scale())
        drawn = []
        for row, _, color, lines, rect, *_ in self._badge_layout(self.snapshot):
            drawn.append(rect)
            painter.save()
            painter.translate(rect.topLeft())
            self._paint_card(painter, row, color, lines, rect.width(), rect.height())
            painter.restore()
        painter.end()
        self._publish(drawn, unit)

    @staticmethod
    def _paint_card(p, row, color, lines, width, height):
        grade, name, cue = row["_header"]
        best = row["verdict"] == "best" and not row.get("already_confirmed")
        gold = QColor("#ffd679")
        p.setBrush(QColor(9, 20, 35, 244))
        p.setPen(QPen(gold if best else QColor("#475e75"), 2 if best else 1))
        p.drawRoundedRect(QRect(1, 1, width - 2, height - 2), 9, 9)
        x = 11
        if grade:
            p.setFont(_font(16, True))
            tile = QRect(x, 8, max(36, p.fontMetrics().horizontalAdvance(grade) + 14), 24)
            p.setBrush(color)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(tile, 5, 5)
            p.setPen(QColor("#071529"))
            p.drawText(tile, Qt.AlignCenter, grade)
            x += tile.width() + 8
        right = width - 11
        if cue:
            p.setFont(_font(13, best))
            p.setPen(gold if best else QColor("#bbcddf"))
            p.drawText(QRect(x, 7, right - x, 26), Qt.AlignVCenter | Qt.AlignRight, cue)
            right -= p.fontMetrics().horizontalAdvance(cue) + 6
        p.setFont(_font(16, True))
        p.setPen(QColor("#f1f6ff"))
        if right > x:
            text = p.fontMetrics().elidedText(name, Qt.ElideRight, right - x)
            p.drawText(QRect(x, 7, right - x, 26), Qt.AlignVCenter | Qt.AlignLeft, text)
        for i, text in enumerate(lines):
            context = i < row["_hint_rows"]
            caution = "冲突" in text or ("联动" not in text and (row.get("rule_priority") or 0) < 0)
            hint_color = "#ffac95" if caution else "#9ceade"
            p.setFont(_font(14 if context else 13))
            p.setPen(QColor(hint_color if context else "#bbcddf"))
            p.drawText(QRect(11, 36 + 20 * i, width - 22, 20), Qt.AlignVCenter | Qt.AlignLeft, text)


def _card_content(row, snap, fallback, fm, width, baseline):
    """Build the same lines and text styles for the game and offline demo."""
    header = _heading(row, fallback)
    color = QColor((row.get("grade_color") if header[0] else None) or "#a7b8c9")
    lines = _details(row, snap, fallback)
    room = width - 22
    reason = row.get("context_hint")
    hint_rows = 0
    if reason and lines:
        hint_rows = 1
        if fm.horizontalAdvance(reason) > room:
            first = fm.elidedText(reason, Qt.ElideRight, room).removesuffix("…")
            lines[:1] = [first, reason[len(first):].lstrip()]
            hint_rows = 2
        other = (row.get("rule_reasons") or [])[1:2]
        if (other and fm.horizontalAdvance(other[0]) <= room
                and baseline >= 41 + (len(lines) + 1) * 20):
            lines.insert(hint_rows, other[0])
            hint_rows += 1
    lines = [fm.elidedText(line, Qt.ElideRight, room) for line in lines]
    while baseline < 41 + len(lines) * 20 and len(lines) > hint_rows:
        lines.pop()
    visual = {**row, "item_hint": None, "_header": header, "_hint_rows": hint_rows}
    return visual, color, lines


class RatingPreview(QWidget):
    """Render in the main window without registering a game window or capturing pixels."""
    evaluation = None

    def __init__(self):
        super().__init__()
        self.setFixedHeight(102)

    def paintEvent(self, _):
        if not self.evaluation:
            return
        rows = self.evaluation["slots"]
        width = min(306, (self.width() - 20) // 3)
        fm = QFontMetrics(_font(14), self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        for i, row in enumerate(rows):
            visual, color, lines = _card_content(row, {"evaluation": self.evaluation},
                                                 "暂无数据", fm, width, self.height())
            height = 41 + len(lines) * 20
            painter.save()
            painter.translate((self.width() - 3 * width - 20) // 2 + i * (width + 10),
                              self.height() - height)
            AboveCardBadges._paint_card(painter, visual, color, lines, width, height)
            painter.restore()
        painter.end()
