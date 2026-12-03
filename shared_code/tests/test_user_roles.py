"""Tests for the roles admins may grant to users directly."""

import typing as t

from edwh_auth_rbac import AuthRbac

from shared_code.data_model import AuthUser
from shared_code.data_model.constants import ROLE_ACCEPTANCE, ROLE_ADMIN, ROLE_SCHOOL, ROLE_SUPPLIER, ROLE_USER
from shared_code.modules.auth.user_memberships import all_user_roles, direct_user_roles, grantable_roles


def test_only_admin_and_acceptance_roles_are_grantable(seeded_rbac: AuthRbac) -> None:
    """Organisation and supplier roles come from memberships, so they are not offered."""
    emails = [role["email"] for role in grantable_roles()]

    assert emails == [ROLE_ADMIN, ROLE_ACCEPTANCE]
    assert ROLE_SUPPLIER not in emails


def test_direct_user_roles_lists_granted_roles_only(
    seeded_rbac: AuthRbac,
    auth_user_factory: t.Callable[..., AuthUser],
) -> None:
    """A user sees the grantable roles they hold directly, not unrelated memberships."""
    tester = auth_user_factory(prefix="roles-tester", roles=[ROLE_ACCEPTANCE, ROLE_SUPPLIER])
    nobody = auth_user_factory(prefix="roles-nobody")

    assert [role["email"] for role in direct_user_roles(tester.gid)] == [ROLE_ACCEPTANCE]
    assert direct_user_roles(nobody.gid) == []


def test_all_user_roles_includes_roles_inherited_through_groups(
    seeded_rbac: AuthRbac,
    auth_user_factory: t.Callable[..., AuthUser],
) -> None:
    """A school member holds the school group directly and the school role through it."""
    school = seeded_rbac.add_group("user-roles-school@organisation", "School", [ROLE_SCHOOL], allow_existing=True)
    member = auth_user_factory(prefix="roles-school-member", roles=[school["object_id"]])

    roles = {role["email"]: role for role in all_user_roles(member.gid)}

    assert roles["user-roles-school@organisation"]["direct"]
    assert not roles[ROLE_SCHOOL]["direct"]
    assert roles[ROLE_SCHOOL]["via"] == "School"
    assert ROLE_USER not in roles


def test_all_user_roles_lists_a_group_reached_along_several_paths_once(
    seeded_rbac: AuthRbac,
    auth_user_factory: t.Callable[..., AuthUser],
) -> None:
    """Two schools and a direct grant all lead to the school role, which must appear only once."""
    first = seeded_rbac.add_group("user-roles-first@organisation", "Eerste", [ROLE_SCHOOL], allow_existing=True)
    second = seeded_rbac.add_group("user-roles-second@organisation", "Tweede", [ROLE_SCHOOL], allow_existing=True)
    member = auth_user_factory(
        prefix="roles-multi-path",
        roles=[first["object_id"], second["object_id"], ROLE_SCHOOL],
    )

    roles = all_user_roles(member.gid)
    gids = [role["gid"] for role in roles]

    assert len(gids) == len(set(gids))
    assert [role["direct"] for role in roles if role["email"] == ROLE_SCHOOL] == [True]
