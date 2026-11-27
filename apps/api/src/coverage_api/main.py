"""The ASGI application: `uvicorn coverage_api.main:app`.

Settings come from COVERAGE_* environment variables (see coverage_db.settings).
"""

from coverage_api.app import create_app
from coverage_api.logs import configure_logging
from coverage_db.settings import get_api_settings

configure_logging(get_api_settings().log_level)
app = create_app()
