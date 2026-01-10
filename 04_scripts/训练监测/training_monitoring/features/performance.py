# -*- coding: utf-8 -*-
from __future__ import annotations

from ..base import Feature, FeatureContext
from .. import legacy


class PerformanceFeature(Feature):
    name = "performance"

    def compute(self, ctx: FeatureContext) -> None:
        # 读取 run.py 当前用到的配置：PerfTrendConfig 来自 legacy
        # 你 run.py 里原来是手动构造 PerfTrendConfig，这里也保留同样逻辑（最小改动）
        rules = ctx.rules

        cfg = legacy.PerfTrendConfig(
            rir_range=tuple(map(float, rules.performance["filters"]["rir_range"])),
            rep_range=tuple(map(float, rules.performance["filters"]["rep_range"])),
            baseline_window_days=int(rules.performance.get("baseline_window_days", 28)),
            aggregation=rules.performance.get("aggregation", {}),
            trend=rules.performance.get("trend", {}),
        )

        perf_all = legacy.compute_standardized_performance(
            sets_df=ctx.sets_df,
            exercise_lookup=ctx.exercise_lookup,
            cfg=cfg,
            alpha=0.4,
        )

        # 统一放入 artifacts（下游用）
        ctx.artifacts["perf_cfg"] = cfg
        ctx.artifacts["perf_all"] = perf_all