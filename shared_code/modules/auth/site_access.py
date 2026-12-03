"""Decide whether the current actor may see a site that is not public."""

import enum

from shared_code.data_model.constants import ROLE_ACCEPTANCE, ROLE_ADMIN, ROLE_ORGANISATION, ROLE_SUPPLIER
from shared_code.util.env.site_access import SiteAccess

from .contract import AuthContext

# Organisation and supplier groups inherit these roles, so any membership of an organisation
# or supplier in this install's database counts. Acceptance installs only hold the
# organisations and suppliers that belong there.
SITE_MEMBER_ROLES = frozenset({ROLE_ACCEPTANCE, ROLE_ADMIN, ROLE_ORGANISATION, ROLE_SUPPLIER})

# Teaching-team groups (`{gid}@team`) have no parent group, so they inherit none of the roles
# above. People invited only to a team still belong to this install, so any team group counts.
TEAM_GROUP_SUFFIX = "@team"


class SiteAccessDecision(enum.StrEnum):
    """Outcome of the site-wide access check."""

    ALLOW = "allow"
    LOGIN = "login"
    NO_ACCESS = "no-access"


def is_site_member(auth: AuthContext) -> bool:
    """Is the actor an admin, an acceptance tester, or a member of any organisation, supplier or team?"""
    # One recursive lookup instead of a membership query per role.
    roles = set(auth.roles)

    return bool(SITE_MEMBER_ROLES & roles) or any(role.endswith(TEAM_GROUP_SUFFIX) for role in roles)


def decide_site_access(site_access: SiteAccess, auth: AuthContext) -> SiteAccessDecision:
    """Decide whether the actor may see a page under the configured site access."""
    if site_access is SiteAccess.PUBLIC or auth.is_service():
        return SiteAccessDecision.ALLOW
    elif not auth.is_user():
        return SiteAccessDecision.LOGIN
    elif site_access is SiteAccess.LOGIN or is_site_member(auth):
        return SiteAccessDecision.ALLOW
    else:
        return SiteAccessDecision.NO_ACCESS


__all__ = ["SITE_MEMBER_ROLES", "TEAM_GROUP_SUFFIX", "SiteAccessDecision", "decide_site_access", "is_site_member"]
