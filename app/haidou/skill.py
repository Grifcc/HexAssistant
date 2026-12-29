"""Import explicitly sourced estimates; this module does not calculate MMR."""
from __future__ import annotations

import json
import math
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

from .history import iso_time, text


class SkillError(ValueError):
    pass


def score_from_text(value):
    """Recognize a labelled estimate, never an unrelated KDA or player tag."""
    pattern = r"(?:隐藏分|预估海斗分|预估海克斯分|海斗分)[\s:：]*([1-9]\d{1,4})(?![\d.％%])"
    scores = {int(v) for v in re.findall(pattern, value)}
    if len(scores) != 1:
        raise SkillError("请只截取一个玩家的「隐藏分」标题和数字，或手动输入分数。")
    return scores.pop()


def score_from_image(image):
    from lolhex.vision.ocr import OCR
    import cv2
    import numpy as np
    data = cv2.imdecode(np.frombuffer(image, dtype=np.uint8), cv2.IMREAD_COLOR)
    if data is None or data.shape[0] * data.shape[1] > 24_000_000:
        raise SkillError("图片无法识别，请裁剪至分数附近再粘贴")
    lines = [l for l in OCR.get().detect(data) if l.score >= 0.65]
    candidates = []
    for label in lines:
        if not re.search("隐藏分|海斗分|海克斯分", label.text):
            continue
        candidates.append(label.text)
        for line in lines:
            if not re.fullmatch(r"\s*\d{2,5}\s*", line.text):
                continue
            below = (0 < line.cy - label.cy <= 6 * label.h + line.h
                     and abs(line.box[0] - label.box[0]) <= max(line.h, 2 * label.h))
            right = (abs(line.cy - label.cy) <= label.h and 0 <= line.box[0] - label.box[2] <= 4 * label.h)
            if below or right:
                candidates.append(label.text + " " + line.text)
    return score_from_text(" | ".join(candidates))


def observed_estimate(account, score, source, note=""):
    if not account.get("id") or not account.get("region"):
        raise SkillError("请先连接客户端，核实当前玩家。")
    if not isinstance(score, int) or not 1 <= score <= 99999:
        raise SkillError("请填入查分结果中的整数")
    return normalize_score({"player_id": account["id"], "name": account.get("name"), "region": account["region"],
                            "source": source, "as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                            "score": score, "note": note or "记录时间为本地采集时刻，非官方 MMR"})


def normalize_score(row):
    if not isinstance(row, dict):
        raise SkillError("每条评分必须是对象")
    identity = text(row.get("player_id") or row.get("id"))
    region, source = text(row.get("region")), text(row.get("source"))
    date = row.get("as_of") or row.get("date")
    if not identity or not region or not source or not date:
        raise SkillError("评分记录必须包含 player_id、region、source 和 as_of")
    score = row.get("score", row.get("value"))
    if isinstance(score, bool) or not isinstance(score, (float, int)) or not math.isfinite(score):
        raise SkillError("score 必须是有限数字；没有评分时请勿导入占位分数")
    out = {"id": identity, "player_id": identity, "name": text(row.get("name"), identity),
           "region": region, "source": source, "as_of": iso_time(date), "score": score,
           "kind": "imported_estimate", "note": text(row.get("note"), "外部预估记录，非官方 MMR")}
    if row.get("games") is not None:
        if type(row["games"]) is not int or row["games"] < 0:
            raise SkillError("games 必须为非负整数")
        out["games"] = row["games"]
    return out


class SkillStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._rows = []
        if self.path.exists():
            try:
                body = json.loads(self.path.read_text(encoding="utf-8-sig"))
                self._rows = [normalize_score(r) for r in body]
            except (ValueError, OSError, TypeError):
                raise SkillError("本地评分记录损坏，请保留原文件后重新导入") from None

    def import_file(self, path):
        path = Path(path)
        if path.stat().st_size > 5 * 1024 * 1024:
            raise SkillError("评分文件超过 5 MiB")
        try:
            body = json.loads(path.read_text(encoding="utf-8-sig"))
        except (ValueError, UnicodeError):
            raise SkillError("评分文件不是有效的 UTF-8 JSON") from None
        rows = body.get("scores") if isinstance(body, dict) and "scores" in body else body
        if isinstance(rows, dict):
            rows = [rows]
        if not isinstance(rows, list) or len(rows) > 10000:
            raise SkillError("评分文件应为记录数组或含 scores 数组的对象")
        return self.save_rows(rows)

    def latest(self, account):
        if not account.get("id") or not account.get("region"):
            return None
        with self._lock:
            found = (r for r in self._rows if r["player_id"] == account["id"]
                     and r["region"].casefold() == account["region"].casefold())
            record = max(found, key=lambda r: r["as_of"], default=None)
            return dict(record) if record else None

    def save_rows(self, rows):
        normalized = [normalize_score(r) for r in rows]
        with self._lock:
            def key(r):
                return (r["region"], r["player_id"], r["source"], r["as_of"])
            merged = {key(r): r for r in self._rows}
            incoming = {key(r): r for r in normalized}
            changed = sum(merged.get(k) != r for k, r in incoming.items())
            merged.update(incoming)
            updated = sorted(merged.values(), key=lambda r: r["as_of"], reverse=True)
            temp = self.path.with_suffix(self.path.suffix + ".tmp")
            temp.write_text(json.dumps(updated, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temp, self.path)
            self._rows = updated
        return changed

    def list_scores(self, query=""):
        q = text(query).casefold()
        with self._lock:
            return [dict(r) for r in self._rows if not q or any(q in r[k].casefold() for k in ("name", "player_id", "region", "source"))]
