"""GET /api/health: the API is up and the database answers."""

from fastapi import APIRouter
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from coverage_api import __version__, schemas
from coverage_api.errors import ApiError, ErrorResponse
from coverage_api.security import DbSession

router = APIRouter(prefix="/api", tags=["health"])


@router.get(
    "/health",
    operation_id="getHealth",
    response_model=schemas.HealthOut,
    responses={503: {"model": ErrorResponse, "description": "Database not reachable"}},
)
def get_health(db: DbSession) -> schemas.HealthOut:
    try:
        db.connection().execute(text("SELECT 1"))
    except SQLAlchemyError:
        raise ApiError(
            503, "database_unreachable", "Health check failed: the database is not reachable."
        ) from None
    return schemas.HealthOut(status="ok", database="reachable", version=__version__)
