"""Fake Edu-V token provider for tests."""

from .contracts import EduVTokenProvider

FAKE_BEARER = "fake-eduv-access-token"


class StaticEduVTokenProvider(EduVTokenProvider):
    """Hand out a fixed access token and record which authorization servers were asked."""

    def __init__(self, bearer: str = FAKE_BEARER) -> None:
        """Configure the access token returned for every request."""
        super().__init__()
        self.bearer = bearer
        self.requests: list[tuple[str, str, str]] = []

    @classmethod
    def from_env(cls) -> StaticEduVTokenProvider:
        """Build a fake provider with the default access token."""
        return cls()

    def access_token(self, token_url: str, client_id: str, scope: str) -> str:
        """Record the request and return the configured access token."""
        self.requests.append((token_url, client_id, scope))
        return self.bearer
