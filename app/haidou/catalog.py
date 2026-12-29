"""Adapt the pinned public statistics without conflating their populations."""
from __future__ import annotations

import copy
import json
import shutil
import threading
from pathlib import Path

from lolhex.data.public import PublicStore, _patch_tuple
from lolhex.data.store import DataStore
from lolhex.config import atomic_write_text

PUBLIC_DATA = "https://raw.githubusercontent.com/czgreat/aramhex-data/main"


class PersonalStore(PublicStore):
    def __init__(self, root: Path):
        self._personal_static = None
        super().__init__(root, check_updates=False, managed_official=True,
                         base_url=PUBLIC_DATA, tag_hosts=(), event_source=lambda: None)
        path = self.root / "personal-static.json"
        if path.exists():
            try:
                value = json.loads(path.read_text(encoding="utf-8"))
                if (isinstance(value, dict)
                        and all(isinstance(value.get(k), dict) and value[k] for k in ("heroes", "items", "augments"))
                        and _patch_tuple(value.get("patch")) >= _patch_tuple(DataStore.static.fget(self).get("patch"))):
                    self._personal_static = value
            except (OSError, ValueError):
                pass

    @property
    def static(self):
        return self._personal_static if self._personal_static is not None else DataStore.static.fget(self)

    @static.setter
    def static(self, value):
        self._static = value

    def sync_official(self, force=False):
        # Upstream private service is deliberately not part of this application.
        return False

    def refresh(self, force=False):
        if force:
            self.sync_data(force=True, manual=True)

    def core_builds(self, hero_id):
        rows = super().core_builds(str(hero_id))
        if rows:
            return rows
        raw = self.dataset.optional_table("core_builds.json").get(str(hero_id), []) if self.dataset else []
        result = []
        for row in raw:
            items = row.get("items", [])
            n, w = row.get("games", 0), row.get("wins", 0)
            if (len(items) != 3 or len(set(items)) != 3 or type(n) is not int or n <= 0
                    or type(w) is not int or not 0 <= w <= n):
                continue
            result.append({**row, "items": [str(i) for i in items], "win": w / n})
        return result[:3] or None

    def refresh_static(self):
        staging = self.root / "static-staging"
        try:
            if self.hold():
                return "对局中保持静态资料版本，请赛后更新"
            scratch = DataStore(staging, managed=False)
            scratch._refresh_static()
            value = copy.deepcopy(scratch.static)
            with self.activation_guard():
                if self.hold():
                    return "已获取资料；对局开始，暂不切换，请赛后重试"
                patch = _patch_tuple(value.get("patch"))
                if not patch:
                    return "无法识别静态资料版本，已保留当前静态资料"
                data_patch = _patch_tuple(self.dataset.patch) if self.dataset else None
                if data_patch is not None and patch != data_patch:
                    relation = "高于" if patch > data_patch else "低于"
                    return (f"静态资料版本 {value['patch']} {relation}统计版本 {self.dataset.patch}，"
                            f"已保留当前静态资料 {self.static.get('patch') or '未知'}")
                if patch < _patch_tuple(DataStore.static.fget(self).get("patch")):
                    return "静态资料版本低于内置版本，已保留当前静态资料"
                atomic_write_text(self.root / "personal-static.json", json.dumps(value, ensure_ascii=False))
                self._personal_static = value
                self._heroes.clear()
            return "静态名称、描述与装备资料已更新"
        finally:
            shutil.rmtree(staging, ignore_errors=True)


class Catalog:
    def __init__(self, root: Path):
        self.lock = threading.RLock()
        self.store = PersonalStore(Path(root))
        self._heroes_view = self._choices_view = None

    @property
    def metadata(self):
        ds = self.store.dataset
        if not ds:
            return {"patch": "未知", "seq": None, "date": "", "source": "无有效统计快照"}
        return {"patch": ds.patch, "seq": ds.seq, "date": ds.meta.get("snapshot_at", ""),
                "source": "AramHex · CC BY-NC 4.0", "mode": ds.mode,
                "static_patch": self.store.static.get("patch", ""),
                "matches": ds.meta.get("matches", {}).get("valid"),
                "note": "国服部分对局统计；不是全服实时数据"}

    def _table(self, name, band="all"):
        ds = self.store.dataset
        if not ds:
            return {}
        if band not in (None, "all"):
            table = ds.band_table(name, band)
            if table is not None:
                return table
        return ds.optional_table(name)

    def heroes(self, band="all", query=""):
        # Both source tables are replaced atomically at activation. Retain only
        # the current view and copy its flat rows before returning to callers.
        q = query.casefold().strip()
        with self.store._lock:
            rows, heroes = self._table("heroes.json", band), self.store.heroes
            cache = self._heroes_view
            if cache is None or cache[0] is not rows or cache[1] is not heroes:
                view = []
                for hid, row in rows.items():
                    static = heroes.get(str(hid), {})
                    terms = (hid, row.get("name"), row.get("title"), static.get("keywords"), static.get("alias"))
                    record = {**row, "id": str(hid), "name": row.get("name") or static.get("name") or hid}
                    view.append((" ".join(map(str, terms)).casefold(), record))
                view.sort(key=lambda x: (-x[1].get("win_rate", 0), x[1]["id"]))
                cache = self._heroes_view = rows, heroes, view
        return [row.copy() for terms, row in cache[2] if not q or q in terms]

    def augments(self, hero_id=None, band="all"):
        static = self._table("augments.json")
        if hero_id:
            rows = self._table("hero_augments.json", band).get(str(hero_id), {})
        else:
            ds = self.store.dataset
            rows = ds.aggregate_augments(None if band == "all" else band) if ds else {}
        out = []
        fallback = self.store.augments
        for aid, row in rows.items():
            if aid == "3176":
                continue
            entry = static.get(aid, {})
            info = fallback.get(aid, {})
            name = entry.get("name") or info.get("name") or str(aid)
            record = {**row, "id": aid, "name": name, "rarity": entry.get("rarity", info.get("rarity", ""))}
            if not hero_id:
                record["win_rate"] = row["wins"] / row["games"] if row["games"] else None
                record["low_sample"] = row["games"] < 3000
            out.append(record)
        return sorted(out, key=lambda r: (-(r.get("win_rate") or 0), -r["games"]))

    def augment_choices(self):
        with self.store._lock:
            stats, augments = self._table("augments.json"), self.store.augments
            cache = self._choices_view
            if cache is None or cache[0] is not stats or cache[1] is not augments:
                rows = {**self.store.mayhem_augments(), **stats}
                view = [{"id": str(aid), "name": row["name"], "rarity": row.get("rarity", "")}
                        for aid, row in rows.items() if aid != "3176" and row.get("name")]
                cache = self._choices_view = stats, augments, view
        return [row.copy() for row in cache[2]]

    def equipment(self, hero_id):
        rows = self._table("hero_item_recommendations.json").get(str(hero_id), {})
        denominator = "equipment_recommendation_heroes"
        if not rows:
            rows = self._table("hero_items.json").get(str(hero_id), {})
            denominator = "equipment_heroes"
        metadata = self._table("item_metadata.json")
        items = self.store.items
        out = []
        for iid, row in rows.items():
            static = items.get(str(iid), {})
            meta = metadata.get(iid, {})
            out.append({**row, "id": str(iid), "name": meta.get("name") or static.get("name") or iid,
                        "price": meta.get("total", static.get("price", meta.get("price", 0))), "tags": meta.get("types", []),
                        "actual_band": "all", "denominator_kind": denominator})
        # Boots only occur in the raw holdings table. Keep the different
        # population explicit in both the statistics page and recommendations.
        holdings = self._table("hero_item_holdings.json").get(str(hero_id), {})
        total = self._table("equipment_heroes.json").get(str(hero_id), {}).get("games", 0)
        for iid, meta in metadata.items():
            if iid == "1001" or "Boots" not in meta.get("types", []) or iid not in holdings or iid in rows:
                continue
            row = holdings[iid]
            out.append({**row, "id": iid, "name": meta["name"], "price": meta.get("total"),
                        "tags": meta["types"], "actual_band": "all", "denominator_kind": "equipment_heroes",
                        "common_boots": not row.get("low_sample") and row["games"] >= max(1000, total * 0.05),
                        "note": "鞋类持有统计，含装备干扰海克斯" + ("，样本偏少" if row.get("low_sample") else "")})
        return sorted(out, key=lambda r: (-r.get("games", 0), r["id"]))

    def item_metadata(self):
        """The active snapshot's item graph. Callers must not mutate it."""
        return self._table("item_metadata.json")

    def builds(self, hero_id):
        ds = self.store.dataset
        rows = self.store.core_builds(str(hero_id)) or []
        # In seq29 Viego's displayed order is not an ordered-route sample.
        display_only = bool(ds and ds.patch == "16.24" and ds.seq == 29 and str(hero_id) == "234")
        return [{**row, "ordering_semantics": "record_order" if row.get("ordered") is True and not display_only
                 else "display_order_only"}
                for row in rows]

    def static_augment(self, aid):
        return copy.deepcopy(self.store.augments.get(str(aid), {}))

    def static_item(self, iid):
        base = dict(self.store.items.get(str(iid), {}))
        meta = self._table("item_metadata.json").get(str(iid), {})
        return {**meta, **base, "tags": meta.get("types", [])}

    def static_hero(self, hid):
        return copy.deepcopy(self.store.heroes.get(str(hid), {}))

    def augment_name(self, aid):
        return self.store.augments.get(str(aid), {}).get("name") or self._table("augments.json").get(str(aid), {}).get("name") or str(aid)

    def item_name(self, iid):
        return self.static_item(iid).get("name") or str(iid)

    def hero_name(self, hid):
        return self.store.heroes.get(str(hid), {}).get("name") or str(hid)

    def refresh(self):
        # Keep downloads outside the UI read lock. PublicStore guards activation.
        self.store.sync_data(force=True, manual=True)
        if self.store.sync_error:
            raise RuntimeError("统计更新失败，继续使用已校验的本地快照：" + self.store.sync_error)
        return self.metadata
