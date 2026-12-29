"""Small, explainable 16.24 tie-breakers. The caller guards the data patch.

The weights are ordering preferences, never extra win-rate points. Use only
publicly supplied in-game evidence. Unknown time, teams or inventory are neutral.
"""
from collections import Counter

from .match_data import hidden, stable_id


# The snapshot classifies these finished items as "other".
STACKED_TEAR = {"3040": "3003", "3042": "3004", "3121": "3119", "2530": "2526"}
FUSED_REWARDS = {"223069", "226668", "228002", "994403"}


# These rewards grow through repeated hits, takedowns, or quest progress.
_GROWTH = {
    "1068": ("循环往复", "命中叠急速"),
    "1154": ("海牛阿福的勇士", "攒击杀参与"),
    "1388": ("无限循环往复", "参团叠急速"),
    "1390": ("超凡邪恶", "命中叠法强"),
    "2055": ("多重射击", "完成命中任务"),
    "2083": ("牙仙子", "拾牙叠穿透"),
    "2103": ("狙神飞星", "完成狙击任务"),
    "2116": ("威能之追求", "完成命中任务"),
    "3016": ("伤不过三", "三连击叠伤害"),
    "3048": ("弹跳蜜蜂", "完成弹跳任务"),
    "3053": ("热舞怪兽", "参团叠生命"),
}
# Candidate -> verified name, finished-item tag, reason, incompatible conversions.
_GEAR = {
    "1002": ("尖端发明家", "Active", "已有主动装备可缩短冷却", ()),
    "1029": ("虚幻武器", "OnHit", "技能可触发已有装备的攻击特效", ()),
    "1030": ("尤里卡", "SpellDamage", "法强装备可提供更多急速", ("1206",)),
    "1048": ("珠光护手", "CriticalStrike", "已有暴击装支持技能暴击", ()),
    "1056": ("由心及物", "Mana", "已有法力装可转生命", ("3059",)),
    "1077": ("灵魂虹吸", "CriticalStrike", "已有暴击装更易触发吸血", ()),
    "1080": ("会心防御", "CriticalStrike", "已有暴击装支持会心防御", ()),
    "1098": ("急急小子", "AbilityHaste", "已有技能急速可转移速", ()),
    "1129": ("神射法师", "SpellDamage", "法强装备增加普攻附伤", ("1206",)),
    "1181": ("重量级打击手", "Health", "生命装提升普攻附伤", ()),
    "1311": ("溢流", "Mana", "法力装提高溢流收益", ("3059",)),
    "1328": ("暴击律动", "CriticalStrike", "已有暴击装易触发叠速", ("2018", "3018")),
    "2010": ("双发快射", "OnHit", "已有攻击特效装备", ()),
    "3059": ("没法力，没问题", "Mana", "装备法力可转为法强", ("1206",)),
    "3060": ("单曲红人", "AbilityHaste", "已有急速可提高技能伤害", ()),
    "3063": ("溺水之赠礼", "Health", "已有生命装可转穿甲", ()),
    "3123": ("珠光手镯", "CriticalStrike", "已有暴击装支持技能暴击", ()),
    "3264": ("秘术卫士", "SpellBlock", "已有魔抗装可放大魔抗", ()),
    "3265": ("坚不可破", "Armor", "已有护甲装可放大护甲", ()),
}
_QUEST = {
    "1152": ("钢化你心", {"3084"}, "已持有任务装备心之钢"),
    "1361": ("艾卡西亚的陷落", {"3068", "6664"}, "已有献祭任务所需成装"),
    "2141": ("终极九头蛇", {"3074", "3748", "6698"}, "已有九头蛇任务所需成装"),
}
_FIELD = {
    "1025": "俯冲轰炸", "1028": "侵蚀", "1036": "火上浇油", "1072": "炽烈黎明",
    "1084": "穿针引线", "1133": "魔法飞弹", "1301": "神圣干预", "2098": "吃过路兵",
    "2102": "高压锅", "3134": "孤勇者", "3264": "秘术卫士", "3265": "坚不可破",
}


def is_finished_item(iid, meta):
    return meta.get("category") == "complete_equipment" or iid in STACKED_TEAR or iid in FUSED_REWARDS


def _inventory(catalog, items):
    ids, tags = set(), Counter()
    for item in items or ():
        iid = str(item)
        if iid in ids:
            continue
        meta = catalog.static_item(iid)
        if is_finished_item(iid, meta):
            ids.add(iid)
            types = meta.get("tags") or meta.get("types")
            if not types and iid in STACKED_TEAR:
                base = catalog.static_item(STACKED_TEAR[iid])
                types = base.get("tags") or base.get("types")
            tags.update(set(types or ()))
    return ids, tags


def _timing(context, activity):
    elapsed = context.get("game_time")
    if not isinstance(elapsed, (int, float)) or isinstance(elapsed, bool) or elapsed < 0:
        return None
    # K/DA rewards and transmute results do not advance ordinary pick rounds.
    picks = set(context.get("confirmed_augments") or ()) - set(context.get("extra_augments") or {})
    if elapsed <= 240 and len(picks) <= 1:
        return .3, f"前期有更多时间{activity}"
    if elapsed >= 900 or (elapsed >= 600 and len(picks) >= 3):
        return -.4, f"后期{activity}的时间较少"
    return None


def _team(row):
    team = str(row.get("team") or "").upper()
    return {"100": "100", "ORDER": "100", "200": "200", "CHAOS": "200"}.get(team)


def _composition(catalog, context):
    rows = [p for p in context.get("participants") or () if isinstance(p, dict) and not hidden(p)]
    player = context.get("player_identity")
    identity = stable_id(player) if isinstance(player, dict) else ""
    mine = [p for p in rows if p.get("side") == "self" or p.get("is_self")
            or (identity and stable_id(p) == identity)]
    counts = Counter()
    if len(mine) != 1 or not (team := _team(mine[0])):
        return counts
    if identity and stable_id(mine[0]) not in ("", identity):
        return counts
    seen_ids, seen_heroes = set(), set()
    for p in rows:
        if p is mine[0] or not (other := _team(p)):
            continue
        side = "ally" if other == team else "enemy"
        if p.get("side") and p["side"] != side:
            continue
        hero = str(p.get("champion_id") or "")
        if not hero and p.get("champion_name"):
            hero = catalog.store.resolve_hero(p["champion_name"])
        roles = catalog.static_hero(hero).get("roles") if hero else None
        if not roles:
            continue
        # Discard duplicate observations, never identify players by hero.
        sid = stable_id(p)
        if (sid and sid in seen_ids) or (side, hero) in seen_heroes:
            continue
        if sid:
            seen_ids.add(sid)
        seen_heroes.add((side, hero))
        if side == "ally":
            counts["ally_tank"] += "tank" in roles
            counts["ally_carry"] += "marksman" in roles or "mage" in roles
            continue
        _, tags = _inventory(catalog, p.get("items"))
        counts["tank"] += "tank" in roles
        counts["resists"] += "Armor" in tags or "SpellBlock" in tags
        counts["health"] += tags["Health"] >= 2 or ("tank" in roles and "Health" in tags)
        counts["ad"] += "marksman" in roles and "Damage" in tags
        counts["ap"] += "mage" in roles and "SpellDamage" in tags
    return counts


def _matchup(catalog, context, aid):
    n = _composition(catalog, context)
    if aid in {"1028", "1084"}:
        if n["resists"] >= 2:
            return .45, "多名对手已有抗性装，利于破防"
        if n["tank"] >= 2:
            return .2, "对方多坦，考虑破防"
    if aid in {"1025", "1036", "1133", "2098"}:
        if n["health"] >= 2:
            return .45, "敌方多人堆血，按生命值打伤害"
        if n["tank"] >= 2:
            return .2, "对方多坦，百分比伤害适配"
    if aid == "3264" and n["ap"] >= 2:
        return .25, "敌方多名法师已出法强装"
    if aid == "3265" and n["ad"] >= 2:
        return .25, "敌方多名射手已出攻击装"
    if aid == "1072" and n["ally_carry"] >= 2:
        return .2, "队友多法师射手，可接力触发"
    if aid in {"2102", "3134", "1301"}:
        roles = catalog.static_hero(context["champion_id"]).get("roles") or ()
        if "tank" in roles or "fighter" in roles:
            if aid == "1301" and n["ally_tank"] >= 2:
                return .2, "我方多前排，近身可共享免伤"
            if aid != "1301" and n["tank"] >= 2:
                return .2, "对方多坦，近身时更易发挥"
    return None


def offer_adjustments(catalog, context, aid: str) -> list[tuple[float, str]]:
    """Return at most one hint per evidence source, strongest first."""
    if aid not in _GROWTH and aid not in _GEAR and aid not in _QUEST and aid not in _FIELD:
        return []
    if not context.get("champion_id") or not catalog.static_hero(context["champion_id"]):
        return []
    name = catalog.static_augment(aid).get("name")
    if not name:
        return []
    out = []
    if aid in _GROWTH:
        expected, activity = _GROWTH[aid]
        if name == expected and (timing := _timing(context, activity)):
            out.append(timing)
    if aid in _GEAR or aid in _QUEST:
        ids, tags = _inventory(catalog, context.get("items"))
        if aid in _GEAR:
            expected, tag, why, blocked = _GEAR[aid]
            if name == expected and tags[tag] and not set(blocked).intersection(context.get("confirmed_augments") or ()):
                out.append((.35 if tags[tag] >= 2 else .2, why))
        if aid in _QUEST:
            expected, required, why = _QUEST[aid]
            if name == expected and required & ids:
                out.append((.5, why))
    if (_FIELD.get(aid) == name and context.get("phase") in (None, "ingame")
            and (hint := _matchup(catalog, context, aid))):
        out.append(hint)
    return sorted(out, key=lambda entry: -abs(entry[0]))
