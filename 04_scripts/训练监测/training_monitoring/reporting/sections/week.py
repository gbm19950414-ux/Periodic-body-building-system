# -*- coding: utf-8 -*-
from __future__ import annotations
from typing import Dict, Any, Optional
import pandas as pd
from ..md import h2

def render_weekly_summary(
    assessment: Dict[str, Any],
    perf_df: Optional[pd.DataFrame] = None,
    diagnostics: Optional[Dict[str, pd.DataFrame]] = None,
) -> str:
    md = []
    md.append(h2("Weekly Review"))
    # 你可以逐步把旧 report.py 里“周表现趋势/约束判断/diagnostics 输出”搬到这里
    constraint = assessment.get("constraint", assessment.get("constraint_label"))
    if constraint:
        md.append(f"- constraint: {constraint}\n")
    md.append("\n")
    return "".join(md)