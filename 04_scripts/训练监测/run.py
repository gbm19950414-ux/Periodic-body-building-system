#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
训练监测 - MVP
入口：run.py（只负责流程编排）

运行方式（在项目根目录 body_building 下）：
  python3 04_scripts/训练监测/run.py

说明：
- 仅实现最小闭环：表现趋势（修正Epley e1RM）→ 约束识别 → 给出 RIR/周有效组乘子建议
- 复杂度（动作稳定性/动作库替换/频率调整等）后续按需逐步加
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from training_monitoring.io import load_yaml, resolve_paths, build_exercise_lookup, read_logs_xlsx, validate_sets_schema, validate_daily_schema, Rules
from training_monitoring.constraints import assess_constraints
from training_monitoring.adjust import propose_adjustments
from training_monitoring.report import write_outputs
from training_monitoring.io import normalize_exercise_names
from training_monitoring.features import FeatureContext, run_features
from training_monitoring.assessments import run_assessments
from typing import Dict

def main():
    # run.py 位于 04_scripts/训练监测/
    here = Path(__file__).resolve().parent
    rules_path = here / "rules.yml"

    rules_raw = load_yaml(rules_path)
    rules = Rules(rules_raw)

    # project root: .../body_building
    project_root = here.parents[1]
    paths = resolve_paths(project_root, rules_raw)

    # load configs
    exercises = load_yaml(paths.exercises_yml)
    muscles = load_yaml(paths.muscles_yml)  # MVP暂不使用，但保留加载以便未来扩展

    # Build muscle_id -> Chinese label map for display (keep ids for computation)
    muscle_label_map: Dict[str, str] = {}
    muscles_nodes = (muscles or {}).get("muscles", {}) if isinstance(muscles, dict) else {}
    if isinstance(muscles_nodes, dict):
        for muscle_id, node in muscles_nodes.items():
            if isinstance(node, dict) and node.get("label"):
                muscle_label_map[str(muscle_id)] = str(node.get("label"))

    ex_lookup = build_exercise_lookup(exercises)

    # read logs
    sets_df, daily_df = read_logs_xlsx(paths.logs_xlsx)

    sets_df = normalize_exercise_names(sets_df, exercises, name_col="name", keep_raw=True, strict=True)

    # validate schemas
    miss_sets = validate_sets_schema(sets_df)
    if miss_sets:
        raise ValueError(f"Sets sheet missing required columns: {miss_sets}")
    miss_daily = validate_daily_schema(daily_df)
    if miss_daily:
        raise ValueError(f"Daily sheet missing required columns: {miss_daily}")

    # compute features (performance + diagnostics)
    ctx = FeatureContext(
        sets_df=sets_df,
        daily_df=daily_df,
        exercise_lookup=ex_lookup,
        rules=rules,
    )

    # Expose label map to downstream report/plotting (display only)
    ctx.muscle_label_map = muscle_label_map
    ctx.artifacts["muscle_label_map"] = muscle_label_map

    # MVP: only run the core feedback stats needed for constraints + report
    run_features(ctx, enabled=["performance", "diagnostics", "effective_exposure_frequency"])
    run_assessments(ctx, enabled=["frequency_structure", "muscle_progress"])
    freq_df = ctx.artifacts.get("frequency_assessment_df")
    skipped = ctx.artifacts.get("frequency_assessment_skipped", False)
    reason = ctx.artifacts.get("frequency_assessment_skip_reason")

    print(f"[Meso4W] frequency_assessment_skipped={skipped} reason={reason}")

    if not skipped:
        assert freq_df is not None, "frequency_assessment_df missing in ctx.artifacts"
        assert not freq_df.empty, "frequency_assessment_df is empty"
        print("[Meso4W] frequency_assessment_df head:")
        print(freq_df.head(10).to_string(index=False))
    else:
        print("[Meso4W] skipped frequency assessment due to system fatigue")
    perf_all = ctx.artifacts["perf_all"]
    diagnostics = (ctx.artifacts.get("diagnostics") or {}).copy()
    exp = ctx.artifacts.get("exposure_session_df")
    if exp is not None and (not exp.empty) and ("date" in exp.columns):
        print("exp date range:", exp["date"].min(), "->", exp["date"].max(), "n_days=", exp["date"].nunique())
    else:
        print("exp date range: (no exposure_session_df)")
    print("sets date range:", ctx.sets_df["date"].min(), "->", ctx.sets_df["date"].max(), "n_days=", ctx.sets_df["date"].nunique())
    
    # Add week_start so constraints can still reason at weekly granularity,
    # while retaining 'date' for the "multiple days" system-fatigue rule.
    perf_all = perf_all.copy()
    perf_all["week_start"] = perf_all["date"] - pd.to_timedelta(perf_all["date"].dt.weekday, unit="D")

    # 选择“上一个完整周（周一~周日）”
    today = pd.Timestamp.now().normalize()

    # 上一个周日（不含今天这周的未完成部分）
    last_sunday = today - pd.Timedelta(days=today.weekday() + 1)
    target_week_start = last_sunday - pd.Timedelta(days=6)

    # Filter to the previous full week for reporting
    perf_week = perf_all[perf_all["week_start"] == target_week_start].copy()

    # constraints & plan
    assessment = assess_constraints(weekly_df=perf_week, rules=rules_raw, daily_df=daily_df)
    plan = propose_adjustments(assessment=assessment, rules=rules_raw)

    # report period metadata (previous full week)
    assessment["period_start"] = str(pd.Timestamp(target_week_start).date())
    assessment["period_end"] = str(pd.Timestamp(last_sunday).date())

    if not isinstance(diagnostics, dict):
        diagnostics = {}

    diagnostics["muscle_label_map"] = ctx.artifacts.get("muscle_label_map", {})
    freq_df = ctx.artifacts.get("frequency_assessment_df")
    if freq_df is not None:
        diagnostics["frequency_assessment_df"] = freq_df

    exposure_session_df = ctx.artifacts.get("exposure_session_df")
    if exposure_session_df is not None:
        diagnostics["exposure_session_df"] = exposure_session_df

    # report
    report_path, plan_path = write_outputs(
        out_dir=paths.output_dir,
        assessment=assessment,
        plan=plan,
        perf_df=perf_all,
        plot_window_days=28,
        diagnostics=diagnostics
    )

    print(f"[OK] wrote report: {report_path}")
    print(f"[OK] wrote next plan: {plan_path}")


if __name__ == "__main__":
    main()
