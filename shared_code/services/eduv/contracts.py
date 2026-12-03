"""Edu-V M2M token service contract."""

import abc
from urllib.parse import urlsplit

from endow import Service

CATALOGUE_SCOPE = "eduv.catalogue"
# plain HTTP never leaves the machine for these hosts, which local test servers rely on
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class EduVTokenError(Exception):
    """Raised when a supplier's authorization server does not issue an access token."""


def require_https(url: str, purpose: str) -> None:
    """Refuse to send Edu-V credentials (client assertion or bearer token) over plain HTTP.

    HTTP is only accepted for loopback hosts, where the traffic does not leave the machine.
    """
    parts = urlsplit(url)
    if parts.scheme == "https":
        return
    if parts.scheme == "http" and parts.hostname in LOOPBACK_HOSTS:
        return

    raise EduVTokenError(f"{purpose} must use https, got {url}")


class EduVTokenProvider(Service, abc.ABC):
    """Obtain Edu-V access tokens from a supplier's authorization server."""

    @abc.abstractmethod
    def access_token(self, token_url: str, client_id: str, scope: str) -> str:
        """Return a valid access token for `scope` from the authorization server at `token_url`.

        `client_id` is the identifier that supplier's authorization server registered for us; Edu-V leaves it to
        each supplier, so it differs per supplier and is not our OIN.
        """
        ...

    @classmethod
    def from_env(cls) -> EduVTokenProvider:
        """Build the `private_key_jwt` provider; its key is only read once a token is requested."""
        from .private_key_jwt import PrivateKeyJwtTokenProvider

        return PrivateKeyJwtTokenProvider.from_env()
