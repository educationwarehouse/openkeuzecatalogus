"""Site-wide login gate for installs that are not public, such as acceptance environments."""

import functools
import typing as t
from urllib.parse import urlsplit

from py4web.core import Fixture

from py4web import URL, request, response
from shared_code.modules.auth.site_access import SiteAccessDecision, decide_site_access
from shared_code.util.env.site_access import SiteAccess

from .. import settings
from ..models.redirects import redirect

if t.TYPE_CHECKING:
    from ..models.backend.auth_cls import AppAuth

# Logging in, registering, verifying, resetting a password, Entree callbacks and the
# no-access page itself must stay reachable for people who are not let in yet.
EXEMPT_PATH_PREFIXES = ("/auth/",)
# An admin impersonating someone without access must still be able to return to their own
# account; the gate would otherwise judge this request by the impersonated user's roles.
EXEMPT_PATHS = frozenset(("/admin/stop_impersonate",))


def _current_path() -> str:
    """Return the page the visitor was on, also for HTMX fragment requests."""
    if current_url := request.headers.get("HX-Current-URL"):
        parts = urlsplit(current_url)
        path = parts.path or "/"
        return f"{path}?{parts.query}" if parts.query else path
    elif query := request.query_string:
        return f"{request.path}?{query}"
    else:
        return request.path


class SiteAccessGate(Fixture):
    """Send visitors to the login or no-access page unless the site access lets them in."""

    def __init__(self, auth: AppAuth, site_access: SiteAccess) -> None:
        """Bind the gate to the shared auth fixture and the configured site access."""
        super().__init__()
        # auth already brings the session, db and flash fixtures along
        self.__prerequisites__ = [auth]
        self.auth = auth
        self.site_access = site_access

    def on_request(self, context: dict[str, t.Any]) -> None:
        """Redirect before the controller runs when the visitor may not see this page."""
        # also covers JSON and HTMX responses, which carry no robots meta tag
        response.headers["X-Robots-Tag"] = "noindex, nofollow"

        if request.path.startswith(EXEMPT_PATH_PREFIXES) or request.path in EXEMPT_PATHS:
            return

        decision = decide_site_access(self.site_access, self.auth.auth_context)
        if decision is SiteAccessDecision.LOGIN:
            return redirect(URL("auth/login", vars={"next": _current_path()}, use_appname=False))
        elif decision is SiteAccessDecision.NO_ACCESS:
            return redirect(URL("auth/error", vars={"type": "no-site-access"}, use_appname=False))


@functools.cache
def _site_access_gate() -> SiteAccessGate:
    from ..models import auth

    return SiteAccessGate(auth, settings.SITE_ACCESS)


def site_access_fixtures() -> tuple[Fixture, ...]:
    """Return the gate for routes on a login-only install, and nothing on a public one.

    A public install adds no fixture at all, so routes that deliberately avoid the session,
    such as anonymous click tracking, keep doing so.
    """
    if settings.SITE_ACCESS.requires_login():
        return (_site_access_gate(),)
    else:
        return ()


__all__ = ["EXEMPT_PATHS", "EXEMPT_PATH_PREFIXES", "SiteAccessGate", "site_access_fixtures"]
