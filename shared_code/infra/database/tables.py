"""Database table metadata and maintenance helpers."""

import typing as t
from warnings import deprecated

from typedal import TypeDAL

if t.TYPE_CHECKING:
    from shared_code.services.caching import CacheService

    from .context import DatabaseContext


def is_readonly_table(db: TypeDAL, table_name: str) -> bool:
    """Return whether a table is rebuilt or refreshed by a database function."""
    if table_name.endswith("_model"):
        return True

    table_model = f"{table_name}_model"
    rows = db.executesql(
        """
        SELECT 1
        FROM pg_proc function
        JOIN pg_namespace namespace ON namespace.oid = function.pronamespace
        WHERE namespace.nspname = 'public'
          AND function.proname IN (
              %(rebuild)s,
              %(rebuild_model)s,
              %(refresh)s,
              %(refresh_model)s
          )
        LIMIT 1
        """,
        placeholders={
            "rebuild": f"rebuild_{table_name}",
            "rebuild_model": f"rebuild_{table_model}",
            "refresh": f"refresh_{table_name}",
            "refresh_model": f"refresh_{table_model}",
        },
    )
    return bool(rows)


type MaterializedModel = t.Literal["method", "organisation", "product", "supplier", "tagged", "vision"]


@deprecated(
    "rebuild_model() truncates the model table and can deadlock with concurrent readers; use sync_model() instead."
)
def rebuild_model(db: DatabaseContext, table: MaterializedModel, caching: CacheService | None = None) -> None:
    """Rebuild the materialized model table of one effective-dated table."""
    from shared_code.services.caching.writes import invalidate_cache

    db.executesql(f"select rebuild_{table}_model()")
    invalidate_cache(db, table, caching=caching)


def sync_model(db: DatabaseContext, table: MaterializedModel, caching: CacheService | None = None) -> None:
    """Bring the model table of one effective-dated table up to date.

    Only changed rows are deleted or inserted, so readers are never blocked and
    long import transactions cannot deadlock with them on table locks.
    """
    from shared_code.services.caching.writes import invalidate_cache

    db.executesql("select sync_effdt_model_rows(%(table)s)", placeholders={"table": table})
    invalidate_cache(db, table, caching=caching)
