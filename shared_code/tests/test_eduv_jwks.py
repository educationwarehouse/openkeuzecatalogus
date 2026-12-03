"""Tests for publishing Edu-V client certificates as a JSON Web Key Set."""

import base64
import datetime as dt
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.serialization import Encoding
from cryptography.x509.oid import NameOID

from shared_code.services.eduv import load_jwks
from shared_code.services.eduv.jwks import base64url_uint, rsa_thumbprint

type PrivateKey = rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey


def build_certificate(
    subject_key: PrivateKey,
    common_name: str,
    issuer_key: PrivateKey | None = None,
    issuer_name: str | None = None,
) -> x509.Certificate:
    """Build a certificate; without an issuer it is self-signed."""
    now = dt.datetime.now(dt.UTC)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, issuer_name or common_name)])
    return (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(subject_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(now + dt.timedelta(days=1))
        .sign(issuer_key or subject_key, hashes.SHA256())
    )


def write_chain(path: Path, *chain: x509.Certificate) -> None:
    """Write a PEM chain, leaf first."""
    path.write_bytes(b"".join(certificate.public_bytes(Encoding.PEM) for certificate in chain))


def rsa_key() -> rsa.RSAPrivateKey:
    """Generate a small RSA key; strength is irrelevant for these tests."""
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def test_rsa_thumbprint_matches_rfc7638_example() -> None:
    """The `kid` must follow RFC 7638, verified against the RFC's own example key."""
    n = (
        "0vx7agoebGcQSuuPiLJXZptN9nndrQmbXEps2aiAFbWhM78LhWx4cbbfAAtVT86zwu1RK7aPFFxuhDR1L6tSoc_BJECPebWKRXjBZCiFV4n3"
        "oknjhMstn64tZ_2W-5JsGY4Hc5n9yBXArwl93lqt7_RN5w6Cf0h4QyQ5v-65YGjQR0_FDW2QvzqY368QQMicAtaSqzs8KJZgnYb9c7d0zgdA"
        "ZHzu6qMQvRL5hajrn1n91CbOpbISD08qNLyrdkt-bFTWhAI4vMQFh6WeZu0fM4lFd2NcRwr3XPksINHaQ-G_xBniIqbw0Ls1jF44-csFCur-"
        "kEgU8awapJzKnqDKgw"
    )

    assert rsa_thumbprint(n, "AQAB") == "NzbLsXh8uDCcd-6MNwXF4W_7noWXFZAfHkxZsRGC9Xs"


def test_missing_certificate_directory_publishes_empty_key_set(tmp_path: Path) -> None:
    """Before any certificate is installed the endpoint serves an empty, valid key set."""
    assert load_jwks(tmp_path / "missing", allow_self_signed=True) == {"keys": []}


def test_ca_issued_chain_is_published_with_its_public_key_and_chain(tmp_path: Path) -> None:
    """The leaf's RSA key is published, with the full chain in `x5c` and the leaf fingerprint."""
    ca_key = rsa_key()
    client_key = rsa_key()
    ca = build_certificate(ca_key, "Test CA")
    client = build_certificate(client_key, "Education Warehouse", issuer_key=ca_key, issuer_name="Test CA")
    write_chain(tmp_path / "client.crt", client, ca)

    [jwk] = load_jwks(tmp_path, allow_self_signed=False)["keys"]

    numbers = client_key.public_key().public_numbers()
    assert jwk["kty"] == "RSA"
    assert jwk["use"] == "sig"
    assert jwk["alg"] == "RS256"
    assert jwk["n"] == base64url_uint(numbers.n)
    assert jwk["e"] == "AQAB"
    assert jwk["kid"] == rsa_thumbprint(jwk["n"], jwk["e"])
    assert [base64.b64decode(entry) for entry in jwk["x5c"]] == [
        client.public_bytes(Encoding.DER),
        ca.public_bytes(Encoding.DER),
    ]
    assert jwk["x5t#S256"] == base64.urlsafe_b64encode(client.fingerprint(hashes.SHA256())).rstrip(b"=").decode()


def test_self_signed_placeholder_is_only_published_when_allowed(tmp_path: Path) -> None:
    """ONT/TEST publish the placeholder; PRD skips it but still publishes CA-issued certificates."""
    ca_key = rsa_key()
    write_chain(tmp_path / "placeholder.crt", build_certificate(rsa_key(), "Edu-V placeholder"))
    write_chain(
        tmp_path / "client.crt",
        build_certificate(rsa_key(), "Education Warehouse", issuer_key=ca_key, issuer_name="Test CA"),
    )

    assert len(load_jwks(tmp_path, allow_self_signed=True)["keys"]) == 2
    [production_jwk] = load_jwks(tmp_path, allow_self_signed=False)["keys"]
    assert len(production_jwk["x5c"]) == 1


def test_non_rsa_certificate_is_rejected(tmp_path: Path) -> None:
    """Edu-V client certificates must hold an RSA key; anything else is a configuration error."""
    write_chain(tmp_path / "client.crt", build_certificate(ec.generate_private_key(ec.SECP256R1()), "EC client"))

    with pytest.raises(TypeError, match="RSA"):
        load_jwks(tmp_path, allow_self_signed=True)
