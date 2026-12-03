"""The kind of environment an install is: development, test, acceptance or production.

Both the host-side `edwh` tasks and the containers read `STATE_OF_DEVELOPMENT`, so this
module only uses the standard library.
"""

import enum
import os
import typing as t

STATE_OF_DEVELOPMENT_KEY = "STATE_OF_DEVELOPMENT"


class StateOfDevelopment(enum.Enum):
    """Environment kind that sets the safety level and the defaults of an install."""

    ONT = "Ontwikkel"
    TEST = "Test"
    ACC = "Acceptatie"
    PRD = "Productie"

    @classmethod
    def from_key(cls, key: str) -> t.Self:
        """Parse a key such as `ONT` or `acc`, explaining which keys are allowed when it is unknown."""
        normalized = key.strip().upper()
        try:
            return cls[normalized]
        except KeyError:
            allowed = "|".join(cls.options())
            raise ValueError(f"Unknown {STATE_OF_DEVELOPMENT_KEY} {key!r}; use one of {allowed}.") from None

    @classmethod
    def from_value(cls, value: str) -> t.Self:
        """Get the member from its label; same as StateOfDevelopment('Ontwikkel')."""
        return cls(value)

    @classmethod
    def from_environ(cls, default: StateOfDevelopment | None = None) -> t.Self:
        """Read the current state from the process environment.

        Containers always receive `STATE_OF_DEVELOPMENT` from docker compose. The default
        only applies to processes started without it, such as local scripts.
        """
        value = os.environ.get(STATE_OF_DEVELOPMENT_KEY, "").strip()
        if value:
            return cls.from_key(value)
        elif default is not None:
            return cls(default.value)
        else:
            raise ValueError(f"{STATE_OF_DEVELOPMENT_KEY} is not set.")

    @classmethod
    def options(cls) -> list[str]:
        """Return the allowed keys in their documented order."""
        return [member.name for member in cls]

    def is_productie(self) -> bool:
        """Is this a production-like install that must never use development shortcuts?"""
        return self in (StateOfDevelopment.ACC, StateOfDevelopment.PRD)

    def is_ontwikkel(self) -> bool:
        """Is this a development or test install where development shortcuts are allowed?"""
        return self in (StateOfDevelopment.ONT, StateOfDevelopment.TEST)

    def is_acceptatie(self) -> bool:
        """Is this an acceptance install that must be recognisable as such?"""
        return self is StateOfDevelopment.ACC

    def __str__(self) -> str:
        """Use with `str(sod)`."""
        return self.name

    def __repr__(self) -> str:
        """Use with `repr(sod)`."""
        return f"StateOfDevelopment({self.value})"


__all__ = ["STATE_OF_DEVELOPMENT_KEY", "StateOfDevelopment"]
