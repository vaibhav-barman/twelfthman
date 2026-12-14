"""Write the app's OpenAPI schema to docs/openapi.json (`make openapi`).

Builds the app with a fresh engine and no providers: the schema comes from the route
definitions only, so no keys or network are needed and nothing env-specific is embedded.
"""

from __future__ import annotations

import json
from pathlib import Path

from backend.config import PROJECT_ROOT

OPENAPI_PATH: Path = PROJECT_ROOT / "docs" / "openapi.json"


def build_schema() -> dict:
    from backend.fantasy_engine import FantasyEngine
    from backend.main import create_app

    # static_dir with no index.html: never mount the SPA, whatever frontend/dist holds.
    app = create_app(fantasy_engine=FantasyEngine(), static_dir=PROJECT_ROOT / "docs" / "_none")
    return app.openapi()


def render_schema(schema: dict) -> str:
    return json.dumps(schema, sort_keys=True, indent=2) + "\n"


def main() -> None:
    OPENAPI_PATH.parent.mkdir(parents=True, exist_ok=True)
    OPENAPI_PATH.write_text(render_schema(build_schema()))
    print(f"wrote {OPENAPI_PATH}")


if __name__ == "__main__":
    main()
