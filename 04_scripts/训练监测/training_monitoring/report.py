# -*- coding: utf-8 -*-
from __future__ import annotations

from pathlib import Path
from typing import Tuple, Dict, Any

import numpy as np
import pandas as pd
import yaml
import matplotlib.pyplot as plt
from matplotlib import font_manager, rcParams

# ---- Matplotlib Chinese font setup (macOS-safe) ----
# Try common Chinese fonts; fall back gracefully if not found.
_cjk_candidates = [
    "PingFang SC",        # macOS default
    "Heiti SC",
    "Songti SC",
    "STHeiti",
    "Noto Sans CJK SC",
    "SimHei",
]

_available_fonts = {f.name: f.fname for f in font_manager.fontManager.ttflist}
for _fname in _cjk_candidates:
    if _fname in _available_fonts:
        rcParams["font.sans-serif"] = [_fname]
        break

# Ensure minus sign renders correctly
rcParams["axes.unicode_minus"] = False
# -----------------------------------------------


def write_outputs(
    out_dir: Path,
    assessment: dict,
    plan: dict,
    perf_df: pd.DataFrame | None = None,
    plot_window_days: int = 28,
    diagnostics: Dict[str, pd.DataFrame] | None = None,
) -> Tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    generated_at = pd.Timestamp.now().strftime("%Y%m%d_%H%M%S")

    # Use deterministic filenames per reporting period to avoid regenerating the same week.
    week_start = assessment.get("week_start", "NA")
    if isinstance(week_start, str) and week_start != "NA":
        period_id = week_start.replace("-", "")
        report_path = out_dir / f"report_week_{period_id}.md"
        plan_path = out_dir / f"next_plan_week_{period_id}.yml"

        # If already generated for this week, do not regenerate.
        if report_path.exists() and plan_path.exists():
            return report_path, plan_path
    else:
        # Fallback to timestamped filenames if week_start is missing.
        report_path = out_dir / f"report_{generated_at}.md"
        plan_path = out_dir / f"next_plan_{generated_at}.yml"

    # Figures directory (per week)
    week_start = assessment.get("week_start", "NA")
    figs_dir = out_dir / "figs"
    if isinstance(week_start, str) and week_start != "NA":
        figs_dir = figs_dir / f"week_{week_start.replace('-', '')}"
    figs_dir.mkdir(parents=True, exist_ok=True)

    # Diagnostics directory (per week)
    diags_dir = out_dir / "diagnostics"
    if isinstance(week_start, str) and week_start != "NA":
        diags_dir = diags_dir / f"week_{week_start.replace('-', '')}"
    diags_dir.mkdir(parents=True, exist_ok=True)

    def _as_date(x):
        if x is None or (isinstance(x, float) and np.isnan(x)):
            return None
        return pd.to_datetime(x).date()

    def _md_table(df: pd.DataFrame, cols: list[str], max_rows: int = 15) -> list[str]:
        if df is None or df.empty:
            return ["(无数据)"]
        d = df.copy()
        d = d[cols].head(max_rows)
        header = "| " + " | ".join(cols) + " |"
        sep = "| " + " | ".join(["---"] * len(cols)) + " |"
        lines = [header, sep]
        for _, r in d.iterrows():
            lines.append("| " + " | ".join([str(r.get(c, "")) for c in cols]) + " |")
        if len(df) > max_rows:
            lines.append(f"…（仅显示前 {max_rows} 行，总计 {len(df)} 行）")
        return lines

    def fmt_pct(x):
        return "NA" if (x is None or (isinstance(x, float) and np.isnan(x))) else f"{x*100:.1f}%"

    def plot_muscle_curves(perf_df: pd.DataFrame) -> dict:
        """Generate per-muscle plots of e1RM over time for each exercise in that muscle.

        Requirements:
        - X axis: fixed to the last `plot_window_days` consecutive dates.
        - Points: each training record (per-date per-exercise best set from perf_df).
        - Y axis: e1rm.
        - Each point annotated with weight/rep/rir/rest.

        Uses columns: date, exercise_key, muscle_leaf, e1rm, weight, rep, rir, rest.
        Returns a manifest: {muscle: {"png": <path>, "exercises": [..]}}.
        """
        if perf_df is None or perf_df.empty:
            return {}
        req = {"date", "exercise_key", "primary_muscles", "e1rm", "weight", "rep", "rir", "rest"}
        if not req.issubset(set(perf_df.columns)):
            return {}

        df = perf_df.copy()
        df["date"] = pd.to_datetime(df["date"]).dt.normalize()

        # Determine plotting window end: period_end if provided, else max(date)
        period_end = assessment.get("period_end", None)
        if isinstance(period_end, str) and period_end != "NA":
            end_date = pd.to_datetime(period_end).normalize()
        else:
            end_date = df["date"].max()

        start_date = end_date - pd.Timedelta(days=int(plot_window_days) - 1)
        df = df[(df["date"] >= start_date) & (df["date"] <= end_date)].copy()
        if df.empty:
            return {}

        # Fixed x-axis dates
        date_range = pd.date_range(start_date, end_date, freq="D")

        manifest = {}
        # Explode to leaf-muscle level using primary_muscles
        df["primary_muscles"] = df["primary_muscles"].apply(lambda x: x if isinstance(x, list) else [])
        df = df.explode("primary_muscles").rename(columns={"primary_muscles": "muscle_leaf"})
        df = df.dropna(subset=["muscle_leaf"]).copy()
        if df.empty:
            return {}

        for muscle, g in df.groupby("muscle_leaf"):
            g = g.dropna(subset=["exercise_key", "e1rm"]).sort_values(["exercise_key", "date"])
            if g.empty:
                continue

            exercises = sorted(g["exercise_key"].unique().tolist())

            fig = plt.figure()
            ax = fig.add_subplot(111)

            # Plot each exercise as scatter points (matplotlib will auto-cycle colors)
            for ex in exercises:
                gg = g[g["exercise_key"] == ex].copy()
                if gg.empty:
                    continue
                ax.scatter(gg["date"], gg["e1rm"], label=ex)

                # Annotate each point with set parameters
                for _, r in gg.iterrows():
                    w = r.get("weight")
                    rep = r.get("rep")
                    rir = r.get("rir")
                    rest = r.get("rest")
                    # compact label; handle NaN gracefully
                    def _fmt(x):
                        return "NA" if (x is None or (isinstance(x, float) and np.isnan(x))) else str(int(x) if float(x).is_integer() else round(float(x), 2))
                    label = f"{_fmt(w)}×{_fmt(rep)} RIR{_fmt(rir)} R{_fmt(rest)}"
                    ax.annotate(
                        label,
                        (r["date"], r["e1rm"]),
                        textcoords="offset points",
                        xytext=(2, 2),
                        fontsize=7,
                    )

            ax.set_title(f"{muscle} - last {plot_window_days}d e1RM (points annotated)")
            ax.set_xlabel("date")
            ax.set_ylabel("e1RM")

            # Fixed 28-day x-axis
            ax.set_xlim(date_range.min(), date_range.max())
            ax.set_xticks(date_range)
            fig.autofmt_xdate(rotation=60)

            ax.legend(loc="best", fontsize=8)

            safe_m = str(muscle).replace("/", "_")
            png_path = figs_dir / f"muscle_{safe_m}.png"
            fig.savefig(png_path, dpi=150, bbox_inches="tight")
            plt.close(fig)

            manifest[muscle] = {"png": png_path, "exercises": exercises}

        return manifest

    manifest = {}
    if perf_df is not None and not perf_df.empty:
        manifest = plot_muscle_curves(perf_df)

    # Diagnostics (optional): write CSVs and prepare summarized views for this reporting week
    diags = diagnostics or {}

    # Report period dates (inclusive)
    period_start = assessment.get("period_start")
    period_end = assessment.get("period_end")
    ps = pd.to_datetime(period_start).normalize() if period_start else None
    pe = pd.to_datetime(period_end).normalize() if period_end else None

    quality_week_summary = pd.DataFrame()
    pos_summary = pd.DataFrame()
    interval_summary = pd.DataFrame()

    if diags:
        # Export raw diagnostics to CSV for auditing
        for k, df0 in diags.items():
            try:
                if isinstance(df0, pd.DataFrame) and not df0.empty:
                    (diags_dir / f"{k}.csv").write_text(df0.to_csv(index=False), encoding="utf-8")
            except Exception:
                pass

        # 1) quality_sets_per_exercise: summarize within reporting week
        q = diags.get("quality_sets_per_exercise")
        if isinstance(q, pd.DataFrame) and not q.empty and ps is not None and pe is not None:
            qq = q.copy()
            qq["date"] = pd.to_datetime(qq["date"]).dt.normalize()
            # 16-week lookback (112 days) ending at period_end
            q_end = pe
            q_start = pe - pd.Timedelta(days=112 - 1)
            qq = qq[(qq["date"] >= q_start) & (qq["date"] <= q_end)].copy()
            if not qq.empty:
                agg_map = {
                    "sessions": ("date", "nunique"),
                    "median_quality_sets": ("quality_sets", "median"),
                    "median_total_sets": ("total_sets", "median"),
                    "mean_first_below_set": ("first_below_set_index", "mean"),
                    "best_e1rm_median": ("best_e1rm", "median"),
                }
                # Optional new columns (may be absent depending on logs)
                if "effective_sets" in qq.columns:
                    agg_map["median_effective_sets"] = ("effective_sets", "median")
                if "fatigue_cost_rate" in qq.columns:
                    agg_map["median_fatigue_cost_rate"] = ("fatigue_cost_rate", "median")
                if "high_fatigue_sets" in qq.columns:
                    agg_map["median_high_fatigue_sets"] = ("high_fatigue_sets", "median")
                # Optional per-session signal rates (0/1/2-coded columns aggregated to rates)
                for c in ["limiter1_rate", "limiter2_rate", "speed2_rate", "tec1p_rate", "tec2_rate"]:
                    if c in qq.columns:
                        agg_map[f"median_{c}"] = (c, "median")
                # Explode to leaf-muscle level using primary_muscles (lists)
                qq_m = qq.copy()
                if "primary_muscles" in qq_m.columns:
                    qq_m["primary_muscles"] = qq_m["primary_muscles"].apply(lambda x: x if isinstance(x, list) else [])
                    qq_m = qq_m.explode("primary_muscles").rename(columns={"primary_muscles": "muscle_leaf"})
                    qq_m = qq_m.dropna(subset=["muscle_leaf"]).copy()
                else:
                    # Legacy fallback
                    qq_m = qq_m.rename(columns={"muscle_leaf": "muscle_leaf"})

                quality_week_summary = (
                    qq_m.groupby(["muscle_leaf", "exercise_key"], as_index=False)
                    .agg(**agg_map)
                    .sort_values(["muscle_leaf", "median_quality_sets"], ascending=[True, False])
                )

                # Pretty formatting
                if "median_fatigue_cost_rate" in quality_week_summary.columns:
                    quality_week_summary["median_fatigue_cost_rate"] = (quality_week_summary["median_fatigue_cost_rate"] * 100).round(1)
                for c in ["median_limiter1_rate", "median_limiter2_rate", "median_speed2_rate", "median_tec1p_rate", "median_tec2_rate"]:
                    if c in quality_week_summary.columns:
                        quality_week_summary[c] = (quality_week_summary[c] * 100).round(1)
        # 2) position_effect_summary: use as-is (already aggregated)
        p = diags.get("position_effect_summary")
        if isinstance(p, pd.DataFrame) and not p.empty:
            pos_summary = p.copy().sort_values("position")
            # format pct columns for readability
            for c in ["mean_pct_change", "median_pct_change"]:
                if c in pos_summary.columns:
                    pos_summary[c] = (pos_summary[c] * 100).round(2)

        # 3) recovery_interval_response: use as-is (already aggregated)
        itv = diags.get("recovery_interval_response")
        if isinstance(itv, pd.DataFrame) and not itv.empty:
            interval_summary = itv.copy()
            if "median_pct_change" in interval_summary.columns:
                interval_summary["median_pct_change"] = (interval_summary["median_pct_change"] * 100).round(2)

    lines = []
    lines.append(f"# 训练监测报告（generated_at={generated_at}）")
    lines.append("")
    lines.append(f"- 最新周起始：**{assessment.get('week_start','NA')}**")
    lines.append(f"- 主导约束：**{assessment.get('constraint','NA')}**")
    if assessment.get("period_start") and assessment.get("period_end"):
        lines.append(f"- 报告范围：**{assessment.get('period_start')} ~ {assessment.get('period_end')}**（上一个完整周）")
    lines.append("")
    g = assessment.get("global", {})
    lines.append("## 全局表现")
    lines.append(f"- 全局中位变化：{fmt_pct(g.get('median_pct_change', np.nan))}（{g.get('label','NA')}）")
    lines.append(f"- 同周下滑动作数：{g.get('declining_exercises','NA')}")
    if "declining_days" in g:
        lines.append(f"- 下滑训练日数：{g.get('declining_days','NA')}")
    lines.append(f"- 体重快速下降触发：{g.get('bodyweight_drop', False)}")

    # Optional global signals (median across exercises)
    gs = (g.get("signals") or {}) if isinstance(g, dict) else {}
    if isinstance(gs, dict) and gs:
        def _fmt_rate(x):
            return "NA" if (x is None or (isinstance(x, float) and np.isnan(x))) else f"{x*100:.1f}%"

        lines.append("- 全局信号（中位数，跨动作）：" + ", ".join([
            f"L1={_fmt_rate(gs.get('limiter1_rate'))}",
            f"L2={_fmt_rate(gs.get('limiter2_rate'))}",
            f"S2={_fmt_rate(gs.get('speed2_rate'))}",
            f"T1+={_fmt_rate(gs.get('tec1p_rate'))}",
            f"T2={_fmt_rate(gs.get('tec2_rate'))}",
        ]))
        lines.append("  说明：L1=目标肌受限率；L2=神经/全身受限率；S2=磨/卡率；T1+=技术偏离率；T2=明显失稳率。")

    lines.append("")
    lines.append("## 肌肉（leaf）表现（中位变化）")
    lines.append("## 肌肉（leaf）表现（中位变化）")
    for m, info in (assessment.get('muscles', {}) or {}).items():
        if not isinstance(info, dict):
            lines.append(f"- {m}: {info}")
            continue
        base = f"- {m}: {fmt_pct(info.get('pct_change'))} ({info.get('label')})"
        ms = info.get("signals")
        if isinstance(ms, dict) and ms:
            def _fmt_rate(x):
                return "NA" if (x is None or (isinstance(x, float) and np.isnan(x))) else f"{x*100:.1f}%"
            base += " | " + ", ".join([
                f"L1={_fmt_rate(ms.get('limiter1_rate'))}",
                f"L2={_fmt_rate(ms.get('limiter2_rate'))}",
                f"S2={_fmt_rate(ms.get('speed2_rate'))}",
                f"T1+={_fmt_rate(ms.get('tec1p_rate'))}",
                f"T2={_fmt_rate(ms.get('tec2_rate'))}",
            ])
        lines.append(base)
    if assessment.get("local_fatigue_muscles"):
        lines.append("")
        lines.append(f"**局部疲劳候选肌群**：{', '.join(assessment['local_fatigue_muscles'])}")

    # Per-muscle decomposition: exercises + 28-day curves
    if manifest:
        lines.append("")
        lines.append(f"## 肌群分解：动作与{plot_window_days}天变化曲线")
        lines.append(f"说明：图中每个点是该动作在当天的 best set（按 e1RM 选取），纵轴为 e1RM；点上标注为 weight×rep、RIR、rest。横轴固定为最近{plot_window_days}个日期。")
        for muscle, info in manifest.items():
            lines.append("")
            lines.append(f"### {muscle}")
            lines.append(f"- 动作：{', '.join(info['exercises'])}")
            rel_path = info["png"].relative_to(out_dir)
            lines.append(f"![]({rel_path.as_posix()})")

    # Diagnostics section
    if diags:
        lines.append("")
        lines.append("## 诊断指标（实验性）")

        # Feedback-statistics framing (aligns diagnostics -> control inputs)
        lines.append("")
        lines.append("### 反馈统计框架（用于对接 next_plan）")
        lines.append("我们将原始反馈变量（表现趋势、疲劳信号等）进一步统计为可操作的‘反馈统计’，用于指导控制输入（训练参数）的调整。")
        lines.append("")
        lines.append("- **一级变量（直接调参，单次训练内可执行）**：单组次数范围、接近力竭程度（RIR）。")
        lines.append("- **二级变量（按16周窗口做统计，用于稳定决策）**：频率调整、训练量调整，以及剂量-反应关系（输入→输出是否有效）。")
        lines.append("- **三级变量（更高层策略）**：训练动作是否需要更换（动作库/模板迭代）。")
        lines.append("")
        lines.append("下方三项统计均属于二级变量层：它们不直接‘自动改计划’，而是给出方向与证据强度（样本量/窗口），由你决定 next_plan 的具体改动幅度。")

        # (1) Quality sets per exercise (this week)
        lines.append("")
        lines.append("### 1) 动作内高质量组数（训练量调整的证据，近16周）")
        lines.append("定义：同一训练日同一动作，按组计算 e1RM；best_e1rm 为当日最大 e1RM。高质量组满足 e1RM ≥ best_e1rm×0.85，且（若你记录了 tech/rom_ok）需要技术稳定、ROM 合规后才计入 quality_sets。")
        lines.append("解释：median_quality_sets 近似该动作单次训练可承载的‘高质量工作容量上限’；mean_first_below_set 越小，越早掉出高质量区间。若报告中出现 median_effective_sets/median_fatigue_cost_rate，则分别代表：技术/ROM 合格的典型有效组数、以及高疲劳成本组占比（%）。")
        lines.append("**如何指导 next_plan（训练量）**：若 median_quality_sets 明显小于你当前常做的工作组数，优先减少该动作单次组数或把组数分摊到更多训练日；若 median_fatigue_cost_rate 长期偏高（例如≥30%）或 median_high_fatigue_sets 偏多，说明同等训练量带来的疲劳成本偏高，可先下调单次量/提高RIR/调整次数范围，再考虑加量。")
        if quality_week_summary is None or quality_week_summary.empty:
            lines.append("(本周无可用数据或本周未训练该动作) ")
        else:
            q_cols = [
                "muscle_leaf",
                "exercise_key",
                "sessions",
                "median_quality_sets",
            ]
            if "median_effective_sets" in quality_week_summary.columns:
                q_cols.append("median_effective_sets")
            q_cols += [
                "median_total_sets",
                "mean_first_below_set",
            ]
            if "median_high_fatigue_sets" in quality_week_summary.columns:
                q_cols.append("median_high_fatigue_sets")
            if "median_fatigue_cost_rate" in quality_week_summary.columns:
                q_cols.append("median_fatigue_cost_rate")
            # Optional signal-rate medians
            for c in ["median_limiter1_rate", "median_limiter2_rate", "median_speed2_rate", "median_tec1p_rate", "median_tec2_rate"]:
                if c in quality_week_summary.columns:
                    q_cols.append(c)
            q_cols.append("best_e1rm_median")

            lines.extend(_md_table(
                quality_week_summary,
                cols=q_cols,
                max_rows=20,
            ))

        # (2) Position effect summary
        lines.append("")
        lines.append("### 2) 课内动作位置效应（训练量分配/动作数上限的线索，近16周）")
        lines.append("口径：把每个训练日按动作首次出现顺序编号 position=1,2,3…；统计不同 position 上的表现偏移（pct_change，相对 rolling baseline）。")
        lines.append("单位：mean/median_pct_change 以 % 表示（正值=比常态更好，负值=比常态更差）。")
        lines.append("**如何指导 next_plan（训练量分配）**：该统计回答‘第几个动作位置仍适合作为主要进步载体？’——若从某个 position 开始长期均值显著为负，说明该位置更容易处于低输出/高疲劳状态：可将主要进步动作集中在更靠前的位置，把后位动作更多设计为补充/泵感/低风险工作；或把当日动作数拆分到更多训练日。注意：position≥4 往往样本量更小，需结合 n_sessions 与动作类型一致性，避免选择偏差。")
        if pos_summary is None or pos_summary.empty:
            lines.append("(无数据)")
        else:
            lines.extend(_md_table(
                pos_summary,
                cols=["position", "mean_pct_change", "median_pct_change", "n_sessions", "n_exercises"],
                max_rows=30,
            ))
            # Heuristic recommendation: first position where mean becomes clearly negative
            try:
                rec_k = None
                if "mean_pct_change" in pos_summary.columns:
                    ms = pos_summary.sort_values("position").reset_index(drop=True)
                    for i in range(len(ms)):
                        mval = float(ms.loc[i, "mean_pct_change"])
                        if mval <= -3.0:  # -3% threshold
                            rec_k = int(ms.loc[i, "position"]) - 1
                            break
                if rec_k is not None and rec_k >= 1:
                    lines.append("")
                    lines.append(f"**启发式建议**：从 position≈{rec_k+1} 开始长期均值偏移明显为负（≤-3%），可暂将“主要进步动作位数”视为 **≈{rec_k} 个**（仅作诊断提示，不自动改计划）。")
            except Exception:
                pass

        # (3) Recovery interval response
        lines.append("")
        lines.append("### 3) 训练间隔响应（频率调整的证据，近16周）")
        lines.append("口径：对每个 exercise，按相邻两次训练的间隔天数 delta_days 分箱（1-2/3-4/5-7/8-14/15+），统计下一次训练的 median_pct_change（%）。")
        lines.append("解释：若短间隔箱持续为负而长间隔箱为正，可能提示频率偏高或单次刺激偏大；反之可能提示频率偏低或单次刺激偏小（需结合疲劳与训练量一起判断）。")
        lines.append("**如何指导 next_plan（频率）**：把不同 delta_bin 的 median_pct_change 视为‘恢复到可进步状态’的经验曲线：若 1-2 天区间长期为负而 3-4/5-7 转正，说明短间隔更可能恢复不足，可降低频率或降低单次训练量；若 5-7 仍明显为正且 1-2 接近0，可能提示频率偏低或刺激偏小，可提高频率或在保持频率下增加高质量组数。务必同时参考动作内高质量组数，避免只靠频率做错误归因。")
        if interval_summary is None or interval_summary.empty:
            lines.append("(无数据)")
        else:
            # show only muscle_leafs that appear in this week's assessment if possible
            try:
                week_muscles = list((assessment.get("muscles") or {}).keys())
                it = interval_summary.copy()
                if week_muscles and "muscle_leaf" in it.columns:
                    it = it[it["muscle_leaf"].isin(week_muscles)].copy()
                lines.extend(_md_table(
                    it,
                    cols=["muscle_leaf", "exercise_key", "delta_bin", "median_pct_change", "n"],
                    max_rows=40,
                ))
            except Exception:
                lines.extend(_md_table(
                    interval_summary,
                    cols=["muscle_leaf", "exercise_key", "delta_bin", "median_pct_change", "n"],
                    max_rows=40,
                ))

        lines.append("")
        lines.append(f"原始诊断数据已输出到：`{diags_dir.relative_to(out_dir).as_posix()}`（CSV，可用于复核与二次分析）。")

    lines.append("")
    lines.append("## 建议（next_plan）")
    lines.append("```yaml")
    lines.append(yaml.safe_dump(plan, allow_unicode=True, sort_keys=False).rstrip())
    lines.append("```")

    report_path.write_text("\n".join(lines), encoding="utf-8")
    plan_path.write_text(yaml.safe_dump(plan, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return report_path, plan_path
