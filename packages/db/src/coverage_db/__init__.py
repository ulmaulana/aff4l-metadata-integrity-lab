"""Persistence for AFF4-L Coverage Lab.

SQLModel models, Alembic migrations (including the Procrastinate schema), the
container file store and the owner-scoped repository functions shared by the
API and the worker. Domain behaviour (building, verifying, mutating, coverage)
lives in coverage_core; this package stores its inputs and results.

Every query on a user-owned table filters by owner inside the SQL statement,
never after the rows are loaded.
"""

__version__ = "1.0.0"
