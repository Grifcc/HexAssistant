"""Isolated, interactive practice state for the actual equipment overlay."""
from .context import SessionStore
from .opponents import OpponentHistory
from .recommendation import evaluate_offer, recommend_items


class Preview:
    def __init__(self, controller, count=3):
        self.catalog = controller.catalog
        self.hotkeys_enabled = controller.hotkeys_enabled
        source = controller.session.snapshot()
        self.session = SessionStore()
        self.session.set_hero(source.get("champion_id") or "1")
        self.session.set_band(source.get("band", "all"))
        self.session.set_items(source.get("items", []))
        gold = source.get("gold")
        self.session.set_gold(gold if gold is not None and gold > 0 else 1400)
        if source.get("patch"):
            self.session.update_live({"patch": source["patch"]})
        confirmed = source.get("confirmed_augments", [])
        extras = source.get("extra_augments", {})
        for aid in confirmed:
            self.session.confirm_augment(aid, extra=aid in extras, granted_by=extras.get(aid))

        group = source.get("last_offer") or {}
        slots = source.get("offer") or group.get("slots") or []
        if group.get("choice") or len(slots) != count or not any(a and a not in confirmed for a in slots):
            samples = ["1030", "1097", "1318", "1002"]
            slots = [aid for aid in samples if aid not in confirmed]
            if len(slots) < count:
                slots.extend(row["id"] for row in self.catalog.augment_choices()
                             if row["id"] not in confirmed and row["id"] not in samples)
        self.session.set_offer(slots[:count])
        self._records = OpponentHistory(controller)
        self._opponents = []
        if controller._connected and controller.account.get("id"):
            recent = controller.repo.player_summary(controller.account, limit=1)["matches"]
            if recent:
                self._records.select_match(recent[0]["key"])
                self._opponents = [{**row, "queryable": False, "status": "本地记录"}
                                   for row in self._records.rows("saved")]

    def snapshot(self):
        state = self.session.snapshot()
        with self.catalog.lock, self.catalog.store._lock:
            return {"context": state,
                    "heroes": self.catalog.heroes(state["band"]),
                    "augment_choices": self.catalog.augment_choices(),
                    "selected": [{"id": i, "name": self.catalog.augment_name(i)} for i in state["confirmed_augments"]],
                    "evaluation": evaluate_offer(self.catalog, state),
                    "equipment": recommend_items(self.catalog, state),
                    "opponents": self._opponents, "preview": True,
                    "hotkeys_enabled": self.hotkeys_enabled}

    def opponent_matches(self, key):
        return self._records.matches(key)

    def confirm_augment(self, aid, offer_id=None, index=None):
        self.session.confirm_augment(aid, offer_id=offer_id, index=index)

    def add_extra_augment(self, aid, granted_by=None):
        self.session.confirm_augment(aid, extra=True, granted_by=granted_by)

    def remove_augment(self, aid):
        self.session.remove_augment(aid)
