"""Tests for the site-wide access decision on login-only installs."""

import typing as t
import uuid

import pytest
from edwh_auth_rbac import AuthRbac
from typedal import TypeDAL

from shared_code.data_model import AuthUser, Supplier
from shared_code.data_model.constants import ROLE_ACCEPTANCE, ROLE_ADMIN, ROLE_SCHOOL
from shared_code.modules.auth import AuthActor, AuthContext, edwh_rbac_adapter
from shared_code.modules.auth.module import AuthSupportBackend
from shared_code.modules.auth.site_access import SiteAccessDecision, decide_site_access
from shared_code.util.env.site_access import SiteAccess
from shared_code.util.env.state_of_development import StateOfDevelopment

ANONYMOUS = AuthActor(kind="anonymous", id=None)


def _context(db: TypeDAL, rbac: AuthRbac, user: AuthUser | None) -> AuthContext:
    """Build an auth context that resolves memberships recursively through real RBAC rows."""
    actor = AuthActor(kind="user", id=user.gid, email=user.email) if user else ANONYMOUS
    adapter = edwh_rbac_adapter(get_actor=lambda: actor, get_rbac=lambda _ctx: rbac)
    return AuthContext.with_injected(db=db, auth_adapter=adapter)


def test_public_site_lets_everyone_in(db_per_file: TypeDAL, seeded_rbac: AuthRbac) -> None:
    """A public install never asks anyone to log in."""
    assert decide_site_access(SiteAccess.PUBLIC, _context(db_per_file, seeded_rbac, None)) is SiteAccessDecision.ALLOW


@pytest.mark.parametrize("site_access", [SiteAccess.LOGIN, SiteAccess.MEMBERS])
def test_login_only_sites_send_anonymous_visitors_to_login(
    site_access: SiteAccess,
    db_per_file: TypeDAL,
    seeded_rbac: AuthRbac,
) -> None:
    """Without a login, every non-public site redirects to the login page."""
    assert decide_site_access(site_access, _context(db_per_file, seeded_rbac, None)) is SiteAccessDecision.LOGIN


def test_login_site_lets_any_logged_in_user_in(
    db_per_file: TypeDAL,
    seeded_rbac: AuthRbac,
    normal_user: AuthUser,
) -> None:
    """The `login` mode only requires an account."""
    context = _context(db_per_file, seeded_rbac, normal_user)

    assert decide_site_access(SiteAccess.LOGIN, context) is SiteAccessDecision.ALLOW


def test_members_site_turns_away_users_without_membership(
    db_per_file: TypeDAL,
    seeded_rbac: AuthRbac,
    normal_user: AuthUser,
) -> None:
    """Registering or logging in through Entree alone does not open a members-only site."""
    context = _context(db_per_file, seeded_rbac, normal_user)

    assert decide_site_access(SiteAccess.MEMBERS, context) is SiteAccessDecision.NO_ACCESS


def test_members_site_lets_admins_and_acceptance_testers_in(
    db_per_file: TypeDAL,
    seeded_rbac: AuthRbac,
    auth_user_factory: t.Callable[..., AuthUser],
) -> None:
    """Admins and people invited as acceptance testers get in without an organisation."""
    admin = auth_user_factory(prefix="site-admin", roles=[ROLE_ADMIN])
    tester = auth_user_factory(prefix="site-tester", roles=[ROLE_ACCEPTANCE])

    for user in (admin, tester):
        context = _context(db_per_file, seeded_rbac, user)
        assert decide_site_access(SiteAccess.MEMBERS, context) is SiteAccessDecision.ALLOW


def test_members_site_lets_organisation_members_in(
    db_per_file: TypeDAL,
    seeded_rbac: AuthRbac,
    auth_user_factory: t.Callable[..., AuthUser],
) -> None:
    """Membership of an organisation group counts through its inherited organisation role."""
    school = seeded_rbac.add_group("site-access-school@organisation", "School", [ROLE_SCHOOL], allow_existing=True)
    member = auth_user_factory(prefix="site-school-member")
    seeded_rbac.add_membership(member.gid, school["object_id"])
    db_per_file.commit()

    context = _context(db_per_file, seeded_rbac, member)

    assert decide_site_access(SiteAccess.MEMBERS, context) is SiteAccessDecision.ALLOW


def test_members_site_lets_supplier_members_in(
    db_per_file: TypeDAL,
    seeded_rbac: AuthRbac,
    supplier_factory: t.Callable[..., Supplier],
    auth_user_factory: t.Callable[..., AuthUser],
) -> None:
    """Membership of a supplier group counts through its inherited supplier role."""
    supplier = supplier_factory(name="Site Access Supplier", email_domains=["site-access-supplier.example.test"])
    member = auth_user_factory(prefix="site-supplier-member", domain="site-access-supplier.example.test")
    seeded_rbac.add_membership(member.gid, supplier.gid)
    db_per_file.commit()

    context = _context(db_per_file, seeded_rbac, member)

    assert decide_site_access(SiteAccess.MEMBERS, context) is SiteAccessDecision.ALLOW


def test_members_site_lets_teaching_team_members_in(
    db_per_file: TypeDAL,
    seeded_rbac: AuthRbac,
    auth_user_factory: t.Callable[..., AuthUser],
) -> None:
    """Team groups have no parent role, yet people invited only to a team must get in."""
    team_gid = str(uuid.uuid4())
    seeded_rbac.add_group(f"{team_gid}@team", "Vakgroep", [], gid=team_gid, allow_existing=True)
    member = auth_user_factory(prefix="site-team-member", domain="unlinked-team-domain.example.test")
    seeded_rbac.add_membership(member.gid, team_gid)
    db_per_file.commit()

    context = _context(db_per_file, seeded_rbac, member)

    assert decide_site_access(SiteAccess.MEMBERS, context) is SiteAccessDecision.ALLOW


def test_invited_people_may_register_on_a_members_site(seeded_rbac: AuthRbac, db_per_file: TypeDAL) -> None:
    """A pending invitation is an RBAC identity without an account; its email may register."""
    seeded_rbac.add_user(
        email="invited-tester@site-access.example.test",
        firstname="Invited",
        fullname="Invited Tester",
        password="",
        member_of=[],
        gid=str(uuid.uuid4()),
    )
    db_per_file.commit()

    assert AuthSupportBackend.may_join_members_site("Invited-Tester@site-access.example.test")


def test_known_supplier_domains_may_register_on_a_members_site(
    supplier_factory: t.Callable[..., Supplier],
) -> None:
    """Staff of a supplier in this install may register, so their domain membership can let them in."""
    supplier_factory(name="Site Access Domain Supplier", email_domains=["site-access-domain.example.test"])

    assert AuthSupportBackend.may_join_members_site("someone@site-access-domain.example.test")


def test_unknown_people_may_not_register_on_a_members_site(db_per_file: TypeDAL) -> None:
    """Without an invitation or a known domain, registering would only lead to the no-access page."""
    assert not AuthSupportBackend.may_join_members_site("stranger@unknown-site-access.example.test")
    assert not AuthSupportBackend.may_join_members_site("")


def test_service_callers_are_never_gated() -> None:
    """Background jobs and migrations run without a login."""
    context = AuthContext.for_service("site-access")

    try:
        assert decide_site_access(SiteAccess.MEMBERS, context) is SiteAccessDecision.ALLOW
    finally:
        context.db.close()


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        (StateOfDevelopment.ONT, SiteAccess.PUBLIC),
        (StateOfDevelopment.TEST, SiteAccess.PUBLIC),
        (StateOfDevelopment.ACC, SiteAccess.MEMBERS),
        (StateOfDevelopment.PRD, SiteAccess.PUBLIC),
    ],
)
def test_site_access_defaults_follow_the_state_of_development(
    state: StateOfDevelopment,
    expected: SiteAccess,
) -> None:
    """Acceptance installs are members-only unless `SITE_ACCESS` says otherwise."""
    assert SiteAccess.default_for(state) is expected


def test_state_of_development_rejects_the_removed_demo_state() -> None:
    """DEMO was replaced by ACC; an old .env must fail loudly instead of falling back."""
    with pytest.raises(ValueError, match="ONT|TEST|ACC|PRD"):
        StateOfDevelopment.from_key("DEMO")


def test_acceptance_is_production_like() -> None:
    """ACC never gets development shortcuts such as auto-approval or fake Entree."""
    assert StateOfDevelopment.ACC.is_productie()
    assert not StateOfDevelopment.ACC.is_ontwikkel()
