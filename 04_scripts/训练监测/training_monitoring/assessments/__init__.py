# -*- coding: utf-8 -*-
from __future__ import annotations
from typing import Dict, Iterable, List, Optional

from .base import Assessment
from ..features.base import FeatureContext
from .muscle_progress import MuscleProgressAssessment

ASSESSMENTS: Dict[str, Assessment] = {}


def register(assess: Assessment) -> None:
    if assess.name in ASSESSMENTS:
        raise KeyError(f"Assessment already registered: {assess.name}")
    ASSESSMENTS[assess.name] = assess


def run_assessments(ctx: FeatureContext, enabled: Optional[List[str]] = None) -> None:
    names = enabled if enabled is not None else list(ASSESSMENTS.keys())
    for name in names:
        if name not in ASSESSMENTS:
            raise KeyError(f"Unknown assessment: {name}. Available: {sorted(ASSESSMENTS.keys())}")
        ASSESSMENTS[name].assess(ctx)


# 注册默认 assessments（保持 import side-effect）
from .frequency_structure import FrequencyStructureAssessment  # noqa: E402,F401
register(FrequencyStructureAssessment())
register(MuscleProgressAssessment())