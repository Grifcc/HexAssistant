"""Public observations plus a small, versioned set of explainable mechanics.

Observed win rates are never increased by a rule.  ``priority`` is a local
ordering heuristic, whereas ``score`` retains upstream's statistical meaning.
Item completion rates are descriptive outcomes, not causal purchase effects.
"""
from __future__ import annotations

from collections import Counter
from contextlib import nullcontext
from copy import deepcopy
from functools import lru_cache
import json
import math
from pathlib import Path

from lolhex import recommend as upstream
from .offer_context import STACKED_TEAR, enemy_profile, is_finished_item, offer_adjustments
from .offer_rating import rank_offer, rate, synergy_adjustments, synergy_counts, synergy_index


RULE_NOTE = "机制规则参考，不代表组合胜率提升"

# KIWI solo custom, idle at spawn: 1400 at 0:50, 1502 at 1:11,
# 1816.5 at 1:48. These samples fit the first 8.5-gold tick at 1:00.
PASSIVE_GOLD_PER_SECOND = 8.5
FIRST_GOLD_TICK = 60
MAYHEM_QUEUES = {"2400", "2401", "2410", "3240", "3270"}
_AUTO_PROFILE = object()


def passive_wait_seconds(shortfall, game_time=None):
    """Full seconds until sufficient passive income, using unrounded gold."""
    if shortfall <= 0:
        return 0
    ticks = math.ceil(shortfall / PASSIVE_GOLD_PER_SECOND)
    if game_time is not None and game_time < FIRST_GOLD_TICK:
        # The first payment is already included in ticks.
        return math.ceil(FIRST_GOLD_TICK - game_time) + ticks - 1
    return ticks


@lru_cache(maxsize=1)
def _rules():
    return json.loads(Path(__file__).with_name("rules.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _item_recipes():
    return json.loads(Path(__file__).with_name("item_recipes.json").read_text(encoding="utf-8"))


def _patch(value):
    return ".".join(str(value or "").split(".")[:2])


def _rules_enabled(catalog, context):
    metadata = catalog.metadata
    patch = _patch(metadata.get("patch"))
    static_patch = _patch(metadata.get("static_patch") or patch)
    live_patch = _patch(context.get("patch") or patch)
    return (patch in _rules()["patches"] and patch in synergy_index()[0]["patches"]
            and static_patch == patch and live_patch == patch)


def rule_coverage(catalog, context=None):
    """UI/documentation may show exactly what the small rule library covers."""
    enabled = _rules_enabled(catalog, context or {})
    pairs, conflicts, directions = synergy_counts()
    return {
        "enabled": enabled,
        "patches": list(_rules()["patches"]),
        "equipment_rules": len(_rules()["rules"]),
        "objective_rules": len(_rules()["objectives"]),
        "attribute_rules": len(_rules()["attribute_rules"]),
        "augment_synergies": pairs,
        "augment_conflicts": conflicts,
        "synergy_directions": directions,
        "source": _rules()["source"],
        "note": "联动与冲突按已选强化逐项核对，未覆盖的组合沿用英雄统计。"
                if enabled else "版本未匹配，已停用机制规则，仅使用基础统计。",
    }


def _matches_augment(catalog, augment_id, expected_name):
    return catalog.static_augment(str(augment_id)).get("name") == expected_name


def _rule_allowed(catalog, context, rule):
    hero_id = str(context.get("champion_id") or "")
    if not hero_id or not catalog.static_hero(hero_id):
        return False
    selected = {str(a) for a in context.get("confirmed_augments", [])}
    if selected.intersection(rule.get("blocked_by", [])):
        return False
    if hero_id in rule.get("excluded_heroes", []):
        return False
    roles = rule.get("requires_roles")
    if roles and not set(catalog.static_hero(hero_id).get("roles") or []).intersection(roles):
        return False
    return _matches_augment(catalog, rule["augment_id"], rule["augment_name"])


def _owned(catalog, context):
    ids = {str(i) for i in context.get("items", []) if i}
    # Mode-specific/upgraded item IDs sometimes share a display name.
    names = {catalog.static_item(i).get("name") for i in ids}
    names.discard(None)
    names.discard("")
    return ids, names


def _is_owned(catalog, item_id, owned_ids, owned_names):
    return item_id in owned_ids or catalog.static_item(item_id).get("name") in owned_names


def _destiny_scope_note(catalog, context):
    dataset = getattr(catalog.store, "dataset", None)
    meta = getattr(dataset, "meta", {}) or {}
    scope = meta.get("components", {}).get("destiny", {})
    if str(context.get("champion_id") or "") in {str(i) for i in scope.get("excluded_heroes", [])}:
        return "命运之武器条件表不覆盖该英雄，退回普通统计与机制参考"
    selected = {str(i) for i in context.get("confirmed_augments", [])}
    excluded = {str(i) for i in scope.get("excluded_coexisting_augment_ids", [])}
    if selected.intersection(excluded):
        return "命运之武器条件表排除了本局另持的强化，不用于该组合，退回普通统计与机制参考"
    return ""


def evaluate_offer(catalog, context):
    """Keep upstream's complete slot format for the original overlay badges."""
    hero_id = str(context["champion_id"]) if context.get("champion_id") else None
    offer = [str(i) if i else None for i in context.get("offer", [])][:4]
    with getattr(catalog, "lock", nullcontext()):
        catalog.store.set_band(None if context.get("band", "all") == "all" else context["band"])
        result = deepcopy(upstream.evaluate(catalog.store, hero_id, offer))
        enabled = _rules_enabled(catalog, context)
        selected = {str(i) for i in context.get("confirmed_augments", [])}
        owned_ids, owned_names = _owned(catalog, context)
        for row in result["slots"]:
            aid = row.get("augment_id")
            row["id"] = aid
            row.setdefault("name", catalog.augment_name(aid) if aid else "未识别")
            row.setdefault("win", None)
            row.setdefault("games", None)
            destiny_scope_note = _destiny_scope_note(catalog, context) if aid == "3081" else ""
            if destiny_scope_note:
                row.pop("item_hint", None)
                row["reasons"].append(destiny_scope_note)
            row["statistical_verdict"] = row["verdict"]
            row["already_confirmed"] = bool(aid and aid in selected)
            adjustments = []
            disabled = False
            if row["already_confirmed"]:
                row["reasons"].append("本局已确认此海克斯，请检查候选识别或手动记录")
            elif enabled and hero_id and aid and catalog.static_hero(hero_id):
                adjustments, disabled = synergy_adjustments(catalog, selected, aid)
                if disabled:
                    rate(row, adjustments, 0, disabled=True)
                    continue
                for rule in _rules()["rules"] + _rules()["objectives"]:
                    if rule["augment_id"] != aid or rule["kind"] != "upgrade":
                        continue
                    if _rule_allowed(catalog, context, rule) and any(
                        _is_owned(catalog, i, owned_ids, owned_names) for i in rule["item_ids"]
                    ):
                        adjustments.append((1.0, "已持有对应装备，可直接升级"))
                        break
                adjustments.extend(offer_adjustments(catalog, context, aid))
            rate(row, adjustments, _uncertainty(row))

        rank_offer(result)
        result["rule_coverage"] = rule_coverage(catalog, context)
        result["session_id"] = context.get("session_id")
        result["revision"] = context.get("revision")
        return result


def _rate(row):
    value = row.get("win_rate", row.get("win"))
    if value is None and row.get("games") and row.get("wins") is not None:
        value = row["wins"] / row["games"]
    if type(value) in (float, int) and math.isfinite(value) and 0 <= value <= 1:
        return float(value)
    return None


def _wilson(row):
    n, p = row.get("games") or 0, _rate(row)
    if not n or p is None:
        return 0.0
    z2 = 1.96 ** 2
    return (p + z2 / (2 * n) - 1.96 * math.sqrt((p * (1 - p) + z2 / (4 * n)) / n)) / (1 + z2 / n)


def _uncertainty(row):
    # Retain the upstream hero/band shrinkage. Apply a partial 95% Wilson
    # margin only beyond 0.45 pp, to avoid demoting solid niche picks.
    if row.get("basis") != "hero_win":
        return 0.0
    games = row.get("games_all") or row.get("games") or 0
    win = row.get("win_all") if row.get("games_all") else row.get("win")
    if not games or win is None:
        return 0.0
    lower = _wilson({"games": games, "win": win})
    return round(min(2.0, max(0.0, ((win - lower) * 100 - 0.45) * 0.45)), 3)


class _Shop:
    """Interpret only known recipe edges in the active public snapshot."""

    def __init__(self, catalog, context, selected, enabled):
        self.gold = context.get("gold")
        self.game_time = context.get("game_time")
        queue = str(context.get("queue_id") or "")
        # Manual trials, previews and Live-only sessions assume Mayhem.
        self.mayhem = queue in ("", "0") or queue in MAYHEM_QUEUES
        self.ids, self.names = _owned(catalog, context)
        self.owned_counts = Counter(str(i) for i in context.get("items", []) if i)
        self.meta = catalog.item_metadata() if hasattr(catalog, "item_metadata") else {}
        # Count actual items before expanding any ownership aliases or
        # consumed quest items. Those are filters, not additional slots.
        self.complete = {iid for iid in self.ids
                         if is_finished_item(iid, self.meta.get(iid) or catalog.static_item(iid))}
        self.ingredients = {}
        self.boots = set()
        metadata = catalog.metadata
        data_patch = _patch(metadata.get("patch"))
        same_patch = bool(data_patch) and data_patch == _patch(context.get("patch") or data_patch)
        for iid, meta in self.meta.items():
            if meta.get("name") in self.names:
                self.ids.add(iid)
            if "Boots" in meta.get("types", []) and iid != "1001":
                self.boots.update([iid, *meta.get("into", [])])
            if same_patch:
                for target in dict.fromkeys(map(str, meta.get("into", []))):
                    self.ingredients.setdefault(target, []).append(iid)
        # A stacked tear item counts as its original finished item. A spent
        # armguard still composes into Zhonya's but cannot be bought separately.
        known_recipes = same_patch and data_patch in _rules()["patches"]
        if known_recipes:
            for upgraded, base in STACKED_TEAR.items():
                if upgraded in self.ids:
                    self.ids.add(base)
            if "2421" in self.ids:
                self.ids.add("2420")
                self.owned_counts["2420"] += self.owned_counts.pop("2421", 0)
            self.ingredients["3157"] = [i for i in self.ingredients.get("3157", []) if i != "2421"]
        self.recipes = self._exact_recipes(catalog, data_patch, metadata.get("static_patch")) if same_patch else {}
        self.has_boots = bool(self.ids & self.boots) or (enabled and "1343" in selected)
        self.full = len(self.complete) + bool(self.ids & self.boots) >= 6
        self.boots_only = len(self.complete) == 5 and "1001" in self.ids
        # Count known inventory slots only, excluding trinkets and quest IDs.
        inventory = [str(i) for i in context.get("items", []) if str(i) in self.meta]
        self.no_free_slot = len(inventory) >= 6
        self.opening = not inventory and (context.get("game_time") or 0) < 90
        # Prefer variety within similar families. The two quests explicitly
        # require multiple members of a family, unlike the regular build.
        self.families = []
        if enabled:
            self.families = [{"3033", "3036", "6694"}, {"3135", "3137"},
                             {"3078", "3100", "3508", "6662", "2510"},
                             {"3003", "3004", "3119", "2526"}]
            if "1361" not in selected:
                self.families.append({"3068", "6664"})
            if "2141" not in selected:
                self.families.append({"3074", "3748", "6698", "6631"})
        if known_recipes:
            for rule in _rules()["objectives"]:
                # The fused item can be observed even if the player never
                # recorded the augment. Do not infer an augment selection.
                if rule.get("reward_name") in self.names:
                    self.ids.update(rule["item_ids"])
        self.excluded = set().union(*(group for group in self.families if group & self.ids))
        self._quotes = {}
        self._estimated = set()

    def _exact_recipes(self, catalog, data_patch, static_patch):
        """Check quantities against the active graph, including refreshed data."""
        table = _item_recipes()
        pinned = table["recipes"] if data_patch == table["patch"] else {}
        same_static = data_patch == _patch(static_patch)
        recipes = {}
        for target, edges in self.ingredients.items():
            parent = self.meta.get(target)
            if not parent or not parent.get("total"):
                continue
            recipe = pinned.get(target)
            parts = recipe["from"] if recipe else parent.get("from")
            if not parts and same_static:
                static = catalog.static_item(target)
                if static.get("price", parent["total"]) == parent["total"]:
                    parts = static.get("from")
            if not parts or set(parts) != set(edges):
                continue
            base = parent["total"] - sum(self.meta[c].get("total") or 0 for c in parts)
            if base >= 0 and (not recipe or base == recipe["base"]):
                recipes[target] = parts
        return recipes

    def quote(self, target):
        """Consume each real slot once per alternative, before expanding its parts."""
        if target in self._quotes:
            return self._quotes[target]
        remaining = self.owned_counts.copy()
        options = []

        def walk(iid, path):
            total = self.meta.get(iid, {}).get("total") or 0
            if not total or iid in path:
                return 0
            if remaining[iid]:
                remaining[iid] -= 1
                return total
            parts = self.recipes.get(iid)
            if not parts:
                parts = self.ingredients.get(iid, [])
                if parts:
                    self._estimated.add(target)
            credit = sum(walk(child, path | {iid}) for child in parts)
            if credit > total or (credit == total and iid not in self.recipes):
                return 0  # incomplete or incompatible metadata
            if iid != target and credit < total and self.meta[iid].get("name"):
                options.append((total - credit, iid, credit))
            return credit

        credit = walk(target, set())
        self._quotes[target] = (credit, options)
        return credit, options

    def annotate(self, row):
        price, gold = row.get("price"), self.gold
        row.update(remaining_price=None, gold_gap=None, cost_text="", component_hint="",
                   wait_seconds=None, wait_text="")
        if not price:
            return
        credit, options = self.quote(row["id"])
        remaining = price - credit
        row["remaining_price"] = remaining
        estimated = row["id"] in self._estimated
        label = "合成约" if estimated else "合成"
        cost = f"{label} {remaining:g} 金" if credit else f"整件 {price:g} 金"
        if gold is not None:
            shortfall = max(0, remaining - gold)
            gap = math.ceil(shortfall)
            row["can_buy_at_full_price"] = gold >= price
            row["gold_gap"] = gap
            cost += f" · 差 {gap} 金" if gap else " · 金币够"
            if self.mayhem:
                seconds = passive_wait_seconds(shortfall, self.game_time)
                row["wait_seconds"] = seconds
                if seconds:
                    row["wait_text"] = f"静等约 {seconds} 秒"
            if not credit:
                row["reasons"].append("未计算已有组件抵扣")
        if credit:
            if estimated:
                row["reasons"].append(f"配方数量缺失时每种材料按一件估算，约抵扣 {credit:g} 金，以商店为准")
            else:
                row["reasons"].append(f"按配方所需件数抵扣已有组件 {credit:g} 金，以商店为准")
        row["cost_text"] = cost
        if not options or (gold is not None and gold >= remaining):
            return
        # Pick just one achievable intermediate purchase. Prefer finishing
        # a part already started to help release an inventory slot.
        possible = [o for o in options if (gold is None or o[0] <= gold) and (not self.no_free_slot or o[2])]
        if possible:
            amount, iid, part_credit = max(possible, key=lambda o: (bool(o[2]), o[0]))
            action = "散件" if gold is None else "可合" if part_credit else "可买"
            if self.opening and gold is not None:
                action = "开局可买"
            row["component_hint"] = f"{action} {self.meta[iid]['name']} · {amount:g} 金"


def _choose_route(builds, shop, attributes):
    """Keep the published order on ties, adapt to actual purchases first."""
    viable = [r for r in builds if r.get("items") and not any(
        str(i) in shop.excluded and str(i) not in shop.ids for i in r["items"])]
    if not viable:
        return None
    def score(route):
        items = [str(i) for i in route["items"]]
        owned = sum(i in shop.ids for i in items)
        material = max((shop.quote(i)[0] for i in items if i not in shop.ids), default=0)
        fit = sum(bool(attributes.keys() & set(shop.meta.get(i, {}).get("types", []))) for i in items)
        # The data publisher ranks the three routes. Do not replace that
        # order with the highest raw win rate in the absence of local signals.
        reliable = not route.get("low_sample") and (route.get("games") or 0) >= 1000
        return (reliable, owned, material, fit)
    return max(viable, key=score)


def _equipment_summary(row):
    """One actionable line for the table. Preserve all evidence in reason."""
    if row["reason_summary"]:
        return row["reason_summary"]
    if row["component_hint"]:
        return row["component_hint"]
    if row["route"]:
        others = [name for name in row["route"] if name != row["name"]]
        return "搭配" + "、".join(others)
    return row["short_reason"]


def _enemy_item_reason(iid, tags, traits):
    if iid in {"3036", "3033", "3135", "3137"}:
        if "heavy_resist" in traits:
            return "针对敌方多人出抗性装，补百分比穿透"
        if "multi_tank" in traits:
            return "针对敌方多前排，补百分比穿透"
    if iid in {"6653", "3153"} and "heavy_health" in traits:
        return "针对敌方多前排堆血" if "multi_tank" in traits else "针对敌方多人堆血"
    if "heavy_ap" in traits and (iid == "3111" or "SpellBlock" in tags):
        return "针对敌方多 AP 阵容"
    if "heavy_ad" in traits and (iid == "3047" or "Armor" in tags):
        return "针对敌方多 AD 阵容"
    return ""


def recommend_items(catalog, context, *, profile=_AUTO_PROFILE):
    """At most six alternatives, with core-route, single-item and rule evidence.

    Generic item win rates never become augment/item combination rates.  Only
    3081's published conditional table receives a conditional population label.
    """
    hero_id = str(context.get("champion_id") or "")
    if not hero_id:
        return []
    with getattr(catalog, "lock", nullcontext()):
        catalog.store.set_band(None if context.get("band", "all") == "all" else context["band"])
        equipment = catalog.equipment(hero_id)
        by_id = {str(r["id"]): r for r in equipment}
        selected = {str(a) for a in context.get("confirmed_augments", [])}
        enabled = _rules_enabled(catalog, context)
        shop = _Shop(catalog, context, selected, enabled)
        if shop.full:
            return []
        if profile is _AUTO_PROFILE:
            profile = enemy_profile(catalog, context)
        traits = set(profile["traits"]) if enabled and profile else set()
        owned_ids, owned_names = shop.ids, shop.names
        attributes = {}
        if enabled:
            for aid, name, tag, reason in _rules()["attribute_rules"]:
                if aid in selected and _matches_augment(catalog, aid, name):
                    attributes[tag] = (name, reason)
        route = _choose_route(catalog.builds(hero_id), shop, attributes)
        route_ids = [str(i) for i in route["items"]] if route else []
        ordered = bool(route and route.get("ordering_semantics") == "record_order")
        route_names = [catalog.item_name(i) for i in route_ids]
        route_tags = {t for i in route_ids for t in shop.meta.get(i, {}).get("types", [])}
        destiny_scope_note = _destiny_scope_note(catalog, context) if "3081" in selected else ""
        candidates = {}

        def add(item_id, priority, reason, source, short_reason, conditional=None, *, summary=None):
            item_id = str(item_id)
            static = catalog.static_item(item_id)
            if (not static.get("name") or item_id in shop.excluded
                    or _is_owned(catalog, item_id, owned_ids, owned_names)):
                return
            stats = by_id.get(item_id, {})
            row = candidates.setdefault(item_id, {
                "id": item_id, "name": catalog.item_name(item_id),
                "win_rate": _rate(stats), "games": stats.get("games"),
                "stat_scope": "本英雄持有装备的对局，非海克斯组合胜率",
                "price": stats.get("price") or static.get("price") or static.get("total"),
                "reasons": [], "sources": [], "priority": priority,
                "short_reason": short_reason, "reason_summary": summary, "low_sample": bool(stats.get("low_sample")),
                "route": route_names if item_id in route_ids else [],
                "route_ordered": ordered and item_id in route_ids,
            })
            if priority > row["priority"]:
                row.update(priority=priority, short_reason=short_reason, reason_summary=summary)
                row["reasons"].insert(0, reason)
            if reason not in row["reasons"]:
                row["reasons"].append(reason)
            if source not in row["sources"]:
                row["sources"].append(source)
            if conditional is not None:
                row["win_rate"] = _rate(conditional)
                row["games"] = conditional.get("games")
                row["stat_scope"] = "本英雄 + 命运之武器的首件装备记录代理，非真实绑定状态"
                row["conditional_augment_id"] = "3081"
                row["low_sample"] = conditional.get("low_sample", False)
            return row

        complete = [r for r in equipment if "Boots" not in r.get("tags", [])]
        sample_floor = max(1000, max((r.get("games") or 0 for r in complete), default=0) * 0.1)
        affinities = {}
        for row in complete:
            iid = str(row["id"])
            games = row.get("games") or 0
            if games < 1000 or row.get("low_sample"):
                continue  # still eligible below for an explicit upgrade or route
            common = games >= sample_floor
            tags = set(row.get("tags", []))
            fit = tags & route_tags & {"Damage", "SpellDamage", "Health", "AttackSpeed", "Armor", "ManaRegen"}
            priority = (12 if common else 0) + (2 if fit else 0) + 8 * _wilson(row)
            add(iid, priority, "本英雄单件持有统计，不能视为购买带来的收益",
                "单件装备统计（全体分段）", "常见备选" if common else "其他备选")
            # Match a selected mechanic only to items that fit the hero's route
            # or have broad support. Do not turn this signal into a win rate.
            if fit or common:
                for tag, (name, why) in attributes.items():
                    if tag in tags:
                        affinities.setdefault(tag, []).append((iid, name, why))
        if route:
            route_text = (" → " if ordered else " + ").join(route_names)
            description = "常见三件套记录顺序" if ordered else "三件套展示组合（不代表购买顺序）"
            for index, item_id in enumerate(route_ids):
                priority = 34 - index * 2 if ordered else 32
                short = ("沿用当前路线" if shop.complete.intersection(route_ids) else "核心路线") if ordered else "常见组合"
                add(item_id, priority, f"{description}：{route_text}，组合胜率不当作单件胜率", "三件套统计", short)

        # Highlight one representative item per selected mechanic, not six
        # copies of the same stat. Retain the other route and boot choices.
        for choices in affinities.values():
            available = [entry for entry in choices if entry[0] in candidates]
            if available:
                iid, name, why = max(available, key=lambda entry: (
                    candidates[entry[0]]["priority"], by_id[entry[0]]["games"]))
                fit = f"{name} · {why}"
                add(iid, 36, f"{fit}（{RULE_NOTE}）", "机制规则 · 装备属性", fit, summary=fit)

        # Prefer finishing a plausible item already started. Avoid promoting
        # rare purchases just because the player owns a generic cheap shard.
        for row in candidates.values():
            credit = shop.quote(row["id"])[0]
            if credit and row["priority"] >= 12 and row.get("price"):
                row["priority"] += min(20, 40 * credit / row["price"])
                if shop.gold is not None and shop.gold >= row["price"] - credit:
                    row["priority"] += 4
                if "机制规则 · 装备属性" not in row["sources"]:
                    row["short_reason"] = "已有合成散件"

        if not shop.has_boots and (len(shop.complete) < 5 or shop.boots_only):
            # A defensive pair can be below this hero's 5% popularity floor.
            # Still require the usual absolute sample floor and a real record.
            target_boot = "3111" if "heavy_ap" in traits else "3047" if "heavy_ad" in traits else None
            options = [r for r in equipment if r.get("common_boots") or (
                r["id"] == target_boot and (r.get("games") or 0) >= 1000 and not r.get("low_sample"))]
            # A common attack-speed boot can fit a marksman's attack-speed
            # route better than their most popular spell-casting alternative.
            boots = max(options, key=lambda r: (r["id"] == target_boot,
                                                "AttackSpeed" in route_tags and "AttackSpeed" in r["tags"],
                                                r["games"]), default=None)
            if boots:
                has_base = "1001" in shop.ids
                targeted = boots["id"] == target_boot
                boot = add(boots["id"], 33 if has_base else 31,
                           "根据敌方伤害倾向选择防御鞋" if targeted else "根据本英雄鞋类持有次数选择一双，视对手控制和伤害类型调整",
                           "鞋类持有统计（全体分段）", "升级鞋子" if has_base else "常用鞋子",
                           summary="根据敌方控制与伤害调整鞋类")
                if boot:
                    boot["stat_scope"] = "本英雄全部鞋类持有记录，含装备干扰海克斯"

        # Apply at most one nudge before upgrades, quests and Destiny set their
        # own priorities. Never adjust statistics or resurrect excluded items.
        if traits:
            for iid, row in candidates.items():
                tags = by_id.get(iid, {}).get("tags") or shop.meta.get(iid, {}).get("types", [])
                if reason := _enemy_item_reason(iid, tags, traits):
                    row["priority"] += 2.0
                    row["reasons"].append(reason)
                    row["sources"].append("敌方阵容参考")
                    if "机制规则 · 装备属性" not in row["sources"]:
                        row.update(short_reason=reason, reason_summary=reason)

        # A completed item already present means the first-item proxy cannot
        # identify what was bound, so never suggest replacing that binding.
        if "3081" in selected and not shop.complete and not destiny_scope_note:
            hint = catalog.store.augment_items(hero_id, "3081") or {}
            source = hint.get("source")
            if source in ("stats", "community", "manual"):
                for index, row in enumerate(hint.get("items") or []):
                    empirical = source == "stats"
                    label = "命运之武器条件统计（首件记录代理）" if empirical else "命运之武器资料建议（非统计）"
                    label += f" · {hint.get('band_label') or '全体分段'}"
                    add(row["item"], 100 - index,
                        "已确认命运之武器：参考公开资料的装备顺序；首件记录不能证明实际绑定的装备",
                        label, "命运之武器 · 首件", conditional=row if empirical else None,
                        summary="参考首件记录，实际绑定未知" if empirical else "参考公开资料的首件建议")

        if enabled:
            for rule in _rules()["rules"] + _rules()["objectives"]:
                if rule["augment_id"] not in selected or not _rule_allowed(catalog, context, rule):
                    continue
                items = rule["item_ids"]
                if rule.get("exclusive_group"):
                    if any(_is_owned(catalog, i, owned_ids, owned_names) for i in items):
                        continue
                    # These are alternatives sharing the same effect, not a
                    # suggestion to purchase both items for one upgrade.
                    items = sorted(items, key=lambda i: (i in route_ids, shop.quote(i)[0],
                                                         by_id.get(i, {}).get("games") or 0), reverse=True)[:1]
                summary = rule["reason"].split("；")[0]
                if rule.get("reward_name"):
                    summary = f"完成「{rule['reward_name']}」任务所需"
                elif rule["kind"] == "upgrade":
                    summary = f"触发「{rule['augment_name']}」"
                elif rule["kind"] == "scaling":
                    summary = summary.split("，")[0]
                for item_id in items:
                    priority = {"upgrade": 80, "quest": 75, "scaling": 60}[rule["kind"]]
                    add(item_id, priority, f"{rule['reason']}（{RULE_NOTE}）",
                        "机制规则 · 已选海克斯", rule["augment_name"], summary=summary)

        results, seen_names = [], set()
        recommended = set()
        for row in sorted(candidates.values(), key=lambda r: (-r["priority"], -(r.get("games") or 0), r["id"])):
            if shop.boots_only and row["id"] not in shop.boots:
                continue
            if shop.no_free_slot and not shop.quote(row["id"])[0]:
                continue
            if row["name"] in seen_names or any(row["id"] in family and recommended & family for family in shop.families):
                continue
            seen_names.add(row["name"])
            recommended.add(row["id"])
            if row.get("low_sample") or (row.get("games") and row["games"] < 1000):
                row["reasons"].append("样本偏少，仅供参考")
                row["low_sample"] = True
            if row.get("win_rate") is None:
                row["reasons"].append("没有可展示的对应胜率")
            if destiny_scope_note:
                row["reasons"].append(destiny_scope_note)
            shop.annotate(row)
            row["reason_summary"] = _equipment_summary(row)
            if row["component_hint"]:
                row["reasons"].insert(0, row["component_hint"])
            row["reason"] = "；".join(row["reasons"])
            row["source"] = " + ".join(row["sources"])
            results.append(row)
            if len(results) == 6:
                break
        return results
