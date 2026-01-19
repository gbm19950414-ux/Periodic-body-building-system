# -*- coding: utf-8 -*-
from __future__ import annotations

from .base import Feature, FeatureContext
from . import legacy


class DiagnosticsFeature(Feature):
    name = "diagnostics"

    def compute(self, ctx: FeatureContext) -> None:
        perf_all = ctx.artifacts.get("perf_all")
        perf_cfg = ctx.artifacts.get("perf_cfg")
        if perf_all is None or perf_cfg is None:
            raise RuntimeError("DiagnosticsFeature requires 'performance' to run first.")

        diag_cfg = legacy.DiagnosticsConfig(
            quality_drop_ratio=0.85,
            position_lookback_days=112,
            recovery_lookback_days=112,
        )

        # 强制自检，避免 cfg/dcfg 传反再次发生
        assert hasattr(perf_cfg, "rir_range"), "cfg must be PerfTrendConfig"
        assert not hasattr(diag_cfg, "rir_range"), "dcfg must be DiagnosticsConfig"

        diags = legacy.compute_diagnostics(
            sets_df=ctx.sets_df,
            perf_df=perf_all,
            exercise_lookup=ctx.exercise_lookup,
            cfg=perf_cfg,
            alpha=0.4,
            dcfg=diag_cfg,
        )

        ctx.artifacts["diagnostics_cfg"] = diag_cfg
        ctx.artifacts["diagnostics"] = diags