from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "app"))
from haidou.__main__ import main

if __name__ == "__main__":
    try:
        result = main()
    except Exception:
        import traceback
        from haidou.paths import user_home
        error = traceback.format_exc()
        (user_home() / "startup-error.log").write_text(error, encoding="utf-8")
        if sys.stderr:
            print(error, file=sys.stderr)
        result = 1
    raise SystemExit(result)
