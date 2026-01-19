# -*- coding: utf-8 -*-
from __future__ import annotations

from pathlib import Path
from typing import Tuple, Dict, Any, Optional
import pandas as pd
import yaml

from .sections import (
    render_session_notes,
    render_weekly_summary,
    render_meso_4w_frequency,
    render_macro_16w,
)


def write_outputs(
    out_dir: Path,
    assessment: dict,
    plan: dict,
    perf_df: pd.DataFrame | None = None,
    plot_window_days: int = 28,
    diagnostics: Dict[str, pd.DataFrame] | None = None,
) -> Tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)

    week_start = assessment.get("week_start", "NA")
    if isinstance(week_start, str) and week_start != "NA":
        period_id = week_start.replace("-", "")
        report_path = out_dir / f"report_week_{period_id}.md"
        plan_path = out_dir / f"next_plan_week_{period_id}.yml"
    else:
        # fallback
        ts = pd.Timestamp.now().strftime("%Y%m%d_%H%M%S")
        report_path = out_dir / f"report_{ts}.md"
        plan_path = out_dir / f"next_plan_{ts}.yml"

    # 组装 Markdown
    md_parts = []
    md_parts.append(f"# Training Monitoring Report ({week_start})\n\n")

    md_parts.append(render_session_notes(assessment))
    md_parts.append(render_weekly_summary(assessment, perf_df=perf_df, diagnostics=diagnostics))
    md_parts.append(render_meso_4w_frequency(assessment, diagnostics=diagnostics, out_dir=out_dir))
    md_parts.append(render_macro_16w(assessment))

    report_text = "".join(md_parts)
    report_path.write_text(report_text, encoding="utf-8")

    # 计划 YAML
    plan_path.write_text(yaml.safe_dump(plan, allow_unicode=True, sort_keys=False), encoding="utf-8")

    return report_path, plan_path