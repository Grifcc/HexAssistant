"""The link catalog is a versioned set of mechanics, not measured joint win rates."""
from itertools import product
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "app"
CATALOG = json.loads((ROOT / "haidou/synergies.json").read_text(encoding="utf-8"))
STATIC = json.loads((ROOT / "lolhex/data/static_bundled.json").read_text(encoding="utf-8"))
ACTIVE = json.loads((ROOT / "lolhex/data/bundled/augments.json").read_text(encoding="utf-8"))


def _pairs():
    pairs = {}
    for link in CATALOG["links"]:
        for a, b in product(link["a"], link["b"]):
            edges = [(a, b)] if link.get("directed") else [(a, b), (b, a)]
            for edge in edges:
                assert edge not in pairs, f"Double-counted link {edge}"
                pairs[edge] = link
    return pairs


def test_synergy_ids_and_patch_match_bundled_kiwi():
    assert STATIC["patch"] in CATALOG["patches"]
    used = set()
    for rule in CATALOG["links"]:
        used.update(rule["a"], rule["b"], rule.get("blocked_by", []))
    assert set(CATALOG["names"]) == used
    for aid, name in CATALOG["names"].items():
        row = STATIC["augments"][aid]
        assert row["name"] == name == ACTIVE[aid]["name"]
        assert row["desc"].strip(), name
        assert "KIWI" in row["modes"]


def test_synergy_groups_are_explainable_and_unambiguous():
    for rule in CATALOG["links"]:
        assert rule["a"] and rule["b"]
        assert set(rule).issubset({"a", "b", "why", "weight", "blocked_by", "directed", "disables_b"})
        if rule.get("disables_b"):
            assert rule["weight"] < 0
        assert not set(rule["a"]).intersection(rule["b"])
        assert not set(rule.get("blocked_by", [])).intersection(rule["a"] + rule["b"])
        assert 1 <= len(rule["why"].strip()) <= 16
        assert type(rule["weight"]) in (int, float)
        assert -3 <= rule["weight"] <= -1 or 0.5 <= rule["weight"] <= 1.5
    pairs = _pairs()
    assert any(link["weight"] < 0 for link in pairs.values())
    assert any(link["weight"] > 0 for link in pairs.values())


def test_old_links_work_in_both_directions_and_preserve_exclusions():
    pairs = _pairs()
    for left, right, blocked in [
        ("1030", "1097", ["1206"]), ("1129", "1097", ["1206"]),
        ("1048", "1047", []), ("3123", "1047", []),
    ]:
        assert pairs[left, right] is pairs[right, left]
        assert pairs[left, right]["weight"] == .75
        assert pairs[left, right].get("blocked_by", []) == blocked


def test_positive_mechanics_conflicts_and_conversions():
    pairs = _pairs()
    # Burn + Vulnerability, stacks + Heartsteel quest, healing inversion,
    # spell-empowered bouncing attacks, and two parts of the same item quest.
    for edge in [("1045", "1092"), ("1204", "1152"), ("1015", "1067"),
                 ("3048", "3078"), ("2140", "2141"), ("1361", "1319")]:
        assert pairs[edge]["weight"] > 0
    for edge in [("1004", "1088"), ("1206", "1030"), ("1325", "1181")]:
        assert pairs[edge]["weight"] < 0
    assert {"2018", "3018"} <= set(pairs["1022", "3016"]["blocked_by"])
    assert "1004" in pairs["1344", "1314"]["blocked_by"]
    assert "1206" in pairs["1030", "1098"]["blocked_by"]
    assert "3063" in pairs["1181", "1022"]["blocked_by"]
    assert ("1045", "1036") not in pairs  # Two burns alone do not prove a synergy.
