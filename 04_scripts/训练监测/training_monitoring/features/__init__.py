# -*- coding: utf-8 -*-
from __future__ import annotations

# 1) 兼容层：继续对外暴露旧的 API（其他模块无需修改）
from .legacy import (  # noqa: F401
    PerfTrendConfig,
    DiagnosticsConfig,
    excel_serial_to_datetime,
    safe_float,
    safe_bool,
    calc_e1rm_modified_epley,
    compute_standardized_performance,
    weekly_aggregate,
    compute_quality_sets_per_exercise,
    compute_session_positions,
    compute_position_effect_summary,
    compute_recovery_interval_response,
    compute_diagnostics,
    compute_bodyweight_drop,
)

# 2) 新系统：Feature + registry
from .base import Feature, FeatureContext  # noqa: F401
from .registry import run_features, available_features  # noqa: F401
from .registry import register  # internal

# 3) 注册内置插件（最小集：performance/diagnostics/bodyweight_drop）
from .performance import PerformanceFeature
from .diagnostics import DiagnosticsFeature
from .bodyweight import BodyweightDropFeature
from .effective_exposure_frequency import EffectiveExposureFrequencyFeature
register(EffectiveExposureFrequencyFeature())

register(PerformanceFeature())
register(DiagnosticsFeature())
register(BodyweightDropFeature())