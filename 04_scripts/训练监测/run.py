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
from training_monitoring.features import PerfTrendConfig, compute_standardized_performance
from training_monitoring.constraints import assess_constraints
from training_monitoring.adjust import propose_adjustments
from training_monitoring.report import write_outputs
from training_monitoring.io import normalize_exercise_names
from training_monitoring.features import compute_diagnostics, DiagnosticsConfig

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

    # compute performance
    perf_cfg = PerfTrendConfig(
        rir_range=tuple(map(float, rules.performance["filters"]["rir_range"])),
        rep_range=tuple(map(float, rules.performance["filters"]["rep_range"])),
        baseline_window_days=int(rules.performance["baseline_window_days"]),
    )
    perf_all = compute_standardized_performance(sets_df=sets_df, exercise_lookup=ex_lookup, cfg=perf_cfg, alpha=0.4)
    diags = compute_diagnostics(
        sets_df=sets_df,
        perf_df=perf_all,
        exercise_lookup=ex_lookup,
        cfg=perf_cfg,
        alpha=0.4,
        dcfg=DiagnosticsConfig(
            quality_drop_ratio=0.85,
            position_lookback_days=112,
            recovery_lookback_days=112,
        ),
    )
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

    # report
    report_path, plan_path = write_outputs(
        out_dir=paths.output_dir,
        assessment=assessment,
        plan=plan,
        perf_df=perf_all,
        plot_window_days=28,
        diagnostics=diags,
    )

    print(f"[OK] wrote report: {report_path}")
    print(f"[OK] wrote next plan: {plan_path}")


if __name__ == "__main__":
    main()
