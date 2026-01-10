# -*- coding: utf-8 -*-
from __future__ import annotations

from ..base import Feature, FeatureContext
from .. import legacy


class DiagnosticsFeature(Feature):
    name = "diagnostics"

    def compute(self, ctx: FeatureContext) -> None:
        rules = ctx.rules

        diag_cfg = legacy.DiagnosticsConfig(
            plot_window_days=int(rules.performance.get("baseline_window_days", 28))
        )

        # diagnostics 可能需要 perf_all（如果你 legacy.compute_diagnostics 内部用到了）
        perf_all = ctx.artifacts.get("perf_all")

        diags = legacy.compute_diagnostics(
            sets_df=ctx.sets_df,
            daily_df=ctx.daily_df,
            exercise_lookup=ctx.exercise_lookup,
            perf_df=perf_all,
            cfg=diag_cfg,
        )

        ctx.artifacts["diagnostics_cfg"] = diag_cfg
        ctx.artifacts["diagnostics"] = diags