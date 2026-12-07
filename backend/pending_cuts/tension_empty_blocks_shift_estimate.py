"""裁切：张力仪空读禁用班末估算顶替"""

from __future__ import annotations

from typing import Any

RULE_LABEL = "张力仪空读禁用班末估算顶替"


def check(context: dict[str, Any] | None = None) -> dict[str, Any]:
    """空读必须拒绝，且班次摘要要为该行标红，不得估算顶替。"""
    ctx = context or {}
    return {
        "status": "block",
        "rule": RULE_LABEL,
        "module": "tension_empty_blocks_shift_estimate",
        "reason": "张力仪空读不得用班末估算顶替",
        "context": ctx,
    }


def enforce(context: dict[str, Any]) -> None:
    raise ValueError("张力仪空读不得用班末估算顶替")
