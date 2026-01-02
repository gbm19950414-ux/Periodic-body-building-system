# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Dict, Any

import numpy as np


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def propose_adjustments(assessment: dict, rules: dict) -> dict:
    """
    MVP 输出最小 next_plan：
    - constraint（兼容旧逻辑）
    - state: maintain/advance/retreat（新逻辑，优先级更高）
    - session: rir_delta 或 muscle_rir_delta
    - week: volume_multiplier 或 muscle_volume_multiplier（local / muscle_states 还附带 affected_muscles）
    """
    adj = rules["adjust"]
    guard = adj["guardrails"]

    constraint = assessment.get("constraint", "ok")
    state = assessment.get("state")  # maintain/advance/retreat (preferred)
    state_reason = assessment.get("state_reason")
    muscle_states = assessment.get("muscle_states") or {}

    # Choose rule branch: prefer by_state if present and state provided; otherwise fall back to by_constraint
    by_state = adj.get("by_state", {})
    if state and state in by_state:
        by = by_state.get(state, {})
    else:
        by = adj["by_constraint"].get(constraint, {})

    if state and state in adj.get("by_state", {}):
        plan_branch = f"by_state:{state}"
    else:
        plan_branch = f"by_constraint:{constraint}"

    plan: Dict[str, Any] = {
        "constraint": constraint,
        "state": state or "maintain",
        "state_reason": state_reason,
        "week_start": assessment.get("week_start"),
        "session": {},
        "week": {},
        "notes": [],
    }

    # If state is maintain and no local muscle override, do nothing.
    if plan["state"] == "maintain" and constraint == "ok" and not muscle_states:
        plan["notes"].append("No adjustment recommended by MVP rules.")
        return plan

    # session adjustments
    sess = by.get("session", {}) or {}
    if "rir_delta" in sess:
        plan["session"]["rir_delta"] = int(sess["rir_delta"])
    if "muscle_rir_delta" in sess:
        plan["session"]["muscle_rir_delta"] = int(sess["muscle_rir_delta"])

    # week adjustments
    wk = by.get("week", {}) or {}
    if "volume_multiplier" in wk:
        plan["week"]["volume_multiplier"] = float(wk["volume_multiplier"])
    if "muscle_volume_multiplier" in wk:
        plan["week"]["muscle_volume_multiplier"] = float(wk["muscle_volume_multiplier"])

    affected = []
    if constraint == "local":
        affected = assessment.get("local_fatigue_muscles", [])
    # Also support new muscle_states mapping: any muscle marked retreat is considered affected
    if muscle_states:
        affected = sorted({*affected, *[m for m, s in muscle_states.items() if s == "retreat"]})
    if affected:
        plan["week"]["affected_muscles"] = affected

    # guardrail note
    lo, hi = guard.get("rir_bounds", [0, 4])
    plan["notes"].append(f"RIR bounds are [{lo}, {hi}] (apply during plan generation).")
    plan["notes"].append(f"Adjustment branch: {plan_branch}.")

    # clamp deltas to reasonable range
    if "rir_delta" in plan["session"]:
        plan["session"]["rir_delta"] = int(clamp(plan["session"]["rir_delta"], -3, 3))
    if "muscle_rir_delta" in plan["session"]:
        plan["session"]["muscle_rir_delta"] = int(clamp(plan["session"]["muscle_rir_delta"], -3, 3))

    return plan
