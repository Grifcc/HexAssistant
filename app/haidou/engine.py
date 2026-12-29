from __future__ import annotations
from copy import deepcopy
import threading
import time
from lolhex.engine import Engine
from lolhex.config import Settings


class PersonalEngine(Engine):
    def __init__(self, catalog, session, home):
        settings = Settings(send_usage=False, check_data_updates=False, debug_mode=False, overlay_on_demand=True)
        self.catalog = catalog
        self.session = session
        self.observing = False
        self._workers = []
        self._previous_offer = None
        self._previous_phase = None
        self._game_until = 0.0
        self._offer_cache = (None, None)
        super().__init__(settings, home=home, store=catalog.store)
        self.store.hold = lambda: (self.state["phase"] == "ingame" or bool(self.state.get("champ_select"))
                                  or self.session.snapshot().get("phase") in ("ingame", "champ_select"))

    def start(self):
        if self.observing:
            return
        if any(t.is_alive() for t in self._workers):
            raise RuntimeError("识别线程正在停止，请稍后再启动")
        self._stop.clear()
        self._workers = [threading.Thread(target=fn, name=name, daemon=True)
                         for name, fn in (("data", self._data_loop), ("observer", self._observer_loop), ("vision", self._vision_loop))]
        self.observing = True
        for thread in self._workers:
            thread.start()

    def stop(self):
        self.observing = False
        super().stop()

    def _save_offer_shot(self, rect):
        if self.settings.debug_mode:
            super()._save_offer_shot(rect)

    def clear_offer(self):
        with self._lock:
            self._scan_epoch = getattr(self, "_scan_epoch", 0) + 1
            self._evaluation_revision += 1
            self.state.update(offer=None, evaluation=None)
            self._previous_offer = None
        self._rescan.set()

    def set_hero(self, hero_key, *, source="manual"):
        hid = self.store.resolve_hero(hero_key)
        if hid:
            phase = self.session.snapshot()["phase"]
            self.session.set_hero(hid, source=source, preserve_session=phase in ("ingame", "champ_select"))
            self.sync_hero(hid, source)

    def sync_hero(self, hid, source):
        # Preferences and repeated client polls are not manual overrides.
        # Only a change of champion should issue a new background prefetch.
        with self._lock:
            self._manual_hero = source in ("manual", "comparison")
            if self.state["hero_id"] == hid:
                self.state.update(hero_source=source, hero_candidates=[])
                return
            self.state.update(hero_candidates=[])
        if hid:
            self._set_hero_auto(hid, source)
        else:
            super().set_hero(None)

    def _set_hero_auto(self, hid, source):
        if source == "ocr" and self.state.get("hero_source") in ("lcu", "live", "manual", "comparison"):
            return
        super()._set_hero_auto(hid, source)

    def note_game(self, playing):
        # A missing render window is normal during reconnect. Allow several
        # 2-second polls before falling back to OCR-only phase transitions.
        self._game_until = time.monotonic() + 12 if playing else 0.0
        if not playing:
            self._previous_phase = None

    def _on_offer(self, offer):
        # Publish the last read even if the user picks before the next UI tick.
        super()._on_offer(offer)
        changed = bool(getattr(offer, "group_changed", False))
        self.sync_offer(reroll=changed and not getattr(self, "_scan_discarded", False))

    def sync_offer(self, *, reroll=False):
        if not self.observing:
            return
        with self._lock:
            offer = self.state.get("offer")
            if offer:
                # The detector keeps the old ID internally until a replacement
                # stabilizes. Do not show that stale ID or shift the other cards.
                pending = offer.get("pending_columns") or ()
                slots = [None if i < len(pending) and pending[i] else aid
                         for i, aid in enumerate(offer.get("slots", []))]
                self.session.set_offer(slots, source="ocr")
                self._previous_offer = tuple(slots)
            elif self._previous_offer is not None or reroll:
                self.session.set_offer([], source="ocr", reroll=reroll)
                self._previous_offer = None

    def state_key(self, ctx):
        """Session revisions include picks, pending columns, time, gold and roster."""
        ds = self.store.dataset
        return (ctx["session_id"], ctx["revision"], getattr(ds, "revision", None),
                id(ds), id(self.store.static), id(getattr(self.store.official, "snapshot", None)))

    def evaluate_context(self, ctx):
        """Share one rating pass between the two timers and the dashboard."""
        from .recommendation import evaluate_offer
        with self.catalog.lock, self.store._lock:
            # When the cards disappear only the shop displays the last offer.
            key = self.state_key(ctx), tuple(ctx["offer"])
            if key != self._offer_cache[0]:
                self._offer_cache = key, evaluate_offer(self.catalog, ctx)
            return deepcopy(self._offer_cache[1])

    def snapshot(self):
        snap = super().snapshot()
        if not self.observing:
            return snap
        phase = snap.get("phase")
        if phase != "ingame" and time.monotonic() < self._game_until:
            phase = "ingame"
        if self._previous_phase == "ingame" and phase != "ingame":
            self.session.reset(keep_hero=False)
            self.clear_offer()
            snap["offer"] = None
            snap["evaluation"] = None
        self._previous_phase = phase
        # Window detection only knows that the client exists. Keep the more
        # precise LCU phase and bench until gameflow changes or disconnects.
        if phase and not (phase == "client" and self.session.snapshot()["phase"] == "champ_select"):
            self.session.update_live({"phase": phase, "source": "ocr"})
        if snap.get("hero_source") == "preference" and (snap.get("champ_select") or phase == "ingame"):
            self.session.set_hero(None, source="pending", preserve_session=True)
            self.sync_hero(None, None)
            snap.update(hero_id=None, hero_source=None, hero=None)
        elif snap.get("hero_id") and snap.get("hero_source") in (None, "ocr"):
            ctx = self.session.snapshot()
            source = ctx["sources"].get("champion_id", {}).get("source")
            if source in ("lcu", "live", "manual", "comparison") and ctx["champion_id"]:
                self.sync_hero(ctx["champion_id"], source)
            else:
                self.session.set_hero(snap["hero_id"], source="ocr", preserve_session=phase == "ingame")
        # OCR may publish a replacement while we reconcile the champion.
        # Capture its boxes and the masked slots together, then release the
        # engine lock before looking up any statistics.
        with self._lock:
            self.sync_offer()
            if snap.get("offer") != self.state.get("offer"):
                snap["offer"] = deepcopy(self.state.get("offer"))
            ctx = self.session.snapshot()
        snap["state_key"] = self.state_key(ctx)
        # evaluate_offer already returns the full upstream slot format. Merging
        # the old rows could restore details from a card that just rerolled.
        snap["evaluation"] = self.evaluate_context(ctx) if snap["offer"] else None
        return snap
