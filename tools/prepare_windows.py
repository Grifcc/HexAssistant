"""Compile the project's vector mark and Windows version resource for PyInstaller."""
from pathlib import Path
import struct
import sys

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
from haidou import __version__


def compile_icon():
    assets = ROOT / "app" / "haidou"
    svg = QSvgRenderer(str(assets / "mark.svg"))
    if not svg.isValid():
        raise ValueError("Invalid icon source")
    sizes = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
    header = bytearray(struct.pack("<HHH", 0, 1, len(sizes)))
    body = bytearray()
    for size in sizes:
        frame = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
        frame.fill(Qt.transparent)
        painter = QPainter(frame)
        painter.setRenderHint(QPainter.Antialiasing)
        svg.render(painter)
        painter.end()
        stream = QBuffer()
        stream.open(QIODevice.WriteOnly)
        if not frame.save(stream, "PNG"):
            raise RuntimeError("Failed to compile icon")
        data = bytes(stream.data())
        header += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32,
                              len(data), 6 + 16 * len(sizes) + len(body))
        body += data
    (assets / "haidou.ico").write_bytes(header + body)


def version_info():
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
    )
    version = tuple(map(int, __version__.split("."))) + (0,)
    strings = {"FileDescription": "海斗助手 · 海克斯大乱斗", "ProductName": "海斗助手",
               "InternalName": "HaidouAssistant", "OriginalFilename": "HaidouAssistant.exe",
               "FileVersion": __version__, "ProductVersion": __version__}
    resource = VSVersionInfo(
        ffi=FixedFileInfo(filevers=version, prodvers=version, mask=0x3F, flags=0,
                          OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
        kids=[StringFileInfo([StringTable("080404b0", [StringStruct(k, v) for k, v in strings.items()])]),
              VarFileInfo([VarStruct("Translation", [0x804, 1200])])],
    )
    (ROOT / "build").mkdir(exist_ok=True)
    (ROOT / "build" / "windows-version.txt").write_text(str(resource), encoding="utf-8")


if __name__ == "__main__":
    compile_icon()
    version_info()
    print(__version__)
