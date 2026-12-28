"""导出 FastAPI 自动生成的 OpenAPI JSON 到 docs/openapi.json（可直接导入 Apifox）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.main import app


def main() -> None:
    out_path = ROOT / "docs" / "openapi.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    schema = app.openapi()
    out_path.write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8")
    paths_count = len(schema.get("paths", {}))
    print(f"已导出 {out_path}（共 {paths_count} 条 HTTP 路径）")


if __name__ == "__main__":
    main()
