"""Tests for requesting Edu-V access tokens with a `private_key_jwt` client assertion."""

import json
import typing as t
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs

import jwt
import pytest
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

from shared_code.services.eduv import EduVTokenError, PrivateKeyJwtTokenProvider, load_jwks, require_https
from shared_code.services.eduv.private_key_jwt import CLIENT_ASSERTION_TYPE
from shared_code.tests.test_eduv_jwks import build_certificate, rsa_key, write_chain

CLIENT_ID = "eduv-openkeuzecatalogus"


class TokenHandler(BaseHTTPRequestHandler):
    """Act as a supplier's authorization server: verify the assertion against our JWKS, then issue a token."""

    def do_POST(self) -> None:
        """Validate the client credentials request and answer like an OAuth token endpoint."""
        server = t.cast(FakeAuthorizationServer, self.server)
        form = {
            key: values[0]
            for key, values in parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode()).items()
        }
        server.requests.append(form)

        if server.reject:
            self._reply(401, {"error": "invalid_client", "error_description": "unknown client"})
            return

        assertion = form["client_assertion"]
        jwks = load_jwks(server.certificate_dir, allow_self_signed=True)
        [jwk] = [key for key in jwks["keys"] if key["kid"] == jwt.get_unverified_header(assertion)["kid"]]
        server.claims.append(
            jwt.decode(assertion, jwt.PyJWK(dict(jwk)).key, algorithms=["RS256"], audience=server.token_url)
        )
        self._reply(
            200,
            {"access_token": f"token-{len(server.requests)}", "token_type": "Bearer", "expires_in": server.expires_in},
        )

    def _reply(self, status: int, payload: dict[str, t.Any]) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        """Keep test output quiet."""
        return


class FakeAuthorizationServer(ThreadingHTTPServer):
    """Token endpoint that trusts the certificates in `certificate_dir`, like a supplier trusts our JWKS."""

    def __init__(self, certificate_dir: Path, expires_in: int = 3600, reject: bool = False) -> None:
        """Start listening on a free local port."""
        super().__init__(("127.0.0.1", 0), TokenHandler)
        self.certificate_dir = certificate_dir
        self.expires_in = expires_in
        self.reject = reject
        self.requests: list[dict[str, str]] = []
        self.claims: list[dict[str, t.Any]] = []

    @property
    def token_url(self) -> str:
        """Return the URL of the token endpoint."""
        host, port = self.server_address[0], self.server_address[1]
        return f"http://{host}:{port}/oauth2/token"


@contextmanager
def serve_authorization_server(certificate_dir: Path, **options: t.Any) -> Generator[FakeAuthorizationServer]:
    """Run a fake authorization server for the duration of a test."""
    server = FakeAuthorizationServer(certificate_dir, **options)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@pytest.fixture
def provider(tmp_path: Path) -> PrivateKeyJwtTokenProvider:
    """Token provider with a self-signed key pair, laid out like `/shared_keys/eduv`."""
    key = rsa_key()
    write_chain(tmp_path / "placeholder.crt", build_certificate(key, "Edu-V placeholder"))
    (tmp_path / "placeholder.key").write_bytes(key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    return PrivateKeyJwtTokenProvider(
        key_file=tmp_path / "placeholder.key",
        certificate_file=tmp_path / "placeholder.crt",
    )


def test_client_assertion_verifies_against_our_jwks_and_yields_a_token(
    provider: PrivateKeyJwtTokenProvider, tmp_path: Path
) -> None:
    """The supplier can verify our signed assertion with our published JWKS and issues a token."""
    with serve_authorization_server(tmp_path) as server:
        token = provider.access_token(server.token_url, CLIENT_ID, "eduv.catalogue")

    assert token == "token-1"
    [form] = server.requests
    assert form["grant_type"] == "client_credentials"
    assert form["client_id"] == CLIENT_ID
    assert form["scope"] == "eduv.catalogue"
    assert form["client_assertion_type"] == CLIENT_ASSERTION_TYPE
    [claims] = server.claims
    assert claims["iss"] == claims["sub"] == CLIENT_ID
    assert claims["aud"] == server.token_url
    assert claims["exp"] > claims["iat"]
    # NL GOV profile: jti needs at least 128 bits of entropy, i.e. 22+ base64url characters
    assert len(claims["jti"]) >= 22


def test_token_is_reused_until_it_nearly_expires(provider: PrivateKeyJwtTokenProvider, tmp_path: Path) -> None:
    """A valid token is cached; one inside the renewal margin is requested again."""
    with serve_authorization_server(tmp_path) as server:
        first = provider.access_token(server.token_url, CLIENT_ID, "eduv.catalogue")
        second = provider.access_token(server.token_url, CLIENT_ID, "eduv.catalogue")

    assert first == second == "token-1"
    assert len(server.requests) == 1

    with serve_authorization_server(tmp_path, expires_in=60) as short_lived_server:
        provider.access_token(short_lived_server.token_url, CLIENT_ID, "eduv.catalogue")
        provider.access_token(short_lived_server.token_url, CLIENT_ID, "eduv.catalogue")

    assert len(short_lived_server.requests) == 2


def test_rejected_token_request_reports_the_oauth_error(provider: PrivateKeyJwtTokenProvider, tmp_path: Path) -> None:
    """The authorization server's error body is surfaced, since it tells us what to fix."""
    with (
        serve_authorization_server(tmp_path, reject=True) as server,
        pytest.raises(EduVTokenError, match="invalid_client"),
    ):
        provider.access_token(server.token_url, CLIENT_ID, "eduv.catalogue")


def test_missing_client_id_fails_before_contacting_the_supplier(
    provider: PrivateKeyJwtTokenProvider, tmp_path: Path
) -> None:
    """Without the client id the supplier registered for us no assertion can be built, so nothing is sent."""
    with serve_authorization_server(tmp_path) as server, pytest.raises(EduVTokenError, match="client id"):
        provider.access_token(server.token_url, "", "eduv.catalogue")

    assert server.requests == []


def test_plain_http_token_url_is_refused_before_signing(provider: PrivateKeyJwtTokenProvider) -> None:
    """The client assertion must never travel unencrypted to a remote authorization server."""
    with pytest.raises(EduVTokenError, match="must use https"):
        provider.access_token("http://supplier.test/oauth2/token", CLIENT_ID, "eduv.catalogue")


@pytest.mark.parametrize(
    "url",
    [
        "https://supplier.test/oauth2/token",
        "http://127.0.0.1:8000/oauth2/token",
        "http://localhost/oauth2/token",
        "http://[::1]:8000/oauth2/token",
    ],
)
def test_require_https_accepts_https_and_loopback_http(url: str) -> None:
    """HTTPS is always fine; plain HTTP only when the traffic stays on this machine."""
    require_https(url, "Edu-V token URL")


@pytest.mark.parametrize(
    "url",
    ["http://supplier.test/oauth2/token", "http://127.0.0.1.supplier.test/token", "ftp://supplier.test/token", ""],
)
def test_require_https_refuses_other_urls(url: str) -> None:
    """Anything that could send credentials unencrypted over the network is refused."""
    with pytest.raises(EduVTokenError, match="must use https"):
        require_https(url, "Edu-V token URL")


def test_tokens_are_cached_per_client_id(provider: PrivateKeyJwtTokenProvider, tmp_path: Path) -> None:
    """Each supplier registers its own client id, so a token for one client is never reused for another."""
    with serve_authorization_server(tmp_path) as server:
        first = provider.access_token(server.token_url, CLIENT_ID, "eduv.catalogue")
        second = provider.access_token(server.token_url, "other-client", "eduv.catalogue")

    assert first != second
    assert [form["client_id"] for form in server.requests] == [CLIENT_ID, "other-client"]
    assert [claims["iss"] for claims in server.claims] == [CLIENT_ID, "other-client"]
