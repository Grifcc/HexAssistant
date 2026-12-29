"""Offline regressions for the static catalog and verified public snapshots."""
import hashlib
import json

import pytest

from haidou.catalog import PersonalStore
from lolhex.data import public
from lolhex.data.store import DataStore


def _static(patch):
    return {"patch": patch, "heroes": {"1": {}}, "items": {"1001": {}}, "augments": {"1030": {}}}


@pytest.mark.parametrize("patch, accepted", [("16.9", False), ("16.24", True), ("17.1", True), (None, False)])
def test_personal_static_floor(tmp_path, patch, accepted):
    path = tmp_path / "personal-static.json"
    value = _static(patch)
    path.write_text(json.dumps(value), encoding="utf-8")
    store = PersonalStore(tmp_path)
    assert (store.static == value) is accepted
    assert store.static["patch"] == (patch if accepted else "16.24")
    assert json.loads(path.read_text(encoding="utf-8")) == value


def test_refresh_keeps_matching_static_and_cleans_staging(tmp_path, monkeypatch):
    store = PersonalStore(tmp_path)
    path = tmp_path / "personal-static.json"
    staging = tmp_path / "static-staging"
    patches = iter(["16.24", "17.1", "16.9", "", "16.24"])

    def refresh(scratch):
        scratch.root.mkdir()
        patch = next(patches)
        if not patch:
            raise OSError("interrupted")
        scratch.static = _static(patch)

    monkeypatch.setattr(DataStore, "_refresh_static", refresh)
    assert "已更新" in store.refresh_static()
    assert not staging.exists()
    kept = store.static
    for patch in ("17.1", "16.9"):
        status = store.refresh_static()
        assert patch in status and "16.24" in status and "保留" in status
        assert store.static is kept and not staging.exists()
        assert json.loads(path.read_text(encoding="utf-8")) == kept
    with pytest.raises(OSError, match="interrupted"):
        store.refresh_static()
    assert store.static is kept and not staging.exists()
    # A game can start between the network request and the activation lock.
    store.hold = iter([False, True]).__next__
    assert "暂不切换" in store.refresh_static()
    assert store.static is kept and not staging.exists()


def _snapshot(folder, patch="16.24", stamp="2026-12-23T11:00:00+08:00"):
    folder.mkdir()
    row = {"games": 10, "wins": 5, "win_rate": 0.5}
    manifest = {"schema_version": 1, "patch": patch, "snapshot_at": stamp, "seq": 29,
                "path": "patches/normal", "files": {}}
    for name, data in (("meta.json", {}), ("heroes.json", {"1": row}), ("hero_augments.json", {"1": {"2": row}})):
        body = json.dumps(data).encode()
        (folder / name).write_bytes(body)
        manifest["files"][name] = {"sha256": hashlib.sha256(body).hexdigest(), "size": len(body)}
    (folder / "latest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return public.Dataset(folder, "downloaded")


def test_snapshot_orders_instants_then_numeric_patches_and_sequence(tmp_path):
    old_patch = _snapshot(tmp_path / "a", patch="16.9")
    current = _snapshot(tmp_path / "b")
    later = _snapshot(tmp_path / "c", stamp="2026-12-23T03:05:00Z")
    assert public.load_best([old_patch, current]) is current
    assert public.load_best([later, current]) is later
    assert public.newer_manifest(current.manifest, old_patch)
    assert public.newer_manifest(later.manifest, current)
    assert not public.newer_manifest(current.manifest, later)
    equivalent = dict(current.manifest, snapshot_at="2026-12-23T03:00:00Z")
    assert not public.newer_manifest(equivalent, current)
    assert public.newer_manifest(dict(equivalent, seq=30), current)
    changed = {**equivalent["files"], "meta.json": {"sha256": "0" * 64}}
    assert public.newer_manifest(dict(equivalent, files=changed), current)
    current.manifest["files"]["bands/high/heroes.json"] = {"sha256": "0" * 64}
    assert not public.newer_manifest(later.manifest, current)


def test_raw_download_skips_pack_and_reuses_session(tmp_path, monkeypatch):
    source = _snapshot(tmp_path / "src")
    sessions = []
    urls = []

    def fetch(url, *, request, on_bytes, **kwargs):
        urls.append(url)
        sessions.append(request.__self__)
        body = (source.folder / url.rsplit("/", 1)[1]).read_bytes()
        on_bytes(len(body))
        return body

    monkeypatch.setattr(public.http, "fetch", fetch)
    dest = tmp_path / "dest"
    public.download(public.RAW_BASE, source.manifest, dest)
    assert urls == [f"{public.RAW_BASE}/patches/normal/{name}" for name in source.manifest["files"]]
    assert len(set(sessions)) == 1
    assert public.Dataset(dest, "downloaded").revision == source.revision
    (source.folder / "heroes.json").write_bytes(b"corrupted")
    with pytest.raises(public.DatasetError, match="校验"):
        public.download(public.RAW_BASE, source.manifest, dest)
    assert public.Dataset(dest, "downloaded").revision == source.revision
