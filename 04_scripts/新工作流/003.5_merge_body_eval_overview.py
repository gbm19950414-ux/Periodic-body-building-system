# -*- coding: utf-8 -*-
import argparse
from pathlib import Path

import pandas as pd
import matplotlib.pyplot as plt


# ----------------------- 工具函数 -----------------------

def zscore(series: pd.Series) -> pd.Series:
    """Z-score 标准化，忽略 NaN."""
    if series is None or series.empty:
        return series
    mean = series.mean()
    std = series.std()
    if std == 0 or pd.isna(std):
        return series * 0  # 所有值一样时，全部变为 0
    return (series - mean) / std


def _load_csv(path: Path):
    if not path.exists():
        return None
    df = pd.read_csv(path)
    return df


# ----------------------- 合并函数 -----------------------

def load_daily(ts_dir: Path):
    """读取 daily_eval + 身体参数 daily 并 Z-score"""
    path_eval = ts_dir / "daily_eval.csv"
    if not path_eval.exists():
        return None

    df_q = pd.read_csv(path_eval)
    if "date" not in df_q.columns or "quality" not in df_q.columns:
        return None

    df_q["date"] = pd.to_datetime(df_q["date"], errors="coerce")
    df_q = df_q[df_q["date"].notna()]
    df_q = df_q.rename(columns={"quality": "eval"})

    df = df_q[["date", "eval"]].copy()

    # Bodyweight
    bw_path = ts_dir / "body_bodyweight_daily.csv"
    if bw_path.exists():
        df_bw = pd.read_csv(bw_path)
        if "date" in df_bw.columns and "bodyweight" in df_bw.columns:
            df_bw["date"] = pd.to_datetime(df_bw["date"], errors="coerce")
            df = df.merge(df_bw[["date", "bodyweight"]], on="date", how="outer")

    # AFT
    aft_path = ts_dir / "body_Abdominal fat thickness_daily.csv"
    if aft_path.exists():
        df_aft = pd.read_csv(aft_path)
        col = "Abdominal fat thickness"
        if "date" in df_aft.columns and col in df_aft.columns:
            df_aft["date"] = pd.to_datetime(df_aft["date"], errors="coerce")
            df = df.merge(df_aft[["date", col]], on="date", how="outer")

    # Z-score
    for col in ["eval", "bodyweight", "Abdominal fat thickness"]:
        if col in df.columns:
            df[col] = zscore(df[col])

    return df.sort_values("date").reset_index(drop=True)


def load_cycle(ts_dir: Path):
    """读取 cycle_eval + 身体参数 cycle 并 Z-score"""
    path_eval = ts_dir / "cycle_eval.csv"
    if not path_eval.exists():
        return None

    df_q = pd.read_csv(path_eval)
    if "cycle_key" not in df_q.columns or "quality" not in df_q.columns:
        return None

    df_q = df_q.rename(columns={"quality": "eval"})
    sort_cols = [c for c in ["year", "week", "cycle"] if c in df_q.columns]
    df = df_q.copy()

    # Bodyweight
    bw_path = ts_dir / "body_bodyweight_cycle.csv"
    if bw_path.exists():
        df_bw = pd.read_csv(bw_path)
        if "cycle_key" in df_bw.columns and "bodyweight" in df_bw.columns:
            df = df.merge(df_bw[["cycle_key", "bodyweight"]], on="cycle_key", how="outer")

    # AFT
    aft_path = ts_dir / "body_Abdominal fat thickness_cycle.csv"
    if aft_path.exists():
        col = "Abdominal fat thickness"
        df_aft = pd.read_csv(aft_path)
        if "cycle_key" in df_aft.columns and col in df_aft.columns:
            df = df.merge(df_aft[["cycle_key", col]], on="cycle_key", how="outer")

    # 排序
    if sort_cols:
        df = df.sort_values(sort_cols).reset_index(drop=True)

    # Z-score
    for col in ["eval", "bodyweight", "Abdominal fat thickness"]:
        if col in df.columns:
            df[col] = zscore(df[col])

    return df


def load_week(ts_dir: Path):
    """读取 week_eval + 身体参数 week 并 Z-score"""
    path_eval = ts_dir / "week_eval.csv"
    if not path_eval.exists():
        return None

    df_q = pd.read_csv(path_eval)
    if "week_key" not in df_q.columns or "quality" not in df_q.columns:
        return None

    df_q = df_q.rename(columns={"quality": "eval"})
    sort_cols = [c for c in ["year", "week"] if c in df_q.columns]
    df = df_q.copy()

    # Bodyweight
    bw_path = ts_dir / "body_bodyweight_week.csv"
    if bw_path.exists():
        df_bw = pd.read_csv(bw_path)
        if "week_key" in df_bw.columns and "bodyweight" in df_bw.columns:
            df = df.merge(df_bw[["week_key", "bodyweight"]], on="week_key", how="outer")

    # AFT
    aft_path = ts_dir / "body_Abdominal fat thickness_week.csv"
    if aft_path.exists():
        col = "Abdominal fat thickness"
        df_aft = pd.read_csv(aft_path)
        if "week_key" in df_aft.columns and col in df_aft.columns:
            df = df.merge(df_aft[["week_key", col]], on="week_key", how="outer")

    if sort_cols:
        df = df.sort_values(sort_cols).reset_index(drop=True)

    # Z-score
    for col in ["eval", "bodyweight", "Abdominal fat thickness"]:
        if col in df.columns:
            df[col] = zscore(df[col])

    return df


# ----------------------- 绘图函数 -----------------------

def plot_daily(ax, df, title):
    ax.set_title(title)
    if df is None or df.empty:
        ax.text(0.5, 0.5, "No data", transform=ax.transAxes, ha="center")
        return

    # X轴：日期
    x = df["date"]
    for col, label in [
        ("bodyweight", "Bodyweight (z)"),
        ("Abdominal fat thickness", "AFT (z)"),
        ("eval", "Eval (z)"),
    ]:
        if col in df.columns:
            ax.plot(x, df[col], marker="o", label=label)

    ax.tick_params(axis="x", rotation=45)
    ax.grid(True, linestyle=":", linewidth=0.5)


def plot_cycle(ax, df, title):
    ax.set_title(title)
    if df is None or df.empty:
        ax.text(0.5, 0.5, "No data", transform=ax.transAxes, ha="center")
        return

    x = df["cycle_key"]
    for col, label in [
        ("bodyweight", "Bodyweight (z)"),
        ("Abdominal fat thickness", "AFT (z)"),
        ("eval", "Eval (z)"),
    ]:
        if col in df.columns:
            ax.plot(x, df[col], marker="o", label=label)

    ax.tick_params(axis="x", rotation=45)
    ax.grid(True, linestyle=":", linewidth=0.5)


def plot_week(ax, df, title):
    ax.set_title(title)
    if df is None or df.empty:
        ax.text(0.5, 0.5, "No data", transform=ax.transAxes, ha="center")
        return

    x = df["week_key"]
    for col, label in [
        ("bodyweight", "Bodyweight (z)"),
        ("Abdominal fat thickness", "AFT (z)"),
        ("eval", "Eval (z)"),
    ]:
        if col in df.columns:
            ax.plot(x, df[col], marker="o", label=label)

    ax.tick_params(axis="x", rotation=45)
    ax.grid(True, linestyle=":", linewidth=0.5)


# ----------------------- 主流程 -----------------------

def parse_args():
    base = Path("/Users/gongbaoming/Library/CloudStorage/OneDrive-个人/body_building")
    parser = argparse.ArgumentParser(description="Z-score 标准化后的总览图")
    parser.add_argument("--base", type=Path, default=base)
    parser.add_argument(
        "--out",
        type=Path,
        default=base / "03_reports/body_eval_overview_zscore.png",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    base = args.base

    ts_gbm = base / "03_reports/GBM/timeseries"
    ts_yl = base / "03_reports/YL/timeseries"

    gbm_d = load_daily(ts_gbm)
    gbm_c = load_cycle(ts_gbm)
    gbm_w = load_week(ts_gbm)

    yl_d = load_daily(ts_yl)
    yl_c = load_cycle(ts_yl)
    yl_w = load_week(ts_yl)

    fig, axes = plt.subplots(3, 2, figsize=(16, 9), constrained_layout=True)

    plot_daily(axes[0, 0], gbm_d, "GBM - Daily (Z-score)")
    plot_cycle(axes[1, 0], gbm_c, "GBM - Cycle (Z-score)")
    plot_week(axes[2, 0], gbm_w, "GBM - Week (Z-score)")

    plot_daily(axes[0, 1], yl_d, "YL - Daily (Z-score)")
    plot_cycle(axes[1, 1], yl_c, "YL - Cycle (Z-score)")
    plot_week(axes[2, 1], yl_w, "YL - Week (Z-score)")

    # 从第一列抽 legend
    for ax in axes[:, 0]:
        handles, labels = ax.get_legend_handles_labels()
        if handles:
            fig.legend(handles, labels, loc="lower center", ncol=3, bbox_to_anchor=(0.5, 0.01))
            break

    args.out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.out, dpi=200)
    print(f"[OK] Saved to {args.out}")


if __name__ == "__main__":
    raise SystemExit(main())