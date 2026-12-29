"""Regression checks for statistics cache lifetime, isolation and validation."""
import hashlib
import json
from unittest.mock import patch

import pytest

from haidou.catalog import Catalog
from lolhex.data import public


def _snapshot(path, *, tag, wins):
    """A minimal valid snapshot with identical high/top tables and distinct names."""
    path.mkdir()
    manifest = {"schema_version": 1, "bands": True, "files": {}, "patch": "16.24"}
    def put(name, obj):
        file = path / name
        file.parent.mkdir(exist_ok=True, parents=True)
        content = json.dumps(obj).encode()
        file.write_bytes(content)
        manifest["files"][name] = {"sha256": hashlib.sha256(content).hexdigest()}
    put("meta.json", {})
    put("augments.json", {"1030": {"name": tag + "A", "rarity": "gold"}})
    for band, bonus in (("", 0), ("bands/casual/", 1), ("bands/mid/", 2),
                        ("bands/high/", 3), ("bands/top/", 3)):
        stats = {"games": 20, "wins": wins + bonus, "win_rate": (wins + bonus) / 20}
        put(band + "heroes.json", {"1": {**stats, "name": tag + "H"}})
        put(band + "hero_augments.json", {"1": {"1030": stats}})
    (path / "latest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return public.Dataset(path, "downloaded")


def test_same_band_no_reaggregation_and_refresh_invalidates_all_views(tmp_path, monkeypatch):
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path / "recognition"))
    c = Catalog(tmp_path / "home")
    store = c.store
    bundled = store.dataset
    original = c.heroes()
    assert c.augments() and c.augment_choices()
    a = _snapshot(tmp_path / "a", tag="before", wins=8)
    b = _snapshot(tmp_path / "b", tag="after", wins=10)
    with store._lock:
        store._use_dataset(a, False)
    assert set(bundled._tables) == {"meta.json"}
    assert c.heroes()[0]["name"] == "beforeH"
    assert c.heroes(query="beforeH") and not c.heroes(query="afterH")
    assert c.augments()[0]["wins"] == 8
    assert next(x for x in c.augment_choices() if x["id"] == "1030")["name"] == "beforeA"
    with patch.object(store, "_apply_ranks", wraps=store._apply_ranks) as apply:
        store.set_band(None)
        store.set_band("all")
        assert apply.call_count == 0
        store.set_band("high")
        store.set_band("top")
        store.set_band("high")
        assert apply.call_count == 1
        assert store.ranks["augments"]["1030"]["win"] == 11 / 20
        with store._lock:
            store._use_dataset(b, False)
        store.set_band("high")
        assert apply.call_count == 2
        assert store.ranks["augments"]["1030"]["win"] == 13 / 20
    assert c.heroes("high")[0]["name"] == "afterH"
    assert c.heroes()[0]["wins"] == 10
    assert c.augments(None, "high")[0]["wins"] == 13
    assert c.augments(None, "mid")[0]["wins"] == 12
    assert c.augments(None, "no-such-band")[0]["wins"] == 10
    assert next(x for x in c.augment_choices() if x["id"] == "1030")["name"] == "afterA"
    with store._lock:
        store._use_dataset(bundled, False)
    assert c.heroes() == original and store.ranks["band"] == "high"


def test_table_and_optional_paths_share_objects_without_losing_band_semantics(tmp_path):
    ds = _snapshot(tmp_path / "snapshot", tag="X", wins=10)
    with patch.object(public, "_read", wraps=public._read) as read:
        heroes, augs = ds.table(None)
        assert heroes is ds.optional_table("heroes.json")
        assert augs is ds.optional_table("hero_augments.json")
        assert read.call_count == 0
        assert ds.band_table("hero_augments.json", "mid") is ds.table("mid")[1]
        assert ds.table("mid")[0] is ds.optional_table("heroes.json", "mid")
        assert read.call_count == 2
        assert ds.band_table("hero_augments.json", "missing") is None
        assert ds.table("missing") == ({}, {})
        assert ds.optional_table("hero_augments.json", "missing") is augs
        assert ds.aggregate_augments("mid") is ds.aggregate_augments("mid")
        assert read.call_count == 2


def test_lists_are_independent_and_static_replacement_refreshes_search_and_choices(tmp_path, monkeypatch):
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path / "recognition"))
    c = Catalog(tmp_path)
    for query in (c.heroes, c.augment_choices, c.augments):
        first = query()
        first[0]["name"] = "edited"
        first.pop()
        again = query()
        assert again[0]["name"] != "edited"
        assert len(first) + 1 == len(again)
    assert not c.heroes(query="_new_alias_")
    with c.store._lock:
        old = c.store.static
        c.store._personal_static = {
            **old, "heroes": {**old["heroes"], "1": {"alias": "_new_alias_"}},
            "augments": {**old["augments"], "900000": {"name": "_new_aug_", "modes": ["KIWI"]}},
        }
    assert [hero["id"] for hero in c.heroes(query="_NEW_ALIAS_")] == ["1"]
    assert any(a["name"] == "_new_aug_" for a in c.augment_choices())


@pytest.mark.parametrize("change", [
    {"games": True}, {"games": 1.0}, {"games": 10**400}, {"games": 0},
    {"wins": False}, {"wins": -1}, {"wins": 21}, {"win_rate": float("nan")},
    {"win_rate": float("inf")}, {"win_rate": False}, {"win_rate": "0.5"}, {"win_rate": -0.1},
])
def test_stats_validation_still_rejects_bad_inputs(change):
    with pytest.raises(public.DatasetError):
        public._validate_table_shape("heroes.json", {"1": {"games": 20, "wins": 10, "win_rate": .5, **change}})


def test_top_band_digest_still_checked_on_duplicate_contents(tmp_path):
    ds = _snapshot(tmp_path / "source", tag="X", wins=10)
    (ds.folder / "bands/top/hero_augments.json").write_text("{}", encoding="utf-8")
    with pytest.raises(public.DatasetError, match="校验"):
        public.Dataset(ds.folder, "downloaded")
