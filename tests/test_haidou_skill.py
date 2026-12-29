import json
from concurrent.futures import ThreadPoolExecutor
import pytest
from haidou.skill import SkillError, SkillStore, normalize_score


def score(**extra):
    return {"player_id": "p1", "name": "玩家", "region": "CN", "source": "个人导出样例",
            "as_of": "2026-12-01", "score": 1500, **extra}


@pytest.mark.parametrize("field", ["player_id", "region", "source", "as_of"])
def test_requires_identity_source_region_and_date(field):
    s = score()
    del s[field]
    with pytest.raises(SkillError):
        normalize_score(s)


@pytest.mark.parametrize("value", [True, "1500", None, float("nan"), float("inf")])
def test_rejects_non_numeric_and_nonfinite_score(value):
    with pytest.raises(SkillError):
        normalize_score(score(score=value))


def test_estimate_is_explicitly_labeled():
    s = normalize_score(score())
    assert s["kind"] == "imported_estimate"
    assert "非官方 MMR" in s["note"]
    assert s["as_of"] == "2026-12-01T00:00:00+00:00"


def test_merge_distinguishes_region_source_and_date(tmp_path):
    store = SkillStore(tmp_path / "scores.json")
    file = tmp_path / "import.json"
    entries = [score(), score(), score(region="EUW"), score(source="其他来源"), score(as_of="2026-12-02")]
    file.write_text(json.dumps({"scores": entries}), encoding="utf-8")
    assert store.import_file(file) == 4
    assert store.import_file(file) == 0
    assert len(store.list_scores()) == 4
    assert len(SkillStore(store.path).list_scores("玩家")) == 4
    assert len(store.list_scores("EUW")) == 1
    assert len(store.list_scores("其他来源")) == 1
    copy = store.list_scores()
    copy[0]["score"] = -100
    assert store.list_scores()[0]["score"] == 1500


def test_invalid_batch_never_changes_existing_file(tmp_path):
    store = SkillStore(tmp_path / "scores.json")
    file = tmp_path / "import.json"
    file.write_text(json.dumps([score()]), encoding="utf-8")
    store.import_file(file)
    before = store.path.read_bytes()
    file.write_text(json.dumps([score(player_id="p2"), {"name": "missing"}]), encoding="utf-8")
    with pytest.raises(SkillError):
        store.import_file(file)
    assert store.path.read_bytes() == before
    assert len(store.list_scores()) == 1


def test_background_import_works(tmp_path):
    store = SkillStore(tmp_path / "scores.json")
    file = tmp_path / "import.json"
    file.write_text(json.dumps(score()), encoding="utf-8")
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(store.import_file, file)
        store.list_scores()
        assert future.result() == 1
    assert store.list_scores("p1")[0]["score"] == 1500
