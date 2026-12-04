"""Export the OpenAPI document to docs/openapi.json (no database required)."""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.main import create_app  # noqa: E402


def main() -> int:
    spec = create_app().openapi()
    target = ROOT / "docs" / "openapi.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("wrote docs/openapi.json: %d paths, %d bytes" % (len(spec["paths"]), target.stat().st_size))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())