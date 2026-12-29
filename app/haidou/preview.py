"""Isolated, interactive practice state for the actual equipment overlay."""
from .context import SessionStore
from .opponents import OpponentHistory
from .recommendation import evaluate_offer, recommend_items


class Preview:
    def __init__(self, controller, count=3):
        self.catalog = controller.catalog
        source = controller.session.snapshot()
        self.session = SessionStore()
        self.session.set_hero(source.get("champion_id") or "1")
        self.session.set_band(source.get("band", "all"))
        self.session.set_gold(1400)
        group = source.get("last_offer") or {}
        sample = ["1030", "1097", "1318", "1002"]
        self.session.set_offer(group["slots"] if len(group.get("slots", [])) == count else sample[:count])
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
                    "opponents": self._opponents, "preview": True}

    def opponent_matches(self, key):
        return self._records.matches(key)

    def confirm_augment(self, aid, offer_id=None, index=None):
        self.session.confirm_augment(aid, offer_id=offer_id, index=index)

    def add_extra_augment(self, aid, granted_by=None):
        self.session.confirm_augment(aid, extra=True, granted_by=granted_by)

    def remove_augment(self, aid):
        self.session.remove_augment(aid)
