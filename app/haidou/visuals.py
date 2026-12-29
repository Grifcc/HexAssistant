"""Offline images and augment text shared by the desktop and HUD."""
from __future__ import annotations

import base64
from functools import lru_cache
import html
import json
import re

from PySide6.QtGui import QPixmap

from lolhex.data.icons import BUNDLED, bundled_icons
from .offer_context import STACKED_TEAR

RARITY = {"prismatic": ("棱彩", "#caadff"), "gold": ("黄金", "#f6cf7b"), "silver": ("白银", "#c1d6ea")}


@lru_cache(maxsize=1)
def _portraits():
    try:
        return json.loads(BUNDLED.with_name("client_icons.json").read_text(encoding="utf-8"))["icons"]
    except (OSError, KeyError, ValueError):
        return {}


@lru_cache(maxsize=512)
def bundled_pixmap(key, hero=False) -> QPixmap:
    """Use the base item's art if the bundled pack lacks its stacked variant."""
    images = _portraits() if hero else bundled_icons().get("item", {})
    key = str(key)
    data = images.get(key)
    if not data and not hero and key in STACKED_TEAR:
        data = images.get(STACKED_TEAR[key])
    pic = QPixmap()
    if data:
        try:
            pic.loadFromData(base64.b64decode(data))
        except (ValueError, TypeError):
            pass
    return pic


def augment_description(catalog, aid) -> str:
    if not aid or not hasattr(catalog, "static_augment"):
        return ""
    row = catalog.static_augment(str(aid)) or {}
    desc = row.get("desc") or row.get("description") or ""
    if not desc and row.get("name"):
        return "当前资料暂无官方描述。"
    text = re.sub(r"</?(?:br|p|div|li)\b[^>]*>", "\n", desc, flags=re.I)
    text = html.unescape(re.sub(r"</?[a-zA-Z][^>]*>", "", text))
    return "\n".join(" ".join(line.split()) for line in text.splitlines() if line.strip())
