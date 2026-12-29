"""Local account data helpers shared by legacy settings and log redaction."""

import re

_INVISIBLE = re.compile(r"[\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]")


def strip_invisible(text: str) -> str:
    """移除从游戏客户端复制文本时可能带上的方向控制符等不可见字符。"""
    return _INVISIBLE.sub("", text)


def normalize_riot_id(riot_id: str) -> str:
    s = strip_invisible(riot_id or "").replace("＃", "#")
    return re.sub(r"\s*#\s*", "#", s).strip()


def _fraction(value) -> bool:
    return type(value) in (int, float) and 0 <= value <= 1


def valid_rank_result(body) -> bool:
    """校验旧版客户端缓存的区服排名数据。"""
    if not isinstance(body, dict) or not isinstance(body.get("results"), list) or not body["results"]:
        return False
    if body.get("as_of") and not isinstance(body["as_of"], str):
        return False
    for row in body["results"]:
        if (not isinstance(row, dict) or not _fraction(row.get("top"))
                or not all(isinstance(row.get(name), str) for name in ("band", "band_name", "region_name"))
                or type(row.get("games")) is not int or row["games"] < 0):
            return False
        if row.get("solo_top") is not None and not _fraction(row["solo_top"]):
            return False
    return True
