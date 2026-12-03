"""Configuration shared by Kennisnet catalogue integrations."""

import os

from yayarl import URL

PRODUCTION_KENNISNET_CATALOGUE_BASE_URL = "https://catalogus.edu-v.kennisnet.nl"

# docker compose passes an empty value when nothing is configured, which also means production
KENNISNET_CATALOGUE_BASE_URL = URL(
    (os.environ.get("KENNISNET_CATALOGUE_BASE_URL", "").strip() or PRODUCTION_KENNISNET_CATALOGUE_BASE_URL).rstrip("/")
)

__all__ = [
    "KENNISNET_CATALOGUE_BASE_URL",
    "PRODUCTION_KENNISNET_CATALOGUE_BASE_URL",
]
