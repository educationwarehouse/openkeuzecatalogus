"""Hide routes that only serve the private app on installs without it."""

import typing as t

from py4web.core import HTTP, Fixture

from .. import settings


class PrivateAppRequired(Fixture):
    """Answer 404 when the private app (Visie-keuzemodule) is disabled for this install."""

    def on_request(self, context: dict[str, t.Any]) -> None:
        """Stop before the controller so a disabled feature looks like it does not exist."""
        if not settings.PRIVATE_APP_ENABLED:
            raise HTTP(404)


private_app_required = PrivateAppRequired()

__all__ = ["PrivateAppRequired", "private_app_required"]
