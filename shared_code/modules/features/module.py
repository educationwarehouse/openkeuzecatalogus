"""Feature flags: product behaviour that admins switch per install, stored as catalogue settings.

Security boundaries such as who may see the site are not feature flags: they live in the
install settings (`.env`) so no admin toggle can open up a protected install.
"""

import dataclasses as dc
import typing as t
from pathlib import Path

from endow import Domain

from shared_code.data_model import CatalogusSetting
from shared_code.infra.flag_cache import FlagBasedCache
from shared_code.modules.auth import AuthContext
from shared_code.modules.catalogus_settings import CatalogusSettings

if t.TYPE_CHECKING:
    from shared_code.infra.database import DatabaseContext

FEATURE_KEY_PREFIX = "feature."


@dc.dataclass(frozen=True)
class FeatureFlag:
    """A switchable feature with the behaviour it has until an admin changes it."""

    name: str
    description: str
    default: bool = False


# Register each flag here, so its default and description live next to the code that reads it.
# For example: "catalog.compare_v2": FeatureFlag("catalog.compare_v2", "Nieuwe vergelijkingspagina"),
FEATURE_FLAGS: dict[str, FeatureFlag] = {}


class FeatureState(t.TypedDict):
    """A flag with its current value, for the admin settings page and the CLI."""

    name: str
    description: str
    default: bool
    enabled: bool


class UnknownFeatureError(KeyError):
    """Raised for a flag name that is not registered in `FEATURE_FLAGS`."""


def _load_stored_flags() -> dict[str, bool]:
    """Read every stored flag value in one query; flags without a row keep their default."""
    rows = (
        CatalogusSetting.where(CatalogusSetting.key.startswith(FEATURE_KEY_PREFIX))
        .select(CatalogusSetting.key, CatalogusSetting.value)
        .collect()
    )

    return {row.key.removeprefix(FEATURE_KEY_PREFIX): row.value is True for row in rows}


# Flags are read on many requests, so each process keeps them in memory. Switching a flag
# touches the shared flag file, after which every process reloads them on its next read.
FEATURE_FLAGS_FLAG = Path("/shared_cache/featureflags.flag")
_stored_flags = FlagBasedCache[dict[str, bool]](FEATURE_FLAGS_FLAG, data=_load_stored_flags)


class Features(Domain):
    """Read and switch registered feature flags."""

    db: DatabaseContext
    auth: AuthContext
    catalogus_settings: CatalogusSettings

    @staticmethod
    def _flag(name: str) -> FeatureFlag:
        """Return a registered flag, so a typo never silently reads as 'off'."""
        try:
            return FEATURE_FLAGS[name]
        except KeyError:
            raise UnknownFeatureError(f"Unknown feature flag {name!r}") from None

    def is_enabled(self, name: str) -> bool:
        """Return the stored value of a flag, or its default when no admin has changed it."""
        flag = self._flag(name)
        stored = _stored_flags.get().get(name)

        if stored is None:
            return flag.default
        else:
            return stored

    def set_enabled(self, name: str, enabled: bool) -> None:
        """Switch a flag and let every process reload the flags; only admins and services may do this."""
        self._flag(name)
        self.catalogus_settings.set(f"{FEATURE_KEY_PREFIX}{name}", value=enabled)
        self.invalidate_cache()

    @staticmethod
    def invalidate_cache() -> None:
        """Make every process reload the stored flags on its next read."""
        _stored_flags.invalidate()

    def states(self) -> list[FeatureState]:
        """Return every registered flag with its current value, sorted by name."""
        return [
            FeatureState(
                name=flag.name,
                description=flag.description,
                default=flag.default,
                enabled=self.is_enabled(flag.name),
            )
            for flag in sorted(FEATURE_FLAGS.values(), key=lambda flag: flag.name)
        ]


__all__ = [
    "FEATURE_FLAGS",
    "FEATURE_FLAGS_FLAG",
    "FEATURE_KEY_PREFIX",
    "FeatureFlag",
    "FeatureState",
    "Features",
    "UnknownFeatureError",
]
