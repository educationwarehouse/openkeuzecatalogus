"""Edu-V machine-to-machine integration services."""

from .contracts import CATALOGUE_SCOPE, EduVTokenError, EduVTokenProvider, require_https
from .fake import StaticEduVTokenProvider
from .jwks import Jwk, Jwks, load_jwks
from .private_key_jwt import PrivateKeyJwtTokenProvider

__all__ = [
    "CATALOGUE_SCOPE",
    "EduVTokenError",
    "EduVTokenProvider",
    "Jwk",
    "Jwks",
    "PrivateKeyJwtTokenProvider",
    "StaticEduVTokenProvider",
    "load_jwks",
    "require_https",
]
