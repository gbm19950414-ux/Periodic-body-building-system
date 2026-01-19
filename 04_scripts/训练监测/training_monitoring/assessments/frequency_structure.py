# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Any, Dict, Optional, Tuple
import pandas as pd

from .base import Assessment
from ..features.base import FeatureContext


def _safe_get(d: Dict[str, Any], path: Tuple[str, ...], default=None):
    cur = d
    for k in path:
        if not isinstance(cur, dict) or k not in cur:
            return default
        cur = cur[k]
    return cur


def assess_frequency_structure(
    exposure_week_df: pd.DataFrame,
    exposure_gap_df: pd.DataFrame,
    rules_raw: Dict[str, Any],
    *,
    system_fatigue: Optional[bool] = None,
) -> Dict[str, Any]:
    """
    Stage 2：频率结构评估（标签化）。
    只依赖 Stage 1 输出的 exposure_week_df / exposure_gap_df。
    """

    skip_if_system = bool(_safe_get(rules_raw, ("exposure_frequency", "assessment", "skip_if_system_fatigue"), True))

    labels = _safe_get(
        rules_raw,
        ("exposure_frequency", "assessment", "labels"),
        ["stable", "over_concentrated", "over_sparse", "high_variance", "secondary_dominant"],
    )
    labels_set = set(labels)

    min_per_week = float(_safe_get(rules_raw, ("exposure_frequency", "thresholds", "weekly_exposure", "min_per_week"), 1))
    max_per_week = float(_safe_get(rules_raw, ("exposure_frequency", "thresholds", "weekly_exposure", "max_per_week"), 3))
    gap_max_std = float(_safe_get(rules_raw, ("exposure_frequency", "thresholds", "gap_days", "max_std_days"), 2.0))
    gap_max_single = float(_safe_get(rules_raw, ("exposure_frequency", "thresholds", "gap_days", "max_single_gap_days"), 6))
    min_primary_fraction = float(
        _safe_get(rules_raw, ("exposure_frequency", "thresholds", "primary_ratio", "min_primary_fraction"), 0.5)
    )

    # gate：系统疲劳时跳过（符合你的原则）
    if skip_if_system and (system_fatigue is True):
        return {"skipped": True, "skip_reason": "system_fatigue", "frequency_assessment_df": pd.DataFrame(), "frequency_status_by_muscle": {}}

    if exposure_week_df is None or exposure_week_df.empty:
        return {"skipped": False, "frequency_assessment_df": pd.DataFrame(), "frequency_status_by_muscle": {}}

    needed_week_cols = {"week_start", "muscle", "any_exposures", "primary_exposures", "secondary_exposures"}
    missing = needed_week_cols - set(exposure_week_df.columns)
    if missing:
        raise ValueError(f"exposure_week_df missing columns: {sorted(missing)}")

    wk = exposure_week_df.copy()
    wk["week_start"] = pd.to_datetime(wk["week_start"]).dt.normalize()
    wk["muscle"] = wk["muscle"].astype(str)

    wk_stats = (
        wk.groupby("muscle", as_index=False)
        .agg(
            mean_weekly_any_exposures=("any_exposures", "mean"),
            max_weekly_any_exposures=("any_exposures", "max"),
            min_weekly_any_exposures=("any_exposures", "min"),
            std_weekly_any_exposures=("any_exposures", lambda s: float(pd.Series(s).std(ddof=0)) if len(s) > 1 else 0.0),
            primary_exposure_days=("primary_exposures", "sum"),
            secondary_exposure_days=("secondary_exposures", "sum"),
            any_exposure_days=("any_exposures", "sum"),
            n_weeks=("any_exposures", "count"),
        )
    )

    wk_stats["primary_fraction"] = wk_stats.apply(
        lambda r: (r["primary_exposure_days"] / r["any_exposure_days"]) if r["any_exposure_days"] > 0 else None,
        axis=1,
    )

    gap = exposure_gap_df.copy() if exposure_gap_df is not None else pd.DataFrame()
    if not gap.empty:
        gap["muscle"] = gap["muscle"].astype(str)
        merged = wk_stats.merge(gap[["muscle", "n_exposure_days", "mean_gap_days", "std_gap_days", "max_gap_days"]], on="muscle", how="left")
    else:
        merged = wk_stats.copy()
        merged["n_exposure_days"] = merged["any_exposure_days"]
        merged["mean_gap_days"] = None
        merged["std_gap_days"] = None
        merged["max_gap_days"] = None

    def classify(row):
        mean_w = float(row["mean_weekly_any_exposures"])
        max_w = float(row["max_weekly_any_exposures"])
        std_gap = row["std_gap_days"]
        max_gap = row["max_gap_days"]
        pf = row["primary_fraction"]

        reasons = []

        # 过稀疏：均值太低或出现过长间隔（结构信号）
        if mean_w < min_per_week:
            reasons.append(f"mean_weekly<{min_per_week}")
        if max_gap is not None and pd.notna(max_gap) and float(max_gap) >= gap_max_single:
            reasons.append(f"max_gap>={gap_max_single}")
        if reasons:
            return "over_sparse", ";".join(reasons)

        # 过集中：某周暴露过高（结构信号）
        if max_w > max_per_week:
            return "over_concentrated", f"max_weekly>{max_per_week}"

        # 高波动：间隔标准差过大
        if std_gap is not None and pd.notna(std_gap) and float(std_gap) > gap_max_std:
            return "high_variance", f"std_gap>{gap_max_std}"

        # 副肌主导：主肌暴露占比过低
        if pf is not None and pd.notna(pf) and float(pf) < min_primary_fraction:
            return "secondary_dominant", f"primary_fraction<{min_primary_fraction}"

        return "stable", "ok"

    labels_out, reasons_out = [], []
    for _, r in merged.iterrows():
        lab, reason = classify(r)
        if lab not in labels_set:
            lab, reason = "stable", f"label_not_in_rules:{lab}"
        labels_out.append(lab)
        reasons_out.append(reason)

    merged["label"] = labels_out
    merged["reason"] = reasons_out

    cols = [
        "muscle", "label", "reason",
        "n_weeks",
        "mean_weekly_any_exposures", "min_weekly_any_exposures", "max_weekly_any_exposures", "std_weekly_any_exposures",
        "n_exposure_days",
        "primary_exposure_days", "secondary_exposure_days", "primary_fraction",
        "mean_gap_days", "std_gap_days", "max_gap_days",
    ]
    df_out = merged[cols].sort_values(["label", "muscle"]).reset_index(drop=True)
    status = {row["muscle"]: row["label"] for _, row in df_out.iterrows()}

    return {"skipped": False, "frequency_assessment_df": df_out, "frequency_status_by_muscle": status}


class FrequencyStructureAssessment(Assessment):
    name = "frequency_structure"

    def assess(self, ctx: FeatureContext) -> None:
        # Stage 1 artifacts
        exposure_week_df = ctx.artifacts.get("exposure_week_df")
        exposure_gap_df = ctx.artifacts.get("exposure_gap_df")

        # system fatigue 信息：建议你在 constraints 阶段写入 ctx.artifacts["system_fatigue"]=True/False
        system_fatigue = ctx.artifacts.get("system_fatigue")
        if system_fatigue is None:
            # 兼容：若你存了 constraint_label
            if ctx.artifacts.get("constraint_label") == "system":
                system_fatigue = True

        rules_raw = ctx.rules.raw if hasattr(ctx.rules, "raw") else getattr(ctx.rules, "__dict__", {})

        out = assess_frequency_structure(
            exposure_week_df=exposure_week_df,
            exposure_gap_df=exposure_gap_df,
            rules_raw=rules_raw,
            system_fatigue=system_fatigue,
        )

        ctx.artifacts["frequency_assessment"] = out
        ctx.artifacts["frequency_assessment_df"] = out.get("frequency_assessment_df")
        ctx.artifacts["frequency_status_by_muscle"] = out.get("frequency_status_by_muscle")
        ctx.artifacts["frequency_assessment_skipped"] = out.get("skipped", False)
        if out.get("skipped"):
            ctx.artifacts["frequency_assessment_skip_reason"] = out.get("skip_reason")