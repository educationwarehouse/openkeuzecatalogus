"""Tests for feature flags stored as catalogue settings."""

import typing as t

import pytest
from typedal import TypeDAL

from shared_code.data_model import AuthUser, CatalogusSetting
from shared_code.modules.auth import AuthAdapter
from shared_code.modules.features import FEATURE_FLAGS, FEATURE_KEY_PREFIX, FeatureFlag, Features, UnknownFeatureError

FLAG_NAME = "pytest.example"


@pytest.fixture()
def registered_flag(db_per_file: TypeDAL) -> t.Iterator[FeatureFlag]:
    """Register one flag for the duration of a test and remove its stored value afterwards."""
    flag = FeatureFlag(FLAG_NAME, "Voorbeeldfunctie", default=False)
    FEATURE_FLAGS[FLAG_NAME] = flag

    yield flag

    del FEATURE_FLAGS[FLAG_NAME]
    CatalogusSetting.where(CatalogusSetting.key == f"{FEATURE_KEY_PREFIX}{FLAG_NAME}").delete()
    db_per_file.commit()
    Features.invalidate_cache()


def _features(db: TypeDAL, adapter: AuthAdapter) -> Features:
    return Features.with_injected(db=db, auth_adapter=adapter)


def test_flag_uses_its_default_until_switched(db_per_file: TypeDAL, registered_flag: FeatureFlag) -> None:
    """A flag nobody switched behaves as its registered default."""
    features = _features(db_per_file, AuthAdapter.for_service("pytest.features"))

    assert features.is_enabled(FLAG_NAME) is registered_flag.default


def test_service_can_switch_a_flag(db_per_file: TypeDAL, registered_flag: FeatureFlag) -> None:
    """Switching a flag persists it, and the states list reflects the new value."""
    features = _features(db_per_file, AuthAdapter.for_service("pytest.features"))

    features.set_enabled(FLAG_NAME, enabled=True)
    db_per_file.commit()

    assert features.is_enabled(FLAG_NAME)
    assert {"name": FLAG_NAME, "description": "Voorbeeldfunctie", "default": False, "enabled": True} in (
        features.states()
    )


def test_flag_reads_come_from_the_cache_until_a_switch(db_per_file: TypeDAL, registered_flag: FeatureFlag) -> None:
    """Reads stay in memory; only switching a flag (which touches the shared flag file) reloads them."""
    features = _features(db_per_file, AuthAdapter.for_service("pytest.features"))
    features.set_enabled(FLAG_NAME, enabled=False)
    db_per_file.commit()
    assert not features.is_enabled(FLAG_NAME)

    # a change that bypasses `set_enabled` is not seen yet, because nothing invalidated the cache
    CatalogusSetting.where(CatalogusSetting.key == f"{FEATURE_KEY_PREFIX}{FLAG_NAME}").update(value=True)
    db_per_file.commit()
    assert not features.is_enabled(FLAG_NAME)

    Features.invalidate_cache()
    assert features.is_enabled(FLAG_NAME)


def test_normal_users_cannot_switch_flags(
    db_per_file: TypeDAL,
    registered_flag: FeatureFlag,
    normal_user: AuthUser,
    auth_adapter_factory: t.Callable[..., AuthAdapter],
) -> None:
    """Only admins and services change install behaviour."""
    features = _features(db_per_file, auth_adapter_factory(normal_user))

    with pytest.raises(PermissionError):
        features.set_enabled(FLAG_NAME, enabled=True)


def test_unknown_flags_fail_loudly(db_per_file: TypeDAL) -> None:
    """A misspelled flag must not silently read as switched off."""
    features = _features(db_per_file, AuthAdapter.for_service("pytest.features"))

    with pytest.raises(UnknownFeatureError):
        features.is_enabled("pytest.does-not-exist")
