"""Offline refresh microbenchmark. Run with PYTHONPATH=app on Windows."""
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch
import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtWidgets import QApplication
from haidou.controller import Controller
from haidou.engine import PersonalEngine
from haidou.overlay import GameOverlay
from haidou.ui import MainWindow
from lolhex.vision import window


def run(ctl, app, hud, scenario, count=60):
    def tick(i):
        if scenario == "live" and i % 4 == 0:
            ctl.session.update_live({"gold": 1200 + i, "game_time": 50 + i / 4})
        hud._tick()
        if i % 2 == 0:
            ctl._tick()
        app.processEvents()

    for i in range(4):
        tick(i)
    samples = []
    for _ in range(3):
        start = perf_counter()
        for i in range(count):
            tick(i)
        samples.append((perf_counter() - start) * 1000 / count)
    assert hud._last_error is None
    if scenario != "idle":
        assert "★" in hud.panel.offer_buttons[0].text()
    print(f"{scenario}: {median(samples):.3f} ms/tick, {samples}")


def main():
    with TemporaryDirectory() as tmp, patch.dict(os.environ, ARAMHEX_HOME=tmp, HAIDOU_HOME=tmp), \
            patch.object(PersonalEngine, "_prefetch_hero", lambda *_: None), \
            patch("haidou.overlay._native_available", lambda: False), \
            patch.object(window, "find_game_window", lambda: 123), \
            patch.object(window, "is_foreground", lambda _: True), \
            patch.object(window, "client_rect", lambda _: window.Rect(0, 0, 1920, 1080)):
        app = QApplication.instance() or QApplication([])
        c = Controller(Path(tmp), offline=True)
        c.timer.stop()
        w = MainWindow(c)
        hud = GameOverlay(c)
        hud.timer.stop()
        # Avoid native draw calls. Time the shared logic and shop panel only.
        hud.badges.update_from = hud.champ.update_from = lambda *_: None
        try:
            run(c, app, hud, "idle")
            c.engine.observing = True
            c.engine._set(phase="ingame", hero_id="1", offer={"slots": ["1097", "1136", "1044"]})
            c.add_extra_augment("1030")
            run(c, app, hud, "static")
            run(c, app, hud, "live")
        finally:
            hud.close()
            w.close()
            c.close()
            c.executor.shutdown(wait=True)
            c.repo.close()
            app.processEvents()


if __name__ == "__main__":
    main()
