"""Edu-V access tokens via the NL GOV OAuth 2.0 client credentials flow with `private_key_jwt`.

We sign a short-lived client assertion with the private key of our (PKIoverheid) client certificate. The
supplier verifies it against the public key published at our `/.well-known/jwks.json`, using the `kid`
from the assertion header. The `client_id` is assigned by each supplier's authorization server and is
preferably not our OIN; the supplier links it to the OIN in our certificate through its client registration.
"""

import datetime as dt
import os
import secrets
import typing as t
from pathlib import Path

import jwt
import requests
from cryptography import x509

from shared_code.util.time import utcnow

from .contracts import EduVTokenError, EduVTokenProvider, require_https
from .jwks import SIGNING_ALGORITHM, certificate_chain_jwk

CLIENT_ASSERTION_TYPE = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
CLIENT_ASSERTION_LIFETIME = dt.timedelta(minutes=5)
# Renew before expiry so a token never runs out halfway through a paginated import.
TOKEN_RENEWAL_MARGIN = dt.timedelta(minutes=2)
# Edu-V caps access tokens at one hour; assume a short lifetime when a server omits `expires_in`.
DEFAULT_TOKEN_LIFETIME = dt.timedelta(minutes=5)


class CachedToken(t.NamedTuple):
    """Access token with the moment it should no longer be used."""

    access_token: str
    expires_at: dt.datetime


class PrivateKeyJwtTokenProvider(EduVTokenProvider):
    """Request access tokens by signing client assertions with our certificate's private key."""

    def __init__(
        self,
        key_file: Path,
        certificate_file: Path,
        timeout_seconds: float = 30.0,
    ) -> None:
        """Configure our signing key pair; nothing is read until a token is requested."""
        super().__init__()
        self.key_file = key_file
        self.certificate_file = certificate_file
        self.timeout_seconds = timeout_seconds
        self._tokens: dict[tuple[str, str, str], CachedToken] = {}

    @classmethod
    def from_env(cls) -> PrivateKeyJwtTokenProvider:
        """Use the `<EDUV_SIGNING_KEY_NAME>.key/.crt` pair as signing key."""
        certificate_dir = Path(os.getenv("EDUV_CERTIFICATE_DIR", "/shared_keys/eduv"))
        key_name = os.getenv("EDUV_SIGNING_KEY_NAME", "placeholder")
        return cls(
            key_file=certificate_dir / f"{key_name}.key",
            certificate_file=certificate_dir / f"{key_name}.crt",
        )

    def access_token(self, token_url: str, client_id: str, scope: str) -> str:
        """Return a cached token while it is still valid, otherwise request a new one."""
        cache_key = (token_url, client_id, scope)
        cached = self._tokens.get(cache_key)
        if cached and cached.expires_at > utcnow():
            return cached.access_token

        token = self._request_token(token_url, client_id, scope)
        self._tokens[cache_key] = token
        return token.access_token

    def client_assertion(self, audience: str, client_id: str) -> str:
        """Sign a one-time client assertion for the authorization server at `audience`."""
        if not client_id:
            raise EduVTokenError(f"No Edu-V client id is configured for the authorization server at {audience}")

        certificate_chain = x509.load_pem_x509_certificates(self.certificate_file.read_bytes())
        now = utcnow()
        return jwt.encode(
            {
                "iss": client_id,
                "sub": client_id,
                "aud": audience,
                "iat": now,
                "exp": now + CLIENT_ASSERTION_LIFETIME,
                # NL GOV profile: at least 128 bits of entropy (a UUIDv4 only has 122)
                "jti": secrets.token_urlsafe(32),
            },
            self.key_file.read_bytes(),
            algorithm=SIGNING_ALGORITHM,
            headers={"kid": certificate_chain_jwk(certificate_chain)["kid"]},
        )

    def _request_token(self, token_url: str, client_id: str, scope: str) -> CachedToken:
        require_https(token_url, "Edu-V token URL")
        client_assertion = self.client_assertion(token_url, client_id)

        response = requests.post(
            token_url,
            data={
                "grant_type": "client_credentials",
                # redundant with the assertion's `iss`, but some servers select the registered client by it
                "client_id": client_id,
                "scope": scope,
                "client_assertion_type": CLIENT_ASSERTION_TYPE,
                "client_assertion": client_assertion,
            },
            headers={"Accept": "application/json"},
            timeout=self.timeout_seconds,
        )
        if not response.ok:
            # the body holds the OAuth error (e.g. `invalid_client`), which is what tells us what to fix
            raise EduVTokenError(f"Token request to {token_url} failed ({response.status_code}): {response.text[:500]}")

        payload = response.json()
        access_token = payload.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            raise EduVTokenError(f"Token response from {token_url} contains no access_token")

        expires_in = payload.get("expires_in")
        lifetime = dt.timedelta(seconds=expires_in) if isinstance(expires_in, int) else DEFAULT_TOKEN_LIFETIME
        return CachedToken(access_token, utcnow() + lifetime - TOKEN_RENEWAL_MARGIN)
