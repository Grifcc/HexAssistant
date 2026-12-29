"""Keep packaging choices separate from the installed Python dependencies."""
import json
from pathlib import Path


def compact_icons(source: Path, output: Path):
    """Store repeated PNG payloads once. Preserve source IDs and exact bytes."""
    doc = json.loads(source.read_text(encoding="utf-8"))
    aliases = {}
    for kind, icons in doc["icons"].items():
        first = {}
        refs = {}
        for key, blob in list(icons.items()):
            previous = first.setdefault(blob, key)
            if previous != key:
                refs[key] = previous
                del icons[key]
        if refs:
            aliases[kind] = refs
    doc["aliases"] = aliases
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def needed_for_haidou(name: str) -> bool:
    key = name.replace("\\", "/").lower()
    if key == "rapidocr/models/ch_ppocr_mobile_v2.0_cls_mobile.onnx":
        return False
    # GDI screen grabs and raster Qt widgets don't use video codecs, software
    # OpenGL, or the alternative Direct2D platform plugin.
    if key.startswith("cv2/opencv_videoio_ffmpeg") and key.endswith(".dll"):
        return False
    if key in {"pyside6/opengl32sw.dll", "pyside6/plugins/platforms/qdirect2d.dll",
               "onnxruntime/capi/onnxruntime.dll"}:
        return False
    if key.startswith("pyside6/translations/"):
        return key.endswith(("_zh_cn.qm", "_zh_tw.qm", "_en.qm"))
    return True


def check_inference_backend(binaries):
    """1.30 CPU wheels embed inference in the Python extension. Fail closed if
    an updated wheel ever links to the separate C API DLL instead."""
    import pefile
    modules = [src for name, src, _ in binaries if name.lower().endswith("onnxruntime_pybind11_state.pyd")]
    if len(modules) != 1:
        raise RuntimeError("Check the packaged ONNX Runtime Python backend")
    with pefile.PE(modules[0], fast_load=True) as pe:
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY[k] for k in (
            "IMAGE_DIRECTORY_ENTRY_IMPORT", "IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT")])
        for table in ("DIRECTORY_ENTRY_IMPORT", "DIRECTORY_ENTRY_DELAY_IMPORT"):
            if any(imp.dll.lower() == b"onnxruntime.dll" for imp in getattr(pe, table, ())):
                raise RuntimeError("This ONNX Runtime requires onnxruntime.dll. Revisit the package filter.")
