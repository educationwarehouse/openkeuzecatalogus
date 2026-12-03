"""Publish Edu-V client certificates as a JSON Web Key Set (RFC 7517).

Edu-V suppliers verify our `private_key_jwt` client assertions with the public keys published at our
`jwks_uri`. Every `*.crt` file in the certificate directory holds one PEM chain: the client certificate
first, followed by its intermediates. Several files may coexist, so a renewed certificate can be published
next to the old one during rotation.
"""

import base64
import hashlib
import json
import typing as t
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding

# The NL GOV OAuth profile and Edu-V suppliers (e.g. JoJoschool) use RS256 for `private_key_jwt`.
SIGNING_ALGORITHM = "RS256"

# Functional syntax instead of a `class`: the key `x5t#S256` is not a valid Python identifier.
Jwk = t.TypedDict(
    "Jwk",
    {
        "kty": str,
        "use": str,
        "alg": str,
        "kid": str,
        "n": str,
        "e": str,
        "x5c": list[str],
        "x5t#S256": str,
    },
)


class Jwks(t.TypedDict):
    """JSON Web Key Set document served at `/.well-known/jwks.json`."""

    keys: list[Jwk]


def base64url(data: bytes) -> str:
    """Encode bytes as unpadded base64url, as required for JOSE values."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def base64url_uint(value: int) -> str:
    """Encode a positive integer as unpadded base64url of its big-endian bytes."""
    return base64url(value.to_bytes((value.bit_length() + 7) // 8, "big"))


def rsa_thumbprint(n: str, e: str) -> str:
    """Compute the RFC 7638 JWK thumbprint of an RSA key, used as its stable `kid`."""
    canonical = json.dumps({"e": e, "kty": "RSA", "n": n}, separators=(",", ":"), sort_keys=True)
    return base64url(hashlib.sha256(canonical.encode("ascii")).digest())


def is_self_signed(certificate: x509.Certificate) -> bool:
    """Return whether a certificate is its own issuer, like the ONT/TEST placeholder."""
    return certificate.issuer == certificate.subject


def certificate_chain_jwk(chain: list[x509.Certificate]) -> Jwk:
    """Describe the leaf certificate's RSA public key, with the full chain in `x5c`."""
    leaf = chain[0]
    public_key = leaf.public_key()
    if not isinstance(public_key, rsa.RSAPublicKey):
        raise TypeError(f"Edu-V client certificate must hold an RSA key, got {type(public_key).__name__}")

    numbers = public_key.public_numbers()
    n = base64url_uint(numbers.n)
    e = base64url_uint(numbers.e)
    return {
        "kty": "RSA",
        "use": "sig",
        "alg": SIGNING_ALGORITHM,
        "kid": rsa_thumbprint(n, e),
        "n": n,
        "e": e,
        "x5c": [base64.b64encode(certificate.public_bytes(Encoding.DER)).decode("ascii") for certificate in chain],
        "x5t#S256": base64url(hashlib.sha256(leaf.public_bytes(Encoding.DER)).digest()),
    }


def load_jwks(certificate_dir: Path, allow_self_signed: bool) -> Jwks:
    """Build the key set from every certificate chain in `certificate_dir`.

    Self-signed placeholder certificates are only published when `allow_self_signed` is set (ONT/TEST),
    so a leftover placeholder can never end up in the production key set.
    """
    keys: list[Jwk] = []
    for path in sorted(certificate_dir.glob("*.crt")):
        chain = x509.load_pem_x509_certificates(path.read_bytes())
        if is_self_signed(chain[0]) and not allow_self_signed:
            continue
        # todo: check the PKIoverheid certificate carries our OIN in Subject.serialNumber (placeholder has none)
        keys.append(certificate_chain_jwk(chain))
    return {"keys": keys}
