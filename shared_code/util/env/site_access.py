"""Who may see an install: everyone, logged-in users, or members only."""

import enum
import os
import typing as t

from .state_of_development import StateOfDevelopment

SITE_ACCESS_KEY = "SITE_ACCESS"


class SiteAccess(enum.StrEnum):
    """Visibility of every non-auth page of an install."""

    PUBLIC = "public"
    LOGIN = "login"
    MEMBERS = "members"

    @classmethod
    def default_for(cls, state: StateOfDevelopment) -> t.Self:
        """Acceptance installs are members-only unless configured otherwise."""
        if state.is_acceptatie():
            return cls(cls.MEMBERS)
        else:
            return cls(cls.PUBLIC)

    @classmethod
    def from_key(cls, key: str) -> t.Self:
        """Parse a configured value, explaining which values are allowed when it is unknown."""
        try:
            return cls(key.strip().lower())
        except ValueError:
            allowed = "|".join(cls.options())
            raise ValueError(f"Unknown {SITE_ACCESS_KEY} {key!r}; use one of {allowed}.") from None

    @classmethod
    def from_environ(cls, state: StateOfDevelopment) -> t.Self:
        """Read `SITE_ACCESS`, falling back on the default for the state of development."""
        if value := os.environ.get(SITE_ACCESS_KEY, "").strip():
            return cls.from_key(value)
        else:
            return cls.default_for(state)

    @classmethod
    def options(cls) -> list[str]:
        """Return the allowed values in order of strictness."""
        return [member.value for member in cls]

    def requires_login(self) -> bool:
        """Does every non-auth page need a logged-in user?"""
        return self is not SiteAccess.PUBLIC


__all__ = ["SITE_ACCESS_KEY", "SiteAccess"]
