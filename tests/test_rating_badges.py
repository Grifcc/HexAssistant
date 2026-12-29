"""Render only synthetic offers into transparent Qt widgets, without a game."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication

from haidou.badges import AboveCardBadges
from lolhex.vision import window as win
from lolhex.vision.detector import Calibration


@pytest.fixture(scope="module")
def qt():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def scene(qt, monkeypatch):
    monkeypatch.setattr(win, "set_drawn", lambda *_: None)
    layer = AboveCardBadges()
    rect = win.Rect(0, 0, 1920, 1080)
    boxes = [(round(l * rect.width), round(t * rect.height), round(r * rect.width), round(b * rect.height))
             for l, t, r, b in Calibration.default(rect.width, rect.height, 3).boxes]
    slots = [
        dict(index=0, augment_id="1097", name="巫师式思考", grade="顶级", grade_color="#ffb35e",
             verdict="best", score=0.37, priority=1.12, rank=17, rank_total=43, rarity="silver",
             win=.501, context_hint="尤里卡联动 · 法强转为技能急速"),
        dict(index=1, augment_id="1136", name="扇巴掌", grade="顶级", grade_color="#ffb35e",
             verdict="ok", score=.65, win=.504),
        dict(index=2, augment_id="1044", name="冰寒", grade="人上人", grade_color="#c0a0ff",
             verdict="ok", score=.2, win=.499),
    ]
    snap = {"offer": {"boxes": boxes}, "evaluation": {"hero_id": "1", "slots": slots}}
    band = layer.band(rect, boxes)
    layer.origin = QPoint(band.left, band.top)
    layer.resize(round(band.width / layer._scale()), round(band.height / layer._scale()))
    layer.snapshot = snap
    yield layer, snap, slots
    layer.close()


def test_same_grade_independent_pick_and_mechanic_with_original_win_rate(scene):
    layer, snap, slots = scene
    rows = layer._badge_layout(snap)
    assert all("顶级" in r[1] for r in rows[:2])
    assert ["本轮首选" in r[1] for r in rows] == [True, False, False]
    assert rows[0][3][0] == slots[0]["context_hint"]
    assert "胜率50.1%" in rows[0][3][1] and "排序 +1.1" in rows[0][3][1]
    assert "基础 +0.4" not in rows[0][3][1]
    assert layer.windowFlags() & Qt.WindowTransparentForInput
    snap["settings"] = {"show_winrate": False}
    assert "50.1%" not in str(layer._badge_layout(snap)[0][3])


@pytest.mark.parametrize("grade,color", [("夯", "#ff7381"), ("顶级", "#ffb35e"), ("人上人", "#c0a0ff"),
                                          ("NPC", "#89baff"), ("拉完了", "#9eaab9")])
def test_five_grade_colors_render_in_real_window(scene, grade, color):
    layer, snap, slots = scene
    slots[0].update(grade=grade, grade_color=color)
    row = layer._badge_layout(snap)[0]
    assert grade in row[1] and row[2].name() == color
    rendered = layer.grab().toImage()
    # These are 1080p physical pixels. The painter already cancels Qt scaling.
    pixel = rendered.pixelColor(row[4].x() + 15, row[4].y() + 15)
    assert pixel.name() == color


def test_weak_offer_warning_confirmation_and_no_data(scene):
    layer, snap, slots = scene
    slots[0].update(grade="NPC", refresh_recommended=True, sample_warning=True)
    slots[1].update(already_confirmed=True, verdict="best")
    slots[2].update(grade=None, verdict="nodata", score=None, win=None, basis="excluded")
    first, taken, empty = layer._badge_layout(snap)
    assert "保底" in first[1] and "可刷" in first[1] and "样本偏少" in str(first[3])
    assert "已记录" in taken[1] and "★" not in taken[1] and not taken[3]
    assert "暂无数据" in empty[1] and "无可靠数据" in str(empty[3])


def test_two_link_reasons_fit_above_one_card_without_removing_win_rate(scene):
    layer, snap, slots = scene
    reasons = [slots[0]["context_hint"], "神射法师联动 · 普攻附带法强伤害"]
    slots[0]["rule_reasons"] = reasons
    first = layer._badge_layout(snap)[0]
    assert first[3][:2] == reasons and "胜率50.1%" in first[3][2]
    assert layer.origin.y() + first[4].bottom() < .17 * 1080


def test_long_mechanic_and_item_hint_stay_clear_of_card_and_neighbor(scene):
    layer, snap, slots = scene
    slots[0].update(context_hint="纯粹主义者联动 · 提升技能急速后可以更频繁地触发技能回血",
                    item_hint={"items": [{"name": "黯炎火炬"}]})
    one, two, _ = layer._badge_layout(snap)
    assert "触发技能回血" in "".join(one[3]) and "黯炎火炬" in one[3][-1]
    assert len(one[3]) == 4 and one[4].top() > 0
    assert one[4].right() < two[4].left()
    assert layer.origin.y() + one[4].bottom() < .17 * 1080
    snap["offer"]["pending_columns"] = [False, True, False]
    assert layer._badge_layout(snap)[0][4] == one[4]
