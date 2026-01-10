# -*- coding: utf-8 -*-
from __future__ import annotations

from ..base import Feature, FeatureContext
from .. import legacy


class BodyweightDropFeature(Feature):
    name = "bodyweight_drop"

    def compute(self, ctx: FeatureContext) -> None:
        # 让它可插拔：即使你现在 constraints.py 仍直接调用 compute_bodyweight_drop，也没关系
        rules = ctx.rules
        fs = rules.fatigue_signals.get("bodyweight_drop", {}) if hasattr(rules, "fatigue_signals") else {}

        enabled = bool(fs.get("enabled", False))
        if not enabled:
            ctx.artifacts["bodyweight_drop"] = None
            return

        window_days = int(fs.get("window_days", 7))
        drop_pct = float(fs.get("drop_pct", 0.01))

        res = legacy.compute_bodyweight_drop(
            daily_df=ctx.daily_df,
            window_days=window_days,
            drop_pct=drop_pct,
        )
        ctx.artifacts["bodyweight_drop"] = res