"""Independent pick grades and in-round ordering for the personal assistant."""
from functools import lru_cache
import json
from pathlib import Path

# Local priority units. Upper boundaries calibrated against public 16.24 examples.
GRADES = (
    (4.8, "夯", "#ff6c77"),
    (1.6, "顶级", "#ffb052"),
    (-0.4, "人上人", "#c398ff"),
    (-2.4, "NPC", "#6db6ff"),
    (float("-inf"), "拉完了", "#b3bfd0"),
)


@lru_cache(maxsize=1)
def synergy_index():
    data = json.loads(Path(__file__).with_name("synergies.json").read_text(encoding="utf-8"))
    index = {}
    for rule in data["links"]:
        for a in rule["a"]:
            for b in rule["b"]:
                if a == b:
                    continue
                index[a, b] = rule
                if not rule.get("directed"):
                    index[b, a] = rule
    return data, index


@lru_cache(maxsize=1)
def synergy_counts():
    index = synergy_index()[1]
    pairs = {frozenset(key): rule["weight"] for key, rule in index.items()}
    return len(pairs), sum(weight < 0 for weight in pairs.values()), len(index)


def synergy_adjustments(catalog, selected, candidate):
    data, index = synergy_index()
    names = data["names"]
    hits = []
    for aid in sorted(selected):
        link = index.get((aid, candidate))
        if not link or selected.intersection(link.get("blocked_by", ())):
            continue
        if any(catalog.static_augment(i).get("name") != names[i] for i in (aid, candidate)):
            continue
        weight = link["weight"]
        kind = "联动" if weight > 0 else "冲突"
        hit = (weight, f"{names[aid]}{kind} · {link['why']}")
        # Sealing R disables a later R-only card. The reverse order still
        # gives the player the non-ultimate benefits of Back to Basics.
        if link.get("disables_b") and candidate in link["b"]:
            return [hit], True
        hits.append(hit)
    return sorted(hits, key=lambda hit: (hit[0] >= 0, -abs(hit[0]))), False


def combined_bonus(adjustments):
    """Dampen related benefits and costs independently."""
    positive = sorted((v for v, _ in adjustments if v > 0), reverse=True)
    negative = sorted(v for v, _ in adjustments if v < 0)

    def damped(values):
        return sum(weight / 2 ** i for i, weight in enumerate(values))

    return round(min(2.5, damped(positive)) + max(-3.5, damped(negative)), 3)


def rate(row, adjustments, uncertainty, *, disabled=False):
    """Score one card without inspecting the other candidates in the offer."""
    bonus = combined_bonus(adjustments)
    label = [message for _, message in adjustments]
    row.update(grade=None, grade_color=None, rule_reasons=label, rule_priority=bonus,
               context_hint=label[0] if label else "", confidence_penalty=uncertainty,
               priority=None, priority_basis="本地排序分，含样本修正与机制调整",
               refresh_recommended=False, disabled_by_selection=disabled)
    if row["already_confirmed"]:
        row["verdict"] = "unknown"
        return
    if disabled:
        _, grade, color = GRADES[-1]
        row.update(grade=grade, grade_color=color, refresh_recommended=True, verdict="reroll")
        row["reasons"].extend(label)
        row["reasons"].append("当前已选强化使这张牌无法生效，排除首选")
        return
    # "rare" is a placeholder (-3), not evidence of a poor match.
    if row.get("score") is None or row.get("basis") == "rare":
        if row.get("id"):
            row["verdict"] = "nodata"
        return
    priority = round(row["score"] - uncertainty + bonus, 4)
    row["priority"] = priority
    games = row.get("games_all") or row.get("games") or 0
    if row.get("basis") == "hero_win" and games < 1000:
        row["sample_warning"] = True
    if row.get("basis") == "hero_win" and games >= 250:
        _, grade, color = next(g for g in GRADES if priority >= g[0])
        row.update(grade=grade, grade_color=color,
                   refresh_recommended=grade in ("NPC", "拉完了") and games >= 1000)
    row["verdict"] = "reroll" if row["refresh_recommended"] else "ok"
    if uncertainty:
        row["reasons"].append(f"样本不确定性扣减 {uncertainty:.2f} 排序分")
    if label:
        row["reasons"].extend(label)
        row["reasons"].append(f"本局机制综合调整 {bonus:+.2f} 排序分，原始胜率不变")


def rank_offer(result):
    """A relative recommendation can be weak, or multiple cards can be excellent."""
    rows = result["slots"]
    candidates = [r for r in rows if r["priority"] is not None]
    observed = [r for r in candidates if r["basis"] in ("hero_win", "global_win")]
    reliable = [r for r in observed if not r.get("sample_warning") and not r.get("thin")]
    pool = reliable or [r for r in observed if r["grade"]] or observed or candidates
    best = max(pool, key=lambda r: (r["priority"], r.get("pick") or 0,
                                    r.get("games_all") or r.get("games") or 0), default=None)
    result["best_index"] = best["index"] if best else None
    if not best:
        if any(r.get("disabled_by_selection") for r in rows):
            result["advice"] = "存在无法生效的强化，暂无合适的首选，可考虑刷新。"
        else:
            result["advice"] = "暂无可靠数据，请检查候选和已选记录。" if rows else "等待本轮候选。"
        return
    best["verdict"] = "best"
    name = best["name"]
    if best["refresh_recommended"]:
        advice = f"可考虑刷新，保留时优先「{name}」"
    elif not result.get("hero_id") and best["basis"] == "global_win":
        advice = f"尚未识别英雄，按全英雄统计暂选「{name}」"
    elif not reliable:
        advice = f"可靠样本不足，暂选「{name}」仅供参考"
    else:
        advice = f"本轮首选「{name}」"
    if best["context_hint"]:
        advice += "  ·  " + best["context_hint"]
    if any(r["rule_reasons"] for r in candidates):
        advice += "  ·  机制调整不代表组合胜率"
    result["advice"] = advice
