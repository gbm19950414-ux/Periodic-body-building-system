#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
生成“每日 e1RM 输出质量（核心评分）”的时间序列 CSV，并在此基础上做：
- 3天循环（Cycle）聚合：只聚合质量（quality）
- 按周（Week）聚合：只聚合质量（quality）

本版本采用“路线 A”：
- 不再在本脚本中计算 e1RM；
- 直接读取 000/001/… 已经生成的 daily_exercise_e1rm.csv，
  以其中的日级动作 e1RM（例如 e1rm_p80 或 e1rm_best）作为输入。

评分模型：
- 输出质量（0~100）：今天做过的每个动作的 “今日 e1RM / 历史最佳 e1RM”
  求平均（单项封顶 1.05、天级再截到 1.0），再 ×100 得到当日分数。
- 不计算任何成本/恢复惩罚；仅绘制质量（quality）的日级、Cycle、Week 折线图。

默认假定 daily_exercise_e1rm.csv 的位置为：
- GBM: 03_reports/diagnosis/GBM/daily_exercise_e1rm.csv
- YL : 03_reports/diagnosis/YL/daily_exercise_e1rm.csv

可以通过命令行参数 --gbm-e1rm / --yl-e1rm 覆盖。
"""

# ========================= 通用 YAML / 日期工具 =========================

from __future__ import annotations
import argparse
from pathlib import Path
import sys
import pandas as pd
from pandas.api.types import is_numeric_dtype
import yaml
import matplotlib.pyplot as plt


# ========================= 通用 YAML / 日期工具 =========================

def load_yaml_any(path: Path):
    if not path.exists():
        raise FileNotFoundError(f"YAML 文件不存在: {path}")
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _safe_date_to_str(x) -> str | None:
    if not x:
        return None
    try:
        return pd.to_datetime(x).date().isoformat()
    except Exception:
        return None


# ==== 取消训练日加载工具 ====


def load_canceled_days(path: Path) -> set[str]:
    """从可选的 YAML 文件加载取消训练的日期列表，返回 ISO 日期字符串集合。支持两种结构：
    1) ["2025-11-01", "2025-11-03", ...]
    2) {"canceled": ["2025-11-01", ...]}
    文件不存在则返回空集合。
    """
    if not path or not isinstance(path, Path) or not path.exists():
        return set()
    data = load_yaml_any(path)
    dates: list[str] = []
    if isinstance(data, list):
        dates = [d for d in data if isinstance(d, str)]
    elif isinstance(data, dict):
        arr = data.get("canceled")
        if isinstance(arr, list):
            dates = [d for d in arr if isinstance(d, str)]
    out = set()
    for d in dates:
        s = _safe_date_to_str(d)
        if s:
            out.add(s)
    return out


# ========================= 身体参数加载与通用聚合封装 =========================

def load_body_params_xlsx(xlsx_path: Path) -> pd.DataFrame:
    """从身体参数 Excel 中读取 date 与各项指标。
    要求至少包含一列 'date'，其余数值列可包括：
    - bodyweight
    - Abdominal fat thickness
    """
    if not xlsx_path.exists():
        raise FileNotFoundError(f"身体参数文件不存在: {xlsx_path}")

    df = pd.read_excel(xlsx_path)

    if "date" not in df.columns:
        raise ValueError(f"{xlsx_path} 中找不到 'date' 列")

    # 规范化 date 为 ISO 字符串
    # 兼容两种情况：
    # 1) Excel 日期以数值存储（serial number，如 45678）；
    # 2) 字符串日期（如 "10/10/25"）。
    if is_numeric_dtype(df["date"]):
        # 视为 Excel 序列日期：以 1899-12-30 为 origin，单位为天
        df["date"] = pd.to_datetime(df["date"], origin="1899-12-30", unit="D", errors="coerce")
    else:
        # 字符串日期：交给 pandas 自动解析
        df["date"] = pd.to_datetime(df["date"], errors="coerce")

    df = df[df["date"].notna()].copy()
    df["date"] = df["date"].dt.date.astype(str)

    # 只保留 date + 已知指标列（如果存在）
    keep_cols = ["date"]
    for col in ["bodyweight", "Abdominal fat thickness"]:
        if col in df.columns:
            keep_cols.append(col)

    df = df[keep_cols].copy()

    if df.empty:
        print(f"[WARN] 身体参数表为空或不包含已知指标列: {xlsx_path}", file=sys.stderr)

    return df


def build_timeseries_for_metric(
    df_body: pd.DataFrame,
    metric_col: str,
    build_cycle_fn,
    build_week_fn,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """将身体参数中的某一列指标（例如 bodyweight）走与质量相同的日/Cycle/Week 聚合流程。

    逻辑：
    - df_body 中取出 date + metric_col；
    - 将 metric_col 重命名为 'quality'；
    - 调用已有的 build_cycle_eval / build_week_eval；
    - 再把 'quality' 列名改回 metric_col。
    """
    if metric_col not in df_body.columns:
        raise ValueError(f"身体参数表中未找到列: {metric_col}")

    # 1. 日级
    df_daily = df_body[["date", metric_col]].dropna(subset=[metric_col]).copy()
    if df_daily.empty:
        # 构造空表占位
        df_daily_metric = pd.DataFrame(columns=["date", metric_col])
        df_cycle_metric = pd.DataFrame(
            columns=[
                "year",
                "week",
                "cycle",
                "cycle_key",
                "cycle_end_date",
                "days_in_cycle",
                "coverage_ratio",
                metric_col,
            ]
        )
        df_week_metric = pd.DataFrame(
            columns=["year", "week", "week_key", "week_start", metric_col]
        )
        return df_daily_metric, df_cycle_metric, df_week_metric

    df_daily_q = df_daily.rename(columns={metric_col: "quality"})

    # 2. Cycle / Week 聚合（复用已有逻辑）
    df_cycle_q = build_cycle_fn(df_daily_q)
    df_week_q = build_week_fn(df_cycle_q)

    # 3. 将 quality 列名改回指标名
    df_daily_metric = df_daily_q.rename(columns={"quality": metric_col})
    df_cycle_metric = df_cycle_q.rename(columns={"quality": metric_col})
    df_week_metric = df_week_q.rename(columns={"quality": metric_col})

    return df_daily_metric, df_cycle_metric, df_week_metric


# ========================= e1RM 日级 CSV 读取与检测 =========================

def load_daily_e1rm_csv(csv_path: Path) -> tuple[pd.DataFrame, str, str]:
    """读取 daily_exercise_e1rm.csv，并自动检测：
    - 动作名称列（name_col）：优先 name_cn > name > exercise
    - e1RM 列（e1rm_col）：优先 e1rm_p80 > e1rm_best > e1rm

    返回 (df, name_col, e1rm_col)。
    """
    if not csv_path.exists():
        raise FileNotFoundError(f"daily_exercise_e1rm.csv 不存在: {csv_path}")

    df = pd.read_csv(csv_path)

    if "date" not in df.columns:
        raise ValueError(f"{csv_path} 中找不到 'date' 列")

    # 规范化 date 为 ISO 字符串
    df["date"] = [
        _safe_date_to_str(d) or ""
        for d in df["date"].tolist()
    ]
    df = df[df["date"] != ""].copy().reset_index(drop=True)

    # 自动检测动作名列
    name_col = None
    for c in ["name_cn", "name", "exercise"]:
        if c in df.columns:
            name_col = c
            break
    if not name_col:
        raise ValueError(f"{csv_path} 中未找到动作名称列（期望 name_cn / name / exercise）")

    # 自动检测 e1RM 列
    e1rm_col = None
    candidates = [
        "e1rm_p80", "e1RM_p80",
        "e1rm_best", "e1RM_best",
        "e1rm", "e1RM",
    ]
    for c in candidates:
        if c in df.columns:
            e1rm_col = c
            break
    if not e1rm_col:
        raise ValueError(
            f"{csv_path} 中未找到 e1RM 列（期望 e1rm_p80/e1rm_best/e1rm 等）"
        )

    # 确保 e1rm 是浮点数
    df[e1rm_col] = pd.to_numeric(df[e1rm_col], errors="coerce")
    df = df[df[e1rm_col].notna()].copy().reset_index(drop=True)

    return df, name_col, e1rm_col


def _iter_dates_from_df(
    df: pd.DataFrame,
    date_from: str | None,
    date_to: str | None,
    canceled_days: set[str] | None = None,
) -> list[str]:
    """从 daily_exercise_e1rm 的 DataFrame 中抽取所有涉及到的日期，
    并合并 canceled_days，返回排序后的日期列表（字符串）。"""
    dates = set()
    for d in df["date"].tolist():
        s = _safe_date_to_str(d)
        if s:
            dates.add(s)
    if canceled_days:
        for d in canceled_days:
            s = _safe_date_to_str(d)
            if s:
                dates.add(s)
    if not dates:
        return []
    s = sorted(dates)
    if date_from:
        s = [x for x in s if x >= date_from]
    if date_to:
        s = [x for x in s if x <= date_to]
    return s


# ========================= 日级质量评估（基于 e1RM CSV） =========================

def evaluate_training_day_from_df(
    df_all: pd.DataFrame,
    name_col: str,
    e1rm_col: str,
    date_str: str,
) -> dict:
    """基于 daily_exercise_e1rm 的汇总数据评估某一天的“输出质量”。

    逻辑：
    - 对 df_all 中所有记录：按 name_col 计算历史最佳 e1rm_col 及其日期；
    - 对指定 date_str：计算这一天每个动作的 e1RM（取该天的最大值）；
    - ratio = today / hist_best，第一次做动作则 ratio=1；单项 ratio 封顶 1.05；
    - 当天所有动作 ratio 取平均，封顶 1.0 → quality_score = ratio * 100。

    返回：
    {
        "date": date_str,
        "quality_score": float,
        "performance_details": [
            {
                "name": str,
                "today_e1rm": float,
                "hist_best_e1rm": float | None,
                "hist_best_date": str | None,
                "ratio": float,
            }, ...
        ],
    }
    """
    # 全历史：每个动作的历史最佳 e1RM（以及对应日期）
    hist_best_map: dict[str, tuple[float, str | None]] = {}
    for nm, sub in df_all.groupby(name_col):
        sub = sub[["date", e1rm_col]].dropna(subset=[e1rm_col])
        if sub.empty:
            continue
        # 找到 e1rm 最大值所在行
        idx = sub[e1rm_col].idxmax()
        best = float(sub.loc[idx, e1rm_col])
        bdate = _safe_date_to_str(sub.loc[idx, "date"])
        hist_best_map[str(nm)] = (best, bdate)

    # 当天：每个动作的最佳 e1RM
    today = df_all[df_all["date"] == date_str]
    if today.empty:
        return {
            "date": date_str,
            "quality_score": 0.0,
            "performance_details": [],
        }

    today_best = {}
    for nm, sub in today.groupby(name_col):
        sub = sub[[e1rm_col]].dropna(subset=[e1rm_col])
        if sub.empty:
            continue
        best_today = float(sub[e1rm_col].max())
        today_best[str(nm)] = best_today

    details: list[dict] = []
    ratios: list[float] = []

    for nm, today_e in today_best.items():
        hist_best = None
        hist_best_date = None
        if nm in hist_best_map:
            hist_best, hist_best_date = hist_best_map[nm]

        if hist_best is None or hist_best <= 0:
            ratio = 1.0
        else:
            ratio = today_e / hist_best
            if ratio > 1.05:
                ratio = 1.05

        details.append(
            {
                "name": nm,
                "today_e1rm": today_e,
                "hist_best_e1rm": hist_best,
                "hist_best_date": hist_best_date,
                "ratio": ratio,
            }
        )
        ratios.append(ratio)

    if not ratios:
        quality_score = 0.0
    else:
        perf_ratio = sum(ratios) / len(ratios)
        if perf_ratio > 1.0:
            perf_ratio = 1.0
        quality_score = round(perf_ratio * 100.0, 2)

    return {
        "date": date_str,
        "quality_score": quality_score,
        "performance_details": details,
    }


def build_daily_eval_from_e1rm_csv(
    csv_path: Path,
    date_from: str | None,
    date_to: str | None,
    canceled_days: set[str] | None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """从 daily_exercise_e1rm.csv 构建：
    - df_daily: 每日质量 time series
    - df_detail: 每日 × 动作 明细表
    """
    df_all, name_col, e1rm_col = load_daily_e1rm_csv(csv_path)
    dates = _iter_dates_from_df(df_all, date_from, date_to, canceled_days)

    rows_daily = []
    rows_detail = []

    for d in dates:
        ev = evaluate_training_day_from_df(df_all, name_col, e1rm_col, d)
        rows_daily.append({"date": ev["date"], "quality": ev["quality_score"]})
        for it in ev.get("performance_details", []) or []:
            rows_detail.append(
                {
                    "date": ev["date"],
                    "name": it.get("name"),
                    "today_best_e1rm": it.get("today_e1rm"),
                    "hist_best_e1rm": it.get("hist_best_e1rm"),
                    "hist_best_date": it.get("hist_best_date"),
                    "ratio": it.get("ratio"),
                }
            )

    if rows_daily:
        df_daily = pd.DataFrame(rows_daily).sort_values("date").reset_index(drop=True)
    else:
        df_daily = pd.DataFrame(columns=["date", "quality"])

    if rows_detail:
        df_detail = (
            pd.DataFrame(rows_detail)
            .sort_values(["date", "name"])
            .reset_index(drop=True)
        )
    else:
        df_detail = pd.DataFrame(
            columns=["date", "name", "today_best_e1rm", "hist_best_e1rm", "hist_best_date", "ratio"]
        )

    return df_daily, df_detail


# ========================= 循环/周 聚合 =========================

def _assign_cycle_id(dt: pd.Timestamp) -> tuple[int, int, int]:
    """给定日期，返回 (ISO年, ISO周, cycle_idx)。
    约定：Mon–Wed -> C1；Thu–Sun -> C2（把周日并入C2，便于周内闭环）。"""
    if pd.isna(dt):
        return (0, 0, 0)
    iso = dt.isocalendar()
    dow = dt.weekday()  # Mon=0 ... Sun=6
    cycle_idx = 1 if dow in (0, 1, 2) else 2
    return (int(iso.year), int(iso.week), int(cycle_idx))


def build_cycle_eval(df_daily: pd.DataFrame) -> pd.DataFrame:
    if df_daily.empty:
        return pd.DataFrame(
            columns=[
                "year",
                "week",
                "cycle",
                "cycle_key",
                "cycle_end_date",
                "days_in_cycle",
                "coverage_ratio",
                "quality",
            ]
        )

    d = df_daily.copy()
    d["date_dt"] = pd.to_datetime(d["date"], errors="coerce")
    d = d[d["date_dt"].notna()].copy()

    ywkcyc = d["date_dt"].map(_assign_cycle_id)
    d["year"] = [t[0] for t in ywkcyc]
    d["week"] = [t[1] for t in ywkcyc]
    d["cycle"] = [t[2] for t in ywkcyc]
    d["cycle_key"] = d.apply(
        lambda r: f"{int(r['year'])}-W{int(r['week']):02d}-C{int(r['cycle'])}", axis=1
    )

    agg = []
    for (y, w, c), sub in d.groupby(["year", "week", "cycle"], dropna=True):
        sub = sub.sort_values("date_dt")
        days_in_cycle = int(sub["date"].nunique())
        coverage = min(1.0, days_in_cycle / 3.0)
        quality = float(
            pd.to_numeric(sub["quality"], errors="coerce").mean()
        ) if not sub.empty else 0.0
        end_date = sub["date_dt"].max().date().isoformat()
        agg.append(
            {
                "year": int(y),
                "week": int(w),
                "cycle": int(c),
                "cycle_key": f"{int(y)}-W{int(w):02d}-C{int(c)}",
                "cycle_end_date": end_date,
                "days_in_cycle": days_in_cycle,
                "coverage_ratio": round(coverage, 2),
                "quality": round(quality, 2),
            }
        )
    return (
        pd.DataFrame(agg)
        .sort_values(["year", "week", "cycle"])
        .reset_index(drop=True)
    )


def save_cycle_timeseries_outputs(df_cycle: pd.DataFrame, outdir: Path):
    ts_dir = outdir / "timeseries"
    ts_dir.mkdir(parents=True, exist_ok=True)
    csv_path = ts_dir / "cycle_eval.csv"
    df_cycle.to_csv(csv_path, index=False)
    return csv_path


def build_week_eval(df_cycle: pd.DataFrame) -> pd.DataFrame:
    if df_cycle.empty:
        return pd.DataFrame(columns=["year", "week", "week_key", "week_start", "quality"])

    def _week_start_from_any_date(d: str) -> str | None:
        ts = pd.to_datetime(d, errors="coerce")
        if pd.isna(ts):
            return None
        return (ts - pd.Timedelta(days=int(ts.weekday()))).date().isoformat()

    agg = []
    for (y, w), sub in df_cycle.groupby(["year", "week"], dropna=True):
        q = float(
            pd.to_numeric(sub["quality"], errors="coerce").mean()
        ) if not sub.empty else 0.0
        any_end = sub["cycle_end_date"].iloc[-1]
        week_start = _week_start_from_any_date(any_end)
        agg.append(
            {
                "year": int(y),
                "week": int(w),
                "week_key": f"{int(y)}-W{int(w):02d}",
                "week_start": week_start,
                "quality": round(q, 2),
            }
        )
    return (
        pd.DataFrame(agg)
        .sort_values(["year", "week"])
        .reset_index(drop=True)
    )


def save_week_timeseries_outputs(df_week: pd.DataFrame, outdir: Path):
    ts_dir = outdir / "timeseries"
    ts_dir.mkdir(parents=True, exist_ok=True)
    csv_path = ts_dir / "week_eval.csv"
    df_week.to_csv(csv_path, index=False)
    return csv_path

# ========================= 绘图（仅质量） =========================


def save_daily_quality_plot(df_daily: pd.DataFrame, outdir: Path):
    """保存日级质量折线图：x=日期，y=quality。"""
    ts_dir = outdir / "timeseries"
    ts_dir.mkdir(parents=True, exist_ok=True)
    png_path = ts_dir / "daily_eval.png"

    if df_daily.empty:
        # 生成空图占位
        plt.figure(figsize=(10, 4))
        plt.title("Daily Quality (empty)")
        plt.savefig(png_path, bbox_inches="tight")
        plt.close()
        return png_path

    d = df_daily.copy()
    d["date_dt"] = pd.to_datetime(d["date"], errors="coerce")
    d = d[d["date_dt"].notna()].copy().sort_values("date_dt")

    plt.figure(figsize=(12, 4))
    plt.plot(d["date_dt"], d["quality"], marker="o")
    plt.title("Daily Quality")
    plt.xlabel("Date")
    plt.ylabel("Quality (0-100)")
    plt.xticks(rotation=45, ha="right")
    plt.ylim(0, 100)
    plt.grid(True, axis="y", linestyle=":", linewidth=0.5)
    plt.tight_layout()
    plt.savefig(png_path, bbox_inches="tight")
    plt.close()
    return png_path


def save_cycle_quality_plot(df_cycle: pd.DataFrame, outdir: Path):
    """保存 Cycle 质量折线图：x=cycle_key，y=quality。"""
    ts_dir = outdir / "timeseries"
    ts_dir.mkdir(parents=True, exist_ok=True)
    png_path = ts_dir / "cycle_eval.png"

    if df_cycle.empty:
        plt.figure(figsize=(10, 4))
        plt.title("Cycle Quality (empty)")
        plt.savefig(png_path, bbox_inches="tight")
        plt.close()
        return png_path

    d = df_cycle.copy().sort_values(["year", "week", "cycle"]).reset_index(drop=True)
    x = d["cycle_key"].tolist()
    y = d["quality"].tolist()

    plt.figure(figsize=(12, 4))
    plt.plot(range(len(x)), y, marker="o")
    plt.title("Cycle Quality")
    plt.xlabel("Cycle")
    plt.ylabel("Quality (0-100)")
    plt.xticks(ticks=range(len(x)), labels=x, rotation=45, ha="right")
    plt.ylim(0, 100)
    plt.grid(True, axis="y", linestyle=":", linewidth=0.5)
    plt.tight_layout()
    plt.savefig(png_path, bbox_inches="tight")
    plt.close()
    return png_path



def save_week_quality_plot(df_week: pd.DataFrame, outdir: Path):
    """保存 Week 质量折线图：x=week_key，y=quality。"""
    ts_dir = outdir / "timeseries"
    ts_dir.mkdir(parents=True, exist_ok=True)
    png_path = ts_dir / "week_eval.png"

    if df_week.empty:
        plt.figure(figsize=(10, 4))
        plt.title("Week Quality (empty)")
        plt.savefig(png_path, bbox_inches="tight")
        plt.close()
        return png_path

    d = df_week.copy().sort_values(["year", "week"]).reset_index(drop=True)
    x = d["week_key"].tolist()
    y = d["quality"].tolist()

    plt.figure(figsize=(12, 4))
    plt.plot(range(len(x)), y, marker="o")
    plt.title("Week Quality")
    plt.xlabel("Week")
    plt.ylabel("Quality (0-100)")
    plt.xticks(ticks=range(len(x)), labels=x, rotation=45, ha="right")
    plt.ylim(0, 100)
    plt.grid(True, axis="y", linestyle=":", linewidth=0.5)
    plt.tight_layout()
    plt.savefig(png_path, bbox_inches="tight")
    plt.close()
    return png_path

# ========================= 绘图（身体参数指标） =========================


def save_metric_daily_plot(
    df_daily: pd.DataFrame, outdir: Path, metric_col: str, prefix: str
):
    """保存日级身体参数折线图：x=日期，y=metric_col。"""
    ts_dir = outdir / "timeseries"
    ts_dir.mkdir(parents=True, exist_ok=True)
    png_path = ts_dir / f"{prefix}_daily_{metric_col}.png"

    if df_daily.empty:
        plt.figure(figsize=(10, 4))
        plt.title(f"Daily {metric_col} (empty)")
        plt.savefig(png_path, bbox_inches="tight")
        plt.close()
        return png_path

    d = df_daily.copy()
    d["date_dt"] = pd.to_datetime(d["date"], errors="coerce")
    d = d[d["date_dt"].notna()].copy().sort_values("date_dt")

    plt.figure(figsize=(12, 4))
    plt.plot(d["date_dt"], d[metric_col], marker="o")
    plt.title(f"Daily {metric_col}")
    plt.xlabel("Date")
    plt.ylabel(metric_col)
    plt.xticks(rotation=45, ha="right")
    plt.grid(True, axis="y", linestyle=":", linewidth=0.5)
    plt.tight_layout()
    plt.savefig(png_path, bbox_inches="tight")
    plt.close()
    return png_path


def save_metric_cycle_plot(
    df_cycle: pd.DataFrame, outdir: Path, metric_col: str, prefix: str
):
    """保存 Cycle 级身体参数折线图：x=cycle_key，y=metric_col。"""
    ts_dir = outdir / "timeseries"
    ts_dir.mkdir(parents=True, exist_ok=True)
    png_path = ts_dir / f"{prefix}_cycle_{metric_col}.png"

    if df_cycle.empty:
        plt.figure(figsize=(10, 4))
        plt.title(f"Cycle {metric_col} (empty)")
        plt.savefig(png_path, bbox_inches="tight")
        plt.close()
        return png_path

    d = df_cycle.copy().sort_values(["year", "week", "cycle"]).reset_index(drop=True)
    x = d["cycle_key"].tolist()
    y = d[metric_col].tolist()

    plt.figure(figsize=(12, 4))
    plt.plot(range(len(x)), y, marker="o")
    plt.title(f"Cycle {metric_col}")
    plt.xlabel("Cycle")
    plt.ylabel(metric_col)
    plt.xticks(ticks=range(len(x)), labels=x, rotation=45, ha="right")
    plt.grid(True, axis="y", linestyle=":", linewidth=0.5)
    plt.tight_layout()
    plt.savefig(png_path, bbox_inches="tight")
    plt.close()
    return png_path


def save_metric_week_plot(
    df_week: pd.DataFrame, outdir: Path, metric_col: str, prefix: str
):
    """保存 Week 级身体参数折线图：x=week_key，y=metric_col。"""
    ts_dir = outdir / "timeseries"
    ts_dir.mkdir(parents=True, exist_ok=True)
    png_path = ts_dir / f"{prefix}_week_{metric_col}.png"

    if df_week.empty:
        plt.figure(figsize=(10, 4))
        plt.title(f"Week {metric_col} (empty)")
        plt.savefig(png_path, bbox_inches="tight")
        plt.close()
        return png_path

    d = df_week.copy().sort_values(["year", "week"]).reset_index(drop=True)
    x = d["week_key"].tolist()
    y = d[metric_col].tolist()

    plt.figure(figsize=(12, 4))
    plt.plot(range(len(x)), y, marker="o")
    plt.title(f"Week {metric_col}")
    plt.xlabel("Week")
    plt.ylabel(metric_col)
    plt.xticks(ticks=range(len(x)), labels=x, rotation=45, ha="right")
    plt.grid(True, axis="y", linestyle=":", linewidth=0.5)
    plt.tight_layout()
    plt.savefig(png_path, bbox_inches="tight")
    plt.close()
    return png_path

# ========================= CLI =========================

def parse_args():
    base_dir = Path("/Users/gongbaoming/Library/CloudStorage/OneDrive-个人/body_building")
    parser = argparse.ArgumentParser(
        description="生成每日 e1RM 输出质量的时间序列，并做 Cycle/Week 聚合（仅质量），基于 daily_exercise_e1rm.csv"
    )
    parser.add_argument(
        "--gbm-e1rm",
        type=Path,
        default=base_dir / "03_reports/diagnosis/GBM/daily_exercise_e1rm.csv",
        help="GBM: daily_exercise_e1rm.csv 路径（来自 e1rm_export.py）",
    )
    parser.add_argument(
        "--yl-e1rm",
        type=Path,
        default=base_dir / "03_reports/diagnosis/YL/daily_exercise_e1rm.csv",
        help="YL: daily_exercise_e1rm.csv 路径（来自 e1rm_export.py）",
    )
    parser.add_argument(
        "--gbm-body-xlsx",
        type=Path,
        default=base_dir / "01_data/GBM_身体参数.xlsx",
        help="GBM: 身体参数 Excel 路径（包含 date、bodyweight、Abdominal fat thickness 等列）",
    )
    parser.add_argument(
        "--outdir",
        type=Path,
        default=base_dir / "03_reports",
        help="输出基目录（写入 GBM/ 与 YL/ 子目录的 timeseries）",
    )
    parser.add_argument("--date-from", type=str, default=None, help="起始日期 YYYY-MM-DD（可选）")
    parser.add_argument("--date-to", type=str, default=None, help="结束日期 YYYY-MM-DD（可选）")
    parser.add_argument(
        "--canceled-yaml",
        type=Path,
        default=base_dir / "02_configs/canceled_days.yml",
        help="可选：标注取消训练的日期列表，仅用于把空白日纳入时间轴（不影响分数）",
    )
    return parser.parse_args()


def main():
    args = parse_args()

    # 输出子目录
    out_base = args.outdir
    out_gbm = out_base / "GBM"
    out_yl = out_base / "YL"

    # 取消训练日（共用）
    canceled_days = load_canceled_days(args.canceled_yaml)

    any_ran = False

    # ===== GBM 源：daily_exercise_e1rm.csv → 03_reports/GBM/timeseries =====
    if args.gbm_e1rm and args.gbm_e1rm.exists():
        try:
            df_gbm, df_gbm_det = build_daily_eval_from_e1rm_csv(
                args.gbm_e1rm,
                args.date_from,
                args.date_to,
                canceled_days,
            )
        except Exception as e:
            print(f"[ERR][GBM] 处理 {args.gbm_e1rm} 时出错: {e}", file=sys.stderr)
        else:
            ts_dir = out_gbm / "timeseries"
            ts_dir.mkdir(parents=True, exist_ok=True)

            csv_daily = ts_dir / "daily_eval.csv"
            df_gbm.to_csv(csv_daily, index=False)
            print(f"[OK][GBM] Daily quality CSV: {csv_daily}")

            png_daily = save_daily_quality_plot(df_gbm, out_gbm)
            print(f"[OK][GBM] Daily quality Plot: {png_daily}")

            csv_daily_det = ts_dir / "daily_exercise_details.csv"
            df_gbm_det.to_csv(csv_daily_det, index=False)
            print(f"[OK][GBM] Daily per-exercise details CSV: {csv_daily_det}")

            df_cycle = build_cycle_eval(df_gbm)
            csv_cycle = save_cycle_timeseries_outputs(df_cycle, out_gbm)
            print(f"[OK][GBM] Cycle quality CSV: {csv_cycle}")
            png_cycle = save_cycle_quality_plot(df_cycle, out_gbm)
            print(f"[OK][GBM] Cycle quality Plot: {png_cycle}")

            df_week = build_week_eval(df_cycle)
            csv_week = save_week_timeseries_outputs(df_week, out_gbm)
            print(f"[OK][GBM] Week quality CSV: {csv_week}")
            png_week = save_week_quality_plot(df_week, out_gbm)
            print(f"[OK][GBM] Week quality Plot: {png_week}")

            if df_gbm.empty:
                print("[WARN][GBM] 没有可用的日期/记录，请检查 daily_exercise_e1rm.csv 或日期范围。")
            any_ran = True
    else:
        print(f"[WARN][GBM] e1RM 日级文件不存在：{args.gbm_e1rm}")

    # ===== YL 源：daily_exercise_e1rm.csv → 03_reports/YL/timeseries =====
    if args.yl_e1rm and args.yl_e1rm.exists():
        try:
            df_yl, df_yl_det = build_daily_eval_from_e1rm_csv(
                args.yl_e1rm,
                args.date_from,
                args.date_to,
                canceled_days,
            )
        except Exception as e:
            print(f"[ERR][YL] 处理 {args.yl_e1rm} 时出错: {e}", file=sys.stderr)
        else:
            ts_dir = out_yl / "timeseries"
            ts_dir.mkdir(parents=True, exist_ok=True)

            csv_daily = ts_dir / "daily_eval.csv"
            df_yl.to_csv(csv_daily, index=False)
            print(f"[OK][YL] Daily quality CSV: {csv_daily}")

            png_daily = save_daily_quality_plot(df_yl, out_yl)
            print(f"[OK][YL] Daily quality Plot: {png_daily}")

            csv_daily_det = ts_dir / "daily_exercise_details.csv"
            df_yl_det.to_csv(csv_daily_det, index=False)
            print(f"[OK][YL] Daily per-exercise details CSV: {csv_daily_det}")

            df_cycle = build_cycle_eval(df_yl)
            csv_cycle = save_cycle_timeseries_outputs(df_cycle, out_yl)
            print(f"[OK][YL] Cycle quality CSV: {csv_cycle}")
            png_cycle = save_cycle_quality_plot(df_cycle, out_yl)
            print(f"[OK][YL] Cycle quality Plot: {png_cycle}")

            df_week = build_week_eval(df_cycle)
            csv_week = save_week_timeseries_outputs(df_week, out_yl)
            print(f"[OK][YL] Week quality CSV: {csv_week}")
            png_week = save_week_quality_plot(df_week, out_yl)
            print(f"[OK][YL] Week quality Plot: {png_week}")

            if df_yl.empty:
                print("[WARN][YL] 没有可用的日期/记录，请检查 daily_exercise_e1rm.csv 或日期范围。")
            any_ran = True
    else:
        print(f"[WARN][YL] e1RM 日级文件不存在：{args.yl_e1rm}")

    # ===== GBM 身体参数：01_data/GBM_身体参数.xlsx → 03_reports/GBM/timeseries =====
    if args.gbm_body_xlsx and args.gbm_body_xlsx.exists():
        try:
            df_body = load_body_params_xlsx(args.gbm_body_xlsx)
        except Exception as e:
            print(f"[ERR][GBM] 处理身体参数 {args.gbm_body_xlsx} 时出错: {e}", file=sys.stderr)
        else:
            ts_dir = out_gbm / "timeseries"
            ts_dir.mkdir(parents=True, exist_ok=True)

            # 针对每一个存在的指标列生成日/Cycle/Week 表和三张线图
            for metric in ["bodyweight", "Abdominal fat thickness"]:
                if metric not in df_body.columns:
                    continue

                try:
                    df_d, df_c, df_w = build_timeseries_for_metric(
                        df_body,
                        metric_col=metric,
                        build_cycle_fn=build_cycle_eval,
                        build_week_fn=build_week_eval,
                    )
                except Exception as e_metric:
                    print(f"[ERR][GBM] 身体参数 {metric} 聚合失败: {e_metric}", file=sys.stderr)
                    continue

                # 保存 CSV
                csv_daily_metric = ts_dir / f"body_{metric}_daily.csv"
                csv_cycle_metric = ts_dir / f"body_{metric}_cycle.csv"
                csv_week_metric = ts_dir / f"body_{metric}_week.csv"
                df_d.to_csv(csv_daily_metric, index=False)
                df_c.to_csv(csv_cycle_metric, index=False)
                df_w.to_csv(csv_week_metric, index=False)

                print(f"[OK][GBM] Body param daily CSV ({metric}): {csv_daily_metric}")
                print(f"[OK][GBM] Body param cycle CSV ({metric}): {csv_cycle_metric}")
                print(f"[OK][GBM] Body param week CSV ({metric}): {csv_week_metric}")

                # 保存三张线图
                png_daily_metric = save_metric_daily_plot(df_d, out_gbm, metric_col=metric, prefix="gbm")
                png_cycle_metric = save_metric_cycle_plot(df_c, out_gbm, metric_col=metric, prefix="gbm")
                png_week_metric = save_metric_week_plot(df_w, out_gbm, metric_col=metric, prefix="gbm")

                print(f"[OK][GBM] Body param daily Plot ({metric}): {png_daily_metric}")
                print(f"[OK][GBM] Body param cycle Plot ({metric}): {png_cycle_metric}")
                print(f"[OK][GBM] Body param week Plot ({metric}): {png_week_metric}")

            any_ran = True
    else:
        print(f"[WARN][GBM] 身体参数文件不存在：{getattr(args, 'gbm_body_xlsx', None)}")

    if not any_ran:
        print("[ERR] 两个数据源均不可用。", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())