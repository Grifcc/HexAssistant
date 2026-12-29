"""Observation-only thread hotkeys. No hooks, polling or input synthesis."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import logging
import sys

from PySide6.QtCore import QAbstractNativeEventFilter
from PySide6.QtGui import QGuiApplication

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_NOREPEAT = 0x4000
KEYS = ("1", "2", "3", "4", "Z", "H")
# Never reuse IDs. A message from a previous observation can still be queued.
_ids = iter(range(0x5000, 0xC000))
log = logging.getLogger(__name__)


def _windows_api():
    api = ctypes.WinDLL("user32", use_last_error=True)
    api.RegisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT)
    api.RegisterHotKey.restype = wintypes.BOOL
    api.UnregisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int)
    api.UnregisterHotKey.restype = wintypes.BOOL
    return api


class GlobalHotkeys(QAbstractNativeEventFilter):
    """Owned by the controller. All operations run on the Qt GUI thread."""

    def __init__(self, callback):
        super().__init__()
        self._callback = callback
        self._app = None
        self._api = None
        self._registered = {}
        self.unavailable = ()

    def start(self):
        app = QGuiApplication.instance()
        if (self._app is not None or sys.platform != "win32"
                or not isinstance(app, QGuiApplication) or app.platformName() != "windows"):
            return
        try:
            self._api = _windows_api()
            app.installNativeEventFilter(self)
            self._app = app
            for key in KEYS:
                ident = next(_ids, None)
                if ident is not None and self._api.RegisterHotKey(None, ident, MOD_ALT | MOD_NOREPEAT, ord(key)):
                    self._registered[ident] = key
        except (OSError, AttributeError, RuntimeError):
            log.exception("初始化局内快捷键失败")
            self.stop()
        self.unavailable = tuple(key for key in KEYS if key not in self._registered.values())
        if not self._registered and self._app is not None:
            self._app.removeNativeEventFilter(self)
            self._app = None

    def stop(self):
        registered, self._registered = self._registered, {}
        self.unavailable = ()
        for ident in registered:
            if not self._api.UnregisterHotKey(None, ident):
                log.warning("注销局内快捷键失败，ID %s", ident)
        if self._app is not None:
            self._app.removeNativeEventFilter(self)
            self._app = None

    def trigger(self, key):
        """Also usable offscreen. The controller always checks the live guards."""
        if key in KEYS and key not in self.unavailable:
            self._callback(key)

    def nativeEventFilter(self, event_type, message):
        if not self._registered or event_type not in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            return False, 0
        msg = wintypes.MSG.from_address(int(message))
        if msg.message != WM_HOTKEY or msg.hWnd:
            return False, 0
        key = self._registered.get(msg.wParam)
        if not key or msg.lParam != (ord(key) << 16 | MOD_ALT):
            return False, 0
        self.trigger(key)
        return True, 0
