"""Created/updated timestamps recorded in UTC."""

from typedal import TypeDAL
from typedal.fields import DatetimeField
from typedal.mixins import Mixin
from typedal.types import OpRow, Set

from shared_code.data_model.representers import dutch_date
from shared_code.util.time import utcnow


class UtcTimestampsMixin(Mixin):
    """Like typedal's `TimestampsMixin`, but on the UTC clock instead of the container's local time."""

    # dutch_date, because py4web would otherwise represent it with a `document.write()` in US format,
    # which is ugly, shows the UTC value as if it were local time and also breaks htmx
    created_at = DatetimeField(default=utcnow, writable=False, represent=dutch_date)
    updated_at = DatetimeField(default=utcnow, writable=False, represent=dutch_date)

    @classmethod
    def __on_define__(cls, db: TypeDAL) -> None:
        """Keep `updated_at` current on every update."""
        super().__on_define__(db)

        def set_updated_at(_: Set, row: OpRow) -> None:
            row["updated_at"] = utcnow()

        # upsert skips before-hooks, which would leave updated_at stale, so it refuses instead:
        cls.before_update(set_updated_at, upsert="error")
