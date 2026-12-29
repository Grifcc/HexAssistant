"""Geometry regression with the KIWI title calibration observed at 4K / 175%."""
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication

from haidou.badges import AboveCardBadges, free_side_width
from haidou import overlay
from lolhex.vision import window as win
from lolhex.vision.detector import DEFAULT_BOXES, _layout_boxes


@pytest.fixture(scope="module")
def qt():
    return QApplication.instance() or QApplication([])


def game_case(rect, count, hint=False):
    boxes = [(rect.left + round(x0 * rect.width), rect.top + round(y0 * rect.height),
              rect.left + round(x1 * rect.width), rect.top + round(y1 * rect.height))
             for x0, y0, x1, y1 in _layout_boxes(DEFAULT_BOXES, count)]
    slots = [dict(index=i, augment_id=str(i + 1), verdict="best" if i == 0 else "reroll",
                  score=-2.2, rank=4, rank_total=45, rarity="prismatic") for i in range(count)]
    if hint:
        slots[0]["item_hint"] = {"items": [{"name": "黯炎火炬"}, {"name": "兰德里的折磨"}]}
    return {"evaluation": {"slots": slots, "hero_id": "876"},
            "offer": {"boxes": boxes, "slots": [s["augment_id"] for s in slots], "padded": True}}


@pytest.mark.parametrize("width,height,dpr", [(3840, 2160, 1.75), (2560, 1440, 1.5),
                                               (1920, 1080, 1.25), (1280, 720, 1.0)])
@pytest.mark.parametrize("count", [3, 4])
def test_all_badges_fit_outside_the_cards(qt, monkeypatch, width, height, dpr, count):
    rect = win.Rect(-width, 73, width, height)
    snapshot = game_case(rect, count, hint=True)
    layer = AboveCardBadges()
    monkeypatch.setattr(layer, "_scale", lambda: dpr)
    band = layer.band(rect, snapshot["offer"]["boxes"])
    layer.origin = QPoint(band.left, band.top)
    layer.target_h = height
    assert layer.windowFlags() & Qt.WindowTransparentForInput
    unit = height / 1080
    rows = layer._badge_layout(snapshot)
    assert len(rows) == count and len({row[4].bottom() for row in rows}) == 1
    assert "黯炎火炬" in rows[0][3][-1]
    for box, row in zip(snapshot["offer"]["boxes"], rows):
        bounds = row[4]
        assert not row[0].get("item_hint") and row[5] is None
        assert abs(band.left + bounds.center().x() * unit - (box[0] + box[2]) / 2) < 4
        top = band.top + bounds.top() * unit
        bottom = band.top + (bounds.bottom() + 1) * unit
        assert rect.top < band.top < top < bottom < band.bottom
        assert bottom < rect.top + .17 * height  # actual card top is at ~.178 H
    snapshot["offer"]["pending_columns"] = [False, True] + [False] * (count - 2)
    remaining = layer._badge_layout(snapshot)
    assert [row[4] for row in remaining] == [row[4] for i, row in enumerate(rows) if i != 1]
    layer.close()


@pytest.mark.parametrize("count", [3, 4])
def test_shop_uses_free_space_or_temporarily_collapses(qt, monkeypatch, count):
    monkeypatch.setattr(overlay, "_native_available", lambda: False)
    drawn = {}
    monkeypatch.setattr(win, "set_drawn", lambda key, rs: drawn.update({key: rs}))
    panel = overlay.EquipmentPanel(SimpleNamespace())
    monkeypatch.setattr(panel, "devicePixelRatioF", lambda: 1.75)
    large = win.Rect(0, 0, 3840, 2160)
    small = win.Rect(0, 0, 1280, 720)
    data = game_case(large, count)
    data["context"] = {"session_id": "session", "offer": data["offer"]["slots"]}
    panel.update_from(data)
    panel.place(large)
    qt.processEvents()
    bounds = drawn[overlay.DRAW_KEY][0]
    assert bounds.left >= large.right - free_side_width(large, count)
    assert panel.body.isVisible() and panel.offer_heading.isVisible()
    panel.place(small)
    qt.processEvents()
    assert panel.body.isHidden()
    assert drawn[overlay.DRAW_KEY][0].bottom < small.height * .17
    panel.update_from({**data, "context": {**data["context"], "offer": []}})
    qt.processEvents()
    assert panel.body.isVisible() and panel.offer_buttons[count - 1].isVisible()
    panel.close()
