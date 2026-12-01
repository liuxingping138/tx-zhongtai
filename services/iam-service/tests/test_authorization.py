from __future__ import annotations

import uuid

import pytest

from app.domain.authorization import (
    CAP_EXPORT,
    CAP_MANAGE,
    GRANTABLE_LEVELS,
    AuthzDecision,
    evaluate_authorization,
    level_from_bits,
    level_satisfies,
    levels_dominated,
    max_level,
    remaining_loginable_superadmins,
)
from app.domain.enums import UserStatus


def test_merge_none_plus_read_is_read() -> None:
    assert max_level([None, "READ"]) == "READ"


def test_merge_read_plus_full_is_full() -> None:
    assert max_level(["READ", "FULL"]) == "FULL"


def test_disabled_role_equivalent_to_missing_grant() -> None:
    assert max_level([]) is None
    assert max_level(["NONE", None]) is None


def test_unpublished_and_unknown_denied() -> None:
    assert (
        evaluate_authorization(
            account_active=True,
            resource_published=False,
            action_required_level="READ",
            effective_level="FULL",
        )
        == AuthzDecision.DENY_UNPUBLISHED
    )
    assert (
        evaluate_authorization(
            account_active=True,
            resource_published=False,
            action_required_level=None,
            effective_level="FULL",
        )
        == AuthzDecision.DENY_UNPUBLISHED
    )
    assert (
        evaluate_authorization(
            account_active=True,
            resource_published=None,
            action_required_level="READ",
            effective_level="FULL",
        )
        == AuthzDecision.DENY_UNKNOWN
    )
    assert (
        evaluate_authorization(
            account_active=True,
            resource_published=True,
            action_required_level=None,
            effective_level="FULL",
        )
        == AuthzDecision.DENY_UNKNOWN
    )


def test_read_cannot_satisfy_full() -> None:
    assert (
        evaluate_authorization(
            account_active=True,
            resource_published=True,
            action_required_level="FULL",
            effective_level="READ",
        )
        == AuthzDecision.DENY_LEVEL
    )


def test_full_allows_read_action() -> None:
    assert (
        evaluate_authorization(
            account_active=True,
            resource_published=True,
            action_required_level="READ",
            effective_level="FULL",
        )
        == AuthzDecision.ALLOW
    )


def test_last_superadmin_cannot_be_removed() -> None:
    only = uuid.uuid4()
    other = uuid.uuid4()
    records = [(only, UserStatus.ACTIVE), (other, UserStatus.DISABLED)]
    assert remaining_loginable_superadmins(records, target_id=only, target_new_status=UserStatus.DISABLED) == 0
    assert remaining_loginable_superadmins(records, target_id=only, remove_role=True) == 0
    assert remaining_loginable_superadmins(records, target_id=other, target_new_status=UserStatus.DISABLED) == 1


@pytest.mark.parametrize(
    ("effective", "required", "allowed"),
    [
        ("READ", "READ", True),
        ("READ", "EXPORT", False),  # 只读不能导出：能看不等于能把整表带走
        ("EXPORT", "READ", True),
        ("EXPORT", "EXPORT", True),
        ("EXPORT", "MANAGE", False),  # 能导出不等于能改
        ("FULL", "EXPORT", True),
    ],
)
def test_export_is_its_own_tier_between_read_and_full(effective: str, required: str, allowed: bool) -> None:
    decision = evaluate_authorization(
        account_active=True, resource_published=True, action_required_level=required, effective_level=effective
    )
    assert (decision == AuthzDecision.ALLOW) is allowed


def test_max_level_ranks_export_between_read_and_full() -> None:
    assert max_level(["READ", "EXPORT"]) == "EXPORT"
    assert max_level(["EXPORT", "FULL"]) == "FULL"


def test_every_export_action_requires_export_tier() -> None:
    from app.domain.catalog import ACTION_SPECS

    exports = [spec for spec in ACTION_SPECS if spec.action_code == "export"]
    assert exports
    assert all(spec.required_level == "EXPORT" for spec in exports)


@pytest.mark.parametrize(
    ("effective", "required", "allowed"),
    [
        ("MANAGE", "READ", True),
        ("MANAGE", "MANAGE", True),
        ("MANAGE", "EXPORT", False),  # 能管理不等于能把整表带走
        ("EXPORT", "MANAGE", False),  # 能导出不等于能改
        ("FULL", "MANAGE", True),  # 存量 FULL 授权仍能做全部写操作，没有人掉权
        ("FULL", "EXPORT", True),
        ("READ", "MANAGE", False),
        (None, "READ", False),
        ("FULL", "BOGUS", False),  # 未知的所需档位一律不放行
    ],
)
def test_export_and_manage_are_independent_capabilities(effective: str | None, required: str, allowed: bool) -> None:
    assert level_satisfies(effective, required) is allowed


def test_merging_export_and_manage_from_two_roles_gives_full() -> None:
    assert max_level(["EXPORT", "MANAGE"]) == "FULL"
    assert max_level(["READ", "MANAGE"]) == "MANAGE"
    assert max_level(["MANAGE", None, "NONE"]) == "MANAGE"
    assert max_level(["FULL", "MANAGE"]) == "FULL"


def test_level_from_bits_always_includes_read() -> None:
    assert level_from_bits(0) is None
    assert level_from_bits(CAP_EXPORT) == "EXPORT"
    assert level_from_bits(CAP_MANAGE) == "MANAGE"
    assert level_from_bits(CAP_EXPORT | CAP_MANAGE) == "FULL"


def test_dominance_compares_each_capability_not_a_rank() -> None:
    """只能导出的人管不了能管理的人，反过来也一样；FULL 两样都盖住。"""

    assert not levels_dominated({"policy.sources": "EXPORT"}, {"policy.sources": "MANAGE"})
    assert not levels_dominated({"policy.sources": "MANAGE"}, {"policy.sources": "EXPORT"})
    assert levels_dominated({"policy.sources": "FULL"}, {"policy.sources": "MANAGE"})
    assert levels_dominated({"policy.sources": "MANAGE"}, {"policy.sources": "READ"})
    assert not levels_dominated({}, {"policy.sources": "READ"})


def test_grantable_levels_include_manage() -> None:
    assert {"READ", "EXPORT", "MANAGE", "FULL"} == GRANTABLE_LEVELS
