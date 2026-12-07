"""裁切：筒管未对位禁记络筒米数"""

from __future__ import annotations

from typing import Any

RULE_LABEL = "筒管未对位禁记络筒米数"


def check(context: dict[str, Any] | None = None) -> dict[str, Any]:
    """返回该规则的可判定结果：任一边（销子 / 对位 / 条码 / 空座）不通过即拒绝。"""
    ctx = context or {}
    side = ctx.get("creel_side") or "?"

    if ctx.get("seat_missing"):
        reason = f"筒座空座（{side}）跳数脉冲作废，不得记米"
    elif not ctx.get("pin_seated", True):
        reason = "筒管座销子悬空，计数脉冲作废"
    elif ctx.get("expected_barcode") and ctx.get("bobbin_barcode") != ctx.get("expected_barcode"):
        reason = f"筒管条码 {ctx.get('bobbin_barcode') or '无'} 对不上该批（{side}）"
    elif not ctx.get("aligned", True):
        reason = "筒架传感器未确认对位"
    else:
        reason = None

    return {
        "status": "block" if reason else "pass",
        "rule": RULE_LABEL,
        "module": "bobbin_misalign_blocks_meters",
        "reason": reason,
        "context": ctx,
    }


def enforce(context: dict[str, Any]) -> None:
    """未对位必须抛错，禁止静默放行；调用点须在落库前执行。"""
    result = check(context)
    if result["status"] != "pass":
        raise ValueError(result["reason"] or RULE_LABEL)
