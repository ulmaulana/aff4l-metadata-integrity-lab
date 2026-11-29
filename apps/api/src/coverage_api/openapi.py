"""Write the OpenAPI schema: `python -m coverage_api.openapi <path>`.

packages/api-types generates its TypeScript types from this file. The schema
is built from a placeholder configuration; nothing connects to a database.
"""

import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from coverage_api.app import create_app
from coverage_api.context import ApiContext
from coverage_db.settings import ApiSettings

PLACEHOLDER_DATABASE = "postgresql+psycopg://openapi@127.0.0.1:5432/openapi"
PLACEHOLDER_ORIGIN = "https://coverage.invalid"


def build_schema() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="coverage-openapi-") as directory:
        settings = ApiSettings(  # type: ignore[call-arg]  # _env_file: a pydantic-settings option
            _env_file=None,  # the schema never depends on a local .env file
            database_url=PLACEHOLDER_DATABASE,
            storage_dir=Path(directory),
            public_url=PLACEHOLDER_ORIGIN,
        )
        context = ApiContext.from_settings(settings)
        try:
            return create_app(context).openapi()
        finally:
            context.engine.dispose()


def render(schema: dict[str, Any]) -> str:
    return json.dumps(schema, indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        sys.stderr.write("usage: python -m coverage_api.openapi <path>\n")
        return 2
    target = Path(argv[0])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render(build_schema()), encoding="utf-8", newline="\n")
    sys.stdout.write(f"wrote {target}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
