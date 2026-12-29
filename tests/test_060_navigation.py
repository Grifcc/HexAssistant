"""Navigation and account data contracts for the four-page assistant."""
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from haidou.controller import Controller
from haidou.ui import MainWindow


def test_page_order():
    assert [name for name, _ in MainWindow.PAGE_INFO] == ["对局推荐", "战绩与对手", "版本数据", "连接与设置"]


def test_connected_account_opens_settings_without_score_storage(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path / "recognition"))
    controller = Controller(tmp_path)
    controller.timer.stop()
    controller.account = {"id": "test", "region": "CN", "name": "测试玩家#CN1"}
    controller._connected = True
    window = MainWindow(controller)
    try:
        for name in ("score", "scores", "score_read", "skill_rows", "import_scores", "record_estimate", "read_score_image"):
            assert not hasattr(controller, name), name
        assert {"score", "score_busy"}.isdisjoint(controller.snapshot())
        assert window.account_button.text() == "连接与设置"
        window.account_button.click()
        assert window.navigation.currentRow() == window.pages.currentIndex() == 3
        assert window.page_title.text() == "连接与设置"
        assert window.pages.currentWidget().isAncestorOf(window.connect_button)
    finally:
        window.close()
        window.deleteLater()
        controller.close()
        app.processEvents()
    assert not (tmp_path / "scores.json").exists()


def test_removed_references_absent_from_app_and_current_docs():
    root = Path(__file__).resolve().parents[1]
    files = [root / "README.md", root / "docs/0.2.0试用说明.md", root / "docs/导入格式.md"]
    files.extend(p for p in (root / "app/haidou").rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    for path in files:
        data = path.read_bytes().lower()
        for term in ("hexbox", "hexdata", "隐藏分", "scores.json"):
            assert term.encode("utf-8") not in data, f"{path.relative_to(root)} contains {term}"
