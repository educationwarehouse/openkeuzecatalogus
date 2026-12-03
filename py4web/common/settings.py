"""Environment-backed settings shared by the py4web app."""

import dataclasses as dc
import datetime as dt
import os
from pathlib import Path

from py4web.core import required_folder

from shared_code.util.env import bool_from_env
from shared_code.util.env.site_access import SiteAccess
from shared_code.util.env.state_of_development import StateOfDevelopment

PACKAGE_FOLDER = os.path.dirname(__file__)

DB_FOLDER = required_folder(PACKAGE_FOLDER, "databases")
DB_URI = os.environ["POSTGRES_URI"]
DB_POOL_SIZE = 1
DB_MIGRATE = False
DB_FAKE_MIGRATE = False

SESSION_SECRET = os.environ["PY4WEB_SESSION_SECRET"]
SESSION_IDLE_SECONDS = int(os.getenv("SESSION_IDLE_SECONDS", str(int(dt.timedelta(days=7).total_seconds()))))
SESSION_ABSOLUTE_SECONDS = int(os.getenv("SESSION_ABSOLUTE_SECONDS", str(int(dt.timedelta(days=30).total_seconds()))))
SIGNED_URL_SECONDS = int(os.getenv("SIGNED_URL_SECONDS", str(int(dt.timedelta(days=7).total_seconds()))))

BYTES_PER_MIB = 1024 * 1024
UPLOAD_MAX_BYTES = int(os.getenv("UPLOAD_MAX_BYTES", str(50 * BYTES_PER_MIB)))
UPLOAD_MAX_MIB = UPLOAD_MAX_BYTES / BYTES_PER_MIB
REQUEST_MAX_BYTES = UPLOAD_MAX_BYTES + BYTES_PER_MIB

SHARED_CACHE_DIR = Path("/shared_cache")
RESTART_FLAG = SHARED_CACHE_DIR / "restart.flag"


STATE_OF_DEVELOPMENT = StateOfDevelopment.from_environ(default=StateOfDevelopment.ONT)

AUTO_APPROVE_AND_LOGIN_AFTER_REGISTRATION = (
    STATE_OF_DEVELOPMENT.is_ontwikkel() and os.getenv("AUTO_APPROVE_AND_LOGIN_AFTER_REGISTRATION", "0").strip() == "1"
)

# Acceptance installs are invitation-only, and Entree would let any teacher create an account,
# so Entree login is off there unless `ENTREE_ENABLED=1` turns it back on.
if entree_enabled_value := os.getenv("ENTREE_ENABLED", "").strip():
    ENTREE_ENABLED = entree_enabled_value == "1"
else:
    ENTREE_ENABLED = not STATE_OF_DEVELOPMENT.is_acceptatie()

# the fake provider skips Kennisnet entirely, so it is limited to development and test installs
ENTREE_FAKE = STATE_OF_DEVELOPMENT.is_ontwikkel() and os.getenv("ENTREE_FAKE", "0").strip() == "1"
ENTREE_CLIENT_ENDPOINT = os.getenv("ENTREE_CLIENT_ENDPOINT", "").strip()
ENTREE_CLIENT_ID = os.getenv("ENTREE_CLIENT_ID", "").strip()
ENTREE_CLIENT_SECRET = os.getenv("ENTREE_CLIENT_SECRET", "").strip()

# Read once at startup: these are security boundaries, so changing them needs a restart
# and is never possible from the admin interface.
SITE_ACCESS = SiteAccess.from_environ(STATE_OF_DEVELOPMENT)

APPS_FOLDER = Path(PACKAGE_FOLDER).parent / "apps"
# The public mirror strips the private app, so its absence also disables it.
PRIVATE_APP_ENABLED = bool_from_env("PRIVATE_APP_ENABLED", default=True) and (APPS_FOLDER / "private").is_dir()


@dc.dataclass(frozen=True)
class SiteFeatures:
    """Install-level switches that templates and navigation consult."""

    private_app: bool
    site_access: SiteAccess
    state_of_development: StateOfDevelopment

    @property
    def is_acceptatie(self) -> bool:
        """Should every page show that this is an acceptance install?"""
        return self.state_of_development.is_acceptatie()


SITE_FEATURES = SiteFeatures(
    private_app=PRIVATE_APP_ENABLED,
    site_access=SITE_ACCESS,
    state_of_development=STATE_OF_DEVELOPMENT,
)

EDUV_CERTIFICATE_DIR = Path(os.getenv("EDUV_CERTIFICATE_DIR", "/shared_keys/eduv"))
# ONT/TEST may publish the self-signed placeholder; PRD only publishes CA-issued (PKIoverheid) certificates.
EDUV_ALLOW_SELF_SIGNED_CERTIFICATE = STATE_OF_DEVELOPMENT.is_ontwikkel()

__all__ = [
    "APPS_FOLDER",
    "AUTO_APPROVE_AND_LOGIN_AFTER_REGISTRATION",
    "DB_FAKE_MIGRATE",
    "DB_FOLDER",
    "DB_MIGRATE",
    "DB_POOL_SIZE",
    "DB_URI",
    "EDUV_ALLOW_SELF_SIGNED_CERTIFICATE",
    "EDUV_CERTIFICATE_DIR",
    "ENTREE_CLIENT_ENDPOINT",
    "ENTREE_CLIENT_ID",
    "ENTREE_CLIENT_SECRET",
    "ENTREE_ENABLED",
    "ENTREE_FAKE",
    "PACKAGE_FOLDER",
    "PRIVATE_APP_ENABLED",
    "SESSION_ABSOLUTE_SECONDS",
    "SESSION_IDLE_SECONDS",
    "SESSION_SECRET",
    "SIGNED_URL_SECONDS",
    "SITE_ACCESS",
    "SITE_FEATURES",
    "STATE_OF_DEVELOPMENT",
    "SiteFeatures",
]
