"""Shared UI constants.

Kept dependency-free on purpose: both the fixture chain and the grid helpers import
from here, and neither may pull in `common.models` (which initialises the database).
"""

BUTTON_CLASS = "btn btn-sm btn-secondary"

# Fixed external links in templates, counted by name through the `/c/<gid>` redirect.
SITE_LINKS: dict[str, str] = {
    "nav.over_sivon": "https://sivon.nl/over-ons/",
    "home.newsletter_signup": (
        "https://c.spotler.com/ct/m2/k1/"
        "hMIpYCGTXNR09YKGlKKl0L2HCqdfdaufNqPFLV4CNM5SCWLqqUfBUJx6VokRoGRRYNg2leDfdIsClYajuUWi0O0Nu3eqkxoRfQ52tBhVW_M/"
        "XeiKWMRxg3VfisB"
    ),
}

__all__ = ["BUTTON_CLASS", "SITE_LINKS"]
