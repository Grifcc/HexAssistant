"""查自己的水平：名字#编号 → 区内前百分之几 + 分段。请求由官方模块发，公开源码里没有，见 official.py。

只返回前百分比、分段、近 30 天局数和数据日期，不返回分数。查询有次数限制。
"""

from __future__ import annotations

import html

import requests

from . import cloud, official
from .account import normalize_riot_id as normalize, valid_rank_result as valid_result


class RankError(Exception):
    """查不了：消息直接给用户看。"""


def lookup(riot_id: str, timeout: float = 10) -> dict:
    """返回 {"as_of", "results": [...]}；查不到或失败抛 RankError。"""
    riot_id = normalize(riot_id)
    name, sep, tag = riot_id.rpartition("#")
    if not sep or not name.strip() or not tag.strip():
        raise RankError("请填「名字#编号」，比如：提莫#12345")
    if not official.available():
        raise RankError("软件没装完整，查不了分：请重新下载安装包，覆盖安装一次" if official.broken()
                        else "这不是官方安装包，没有查分功能")
    snapshot = cloud.get()
    cfg = snapshot.get("rank") or {}
    if not cfg.get("enabled", True):
        raise RankError(cfg.get("message") or "查询暂时关闭，请稍后再试")
    try:
        status, body = official.rank(riot_id, cloud.assistant_sites("rank", snapshot), timeout)
    except requests.RequestException:
        raise RankError("连不上查询服务，请稍后再试")
    body = body if isinstance(body, dict) else {}
    if status == 200 and valid_result(body):
        return body
    error = body.get("error")
    if isinstance(error, str) and error:
        raise RankError(error)
    raise RankError("查询次数用完了，请稍后再试" if status == 429
                    else "查询服务暂时不可用，请稍后再试" if status >= 500 else f"查询失败（{status}）")


def top_pct(x: float) -> str:
    v = x * 100
    return f"{v:.2f}%" if v < 1 else f"{v:.1f}%" if v < 10 else f"{v:.0f}%"


def describe(res: dict) -> str:
    """一句话：前 3.1%（高分）· 艾欧尼亚 · 近 30 天 120 局 · 数据截至 10-16"""
    if not res or not res.get("results"):
        return ""
    # 主界面按富文本显示（用 <br> 换行）：服务器返回的文字一律转义，不能带标签进来
    e = html.escape
    r = res["results"][0]
    s = f"前 {top_pct(r['top'])}（{e(r['band_name'])}）· {e(r['region_name'])} · 近 30 天 {int(r['games'])} 局"
    if isinstance(res.get("as_of"), str) and res["as_of"]:
        s += f" · 数据截至 {e(res['as_of'][5:10])}"
    if r.get("solo_top"):
        s += f"<br>单排对局水平：相当于区内前 {top_pct(r['solo_top'])}（近 30 天单排 {_int(r.get('solo_games'))} 局）"
    if len(res["results"]) > 1:
        s += "<br>另有：" + "、".join(f"{e(x['region_name'])} {e(x['band_name'])}" for x in res["results"][1:3])
    return s


def _int(v) -> int:
    return int(v) if type(v) in (int, float) and v == v and abs(v) < 1e9 else 0
