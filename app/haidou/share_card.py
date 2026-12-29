"""Render a local build from a desktop snapshot. No screen or clipboard access."""
from __future__ import annotations

from itertools import combinations

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen

from .offer_rating import synergy_index
from .visuals import RARITY, bundled_pixmap


BG, PANEL, ACCENT = "#0b1220", "#111d30", "#63e5ce"
TEXT, MUTED, GOLD = "#edf5ff", "#a0b5cf", "#f6cf7b"


def _confirmed(snapshot):
    context = snapshot.get("context") or {}
    choices = {str(a["id"]): a for a in snapshot.get("augment_choices", [])}
    selected = {str(a["id"]): a for a in snapshot.get("selected", [])}
    picks = {}
    for aid in context.get("confirmed_augments", selected):
        key = str(aid)
        picks[key] = {**choices.get(key, {}), **selected.get(key, {})}
    return picks


def _active_links(snapshot, picks):
    """Check the actual pick order, patch, disabled cards and conversion blockers."""
    data, index = synergy_index()
    coverage = (snapshot.get("evaluation") or {}).get("rule_coverage") or {}
    meta = snapshot.get("data") or {}
    patches = [meta.get("patch"), meta.get("static_patch"), (snapshot.get("context") or {}).get("patch")]
    if not coverage.get("enabled", True) or any(
            ".".join(str(p).split(".")[:2]) not in data["patches"] for p in patches if p):
        return []
    names = data["names"]
    valid = {key for key, row in picks.items() if key in names and row.get("name", names[key]) == names[key]}
    links = []
    disabled = set()
    for a, b in combinations(picks, 2):
        link = index.get((a, b))
        if not link or a not in valid or b not in valid or valid.intersection(link.get("blocked_by", ())):
            continue
        if link.get("disables_b"):
            disabled.update({a, b}.intersection(link["b"]))
        elif link["weight"] > 0:
            links.append((a, b, link))
    links.sort(key=lambda entry: -entry[2]["weight"])
    return [(f"{names[a]} × {names[b]}", link["why"]) for a, b, link in links
            if a not in disabled and b not in disabled]


def _slots(snapshot):
    """Keep actual inventory duplicates. Fill gaps only with unowned suggestions."""
    names = snapshot.get("item_names") or {}
    owned = [str(i) for i in (snapshot.get("context") or {}).get("items", []) if i][:6]
    slots = [(i, names.get(i) or f"#{i}", True) for i in owned]
    seen = set(owned)
    for item in snapshot.get("equipment", []):
        if len(slots) == 6:
            break
        iid = str(item["id"])
        if iid not in seen:
            slots.append((iid, item.get("name") or f"#{iid}", False))
            seen.add(iid)
    return slots


def _text(painter, box, text, size, color=TEXT, bold=False, align=Qt.AlignLeft):
    font = QFont("Microsoft YaHei UI")
    font.setPixelSize(size)
    font.setBold(bold)
    painter.setFont(font)
    painter.setPen(QColor(color))
    rect = QRect(*box)
    label = painter.fontMetrics().elidedText(str(text), Qt.ElideRight, rect.width())
    painter.drawText(rect, align | Qt.AlignVCenter | Qt.TextSingleLine, label)


def _tile(painter, box, color, radius=10):
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(color))
    painter.drawRoundedRect(QRect(*box), radius, radius)


def _icon(painter, key, x, y, size, color, *, hero=False):
    _tile(painter, (x - 2, y - 2, size + 4, size + 4), color, 11)
    _tile(painter, (x, y, size, size), BG, 9)
    pic = bundled_pixmap(key, hero=hero)
    if pic.isNull():
        _text(painter, (x, y, size, size), key or "?", 13, color, True, Qt.AlignCenter)
        return
    path = QPainterPath()
    path.addRoundedRect(x, y, size, size, 9, 9)
    painter.save()
    painter.setClipPath(path)
    painter.drawPixmap(QRect(x, y, size, size), pic)
    painter.restore()


def _header(painter, snapshot, hide_player_name):
    hid = str((snapshot.get("context") or {}).get("champion_id") or "")
    hero = next((r for r in snapshot.get("heroes", []) if str(r["id"]) == hid), {})
    name = hero.get("name") or hid or "未选择英雄"
    # Only the display name may be shared. Never fall back to a stable ID.
    player = "隐藏玩家 ID"
    if not hide_player_name:
        player = (snapshot.get("account") or {}).get("name") or player
    patch = (snapshot.get("data") or {}).get("patch") or "—"
    _icon(painter, hid, 28, 19, 64, ACCENT, hero=True)
    _text(painter, (110, 12, 389, 42), name, 29, TEXT, True)
    _text(painter, (111, 55, 389, 24), player, 15, MUTED)
    _text(painter, (506, 17, 225, 33), "海克斯大乱斗", 21, ACCENT, True, Qt.AlignRight)
    _text(painter, (506, 54, 225, 24), f"PATCH  {patch}", 14, MUTED, True, Qt.AlignRight)


def _augments(painter, snapshot):
    picks = _confirmed(snapshot)
    links = _active_links(snapshot, picks)
    _tile(painter, (22, 99, 716, 148), PANEL, 14)
    painter.setPen(QPen(QColor("#293d57"), 1))
    painter.drawLine(416, 115, 416, 231)
    _text(painter, (40, 109, 350, 25), f"已确认海克斯   /   {len(picks)}", 15, MUTED, True)
    if not picks:
        _text(painter, (40, 143, 350, 30), "尚未确认强化", 15, MUTED)
    # Bonus and transmute rewards can fill up to 16 slots. In dense rows
    # keep the rarity tint but give the full column width to the card name.
    columns = max(2, (len(picks) + 3) // 4)
    width = 374 // columns
    rows = 4 if len(picks) > 6 else 3
    for i, (key, row) in enumerate(picks.items()):
        x, y = 40 + (i % columns) * width, 138 + (i // columns) * (100 // rows)
        rarity, color = RARITY.get(row.get("rarity"), ("强化", MUTED))
        if columns > 2:
            _text(painter, (x, y, width - 5, 25), row.get("name") or key, 13, color, True)
            continue
        tint = QColor(color)
        tint.setAlpha(28)
        _tile(painter, (x, y + 2, 37, 21), tint, 5)
        _text(painter, (x, y + 2, 37, 21), rarity, 12, color, True, Qt.AlignCenter)
        _text(painter, (x + 44, y, 135, 25), row.get("name") or key, 15, color, True)
    _text(painter, (437, 109, 285, 25), f"联动亮点   /   {len(links)} 组", 15, ACCENT, True)
    if not links:
        _text(painter, (437, 143, 282, 30), "暂无可确认的正向联动", 15, MUTED)
    for i, (pair, why) in enumerate(links[:2]):
        y = 136 + 50 * i
        _text(painter, (437, y, 282, 24), pair, 16, TEXT, True)
        _text(painter, (437, y + 23, 282, 22), why, 13, MUTED)


def _build(painter, snapshot):
    slots = _slots(snapshot)
    _tile(painter, (22, 257, 716, 124), PANEL, 14)
    _text(painter, (40, 264, 270, 24), "本局出装", 15, MUTED, True)
    _text(painter, (502, 264, 100, 24), "●  已购", 13, ACCENT, True, Qt.AlignRight)
    _text(painter, (609, 264, 107, 24), "●  推荐备选", 13, GOLD, True, Qt.AlignRight)
    for i in range(6):
        x = 90 + i * 116
        if i >= len(slots):
            _tile(painter, (x - 26, 294, 52, 52), BG)
            _text(painter, (x - 26, 294, 52, 52), "—", 16, MUTED, align=Qt.AlignCenter)
            continue
        iid, name, owned = slots[i]
        color = ACCENT if owned else GOLD
        _icon(painter, iid, x - 24, 296, 48, color)
        _text(painter, (x - 56, 349, 112, 25), name, 13, color, align=Qt.AlignCenter)


def render_share_card(snapshot, *, hide_player_name=True) -> QImage:
    """Create a 760×420 build card on the Qt GUI thread, with privacy on by default."""
    image = QImage(760, 420, QImage.Format_RGB32)
    image.fill(QColor(BG))
    with QPainter(image) as painter:
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        glow = QLinearGradient(0, 0, 450, 150)
        glow.setColorAt(0, QColor("#163841"))
        glow.setColorAt(1, QColor(BG))
        painter.fillRect(image.rect(), glow)
        _header(painter, snapshot, hide_player_name)
        _augments(painter, snapshot)
        _build(painter, snapshot)
        _text(painter, (22, 384, 716, 32), "Generated by 海斗助手 · 本地统计与联动参考",
              13, MUTED, align=Qt.AlignCenter)
    return image
