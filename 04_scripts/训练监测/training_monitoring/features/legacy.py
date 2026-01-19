# -*- coding: utf-8 -*-
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple, List, Optional

import numpy as np
import pandas as pd


import pandas as pd

def excel_serial_to_datetime(s: pd.Series) -> pd.Series:
    """
    Accepts:
    - Excel serial numbers (numeric): 45946 -> 2025-10-16
    - Already datetime64: pass-through
    - Strings: parse
    """
    # Already datetime-like
    if pd.api.types.is_datetime64_any_dtype(s):
        return pd.to_datetime(s)

    # Numeric -> Excel serial
    if pd.api.types.is_numeric_dtype(s):
        return pd.to_datetime(s, unit="D", origin="1899-12-30")

    # Otherwise treat as string/object
    return pd.to_datetime(s, errors="coerce")


def safe_float(x):
    try:
        return float(x)
    except Exception:
        return np.nan


# Parse boolean-like values from logs (Y/N, True/False, 1/0, etc.)
def safe_bool(x):
    """Parse common truthy/falsey values from logs (Y/N, True/False, 1/0, etc.)."""
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return np.nan
    if isinstance(x, (bool, np.bool_)):
        return bool(x)
    s = str(x).strip().lower()
    if s in {"y", "yes", "true", "t", "1", "ok"}:
        return True
    if s in {"n", "no", "false", "f", "0", "bad"}:
        return False
    return np.nan


def calc_e1rm_modified_epley(load: float, reps: float, alpha: float = 0.4) -> float:
    """
    修正 Epley（适用于 5-15 reps 的趋势指标）
    effective_reps = min(reps, 10) + alpha * max(reps - 10, 0)
    e1RM = load * (1 + effective_reps / 30)
    """
    if pd.isna(load) or pd.isna(reps) or reps <= 0:
        return np.nan
    r = float(reps)
    eff = min(r, 10.0) + alpha * max(r - 10.0, 0.0)
    return float(load) * (1.0 + eff / 30.0)


@dataclass
class PerfTrendConfig:
    rir_range: Tuple[float, float]
    rep_range: Tuple[float, float]
    baseline_window_days: int


def compute_standardized_performance(
    sets_df: pd.DataFrame,
    exercise_lookup: Dict[str, dict],
    cfg: PerfTrendConfig,
    alpha: float = 0.4,
) -> pd.DataFrame:
    """
    Output per-date per-exercise BEST set (by e1RM), plus baseline and pct_change.

    Returned columns include:
      - date, exercise_key, primary_muscles, secondary_muscles
      - e1rm, baseline_e1rm, pct_change
      - weight, rep, rir, rest   (from the best set)

    Required columns in sets_df:
      date, name, weight, rep, rir, rest
    """
    df = sets_df.copy()

    df["date"] = excel_serial_to_datetime(df["date"]).dt.normalize()
    df["weight"] = df["weight"].map(safe_float)
    df["rep"] = df["rep"].map(safe_float)
    df["rir"] = df["rir"].map(safe_float)
    # rest (seconds)
    if "rest" in df.columns:
        df["rest"] = df["rest"].map(safe_float)
    else:
        df["rest"] = np.nan
    # Optional per-set signals (0/1/2). If absent, keep NaN.
    if "effort_limiter" in df.columns:
        df["effort_limiter"] = df["effort_limiter"].map(safe_float)
    else:
        df["effort_limiter"] = np.nan

    if "speed_loss" in df.columns:
        df["speed_loss"] = df["speed_loss"].map(safe_float)
    else:
        df["speed_loss"] = np.nan

    # Technique flag: prefer `tec` (0/1/2). Also accept legacy `tech`.
    if "tec" in df.columns:
        df["tec"] = df["tec"].map(safe_float)
    elif "tech" in df.columns:
        df["tec"] = df["tech"].map(safe_float)
    else:
        df["tec"] = np.nan
    df["exercise_key"] = df["name"].astype(str).str.strip()

    # Leaf-muscle metadata (lists of muscle leaf ids)
    df["primary_muscles"] = df["exercise_key"].map(lambda k: (exercise_lookup.get(k) or {}).get("primary_muscles") or [])
    df["secondary_muscles"] = df["exercise_key"].map(lambda k: (exercise_lookup.get(k) or {}).get("secondary_muscles") or [])

    # filter to make comparison fair
    df = df[
        df["rir"].between(cfg.rir_range[0], cfg.rir_range[1], inclusive="both")
        & df["rep"].between(cfg.rep_range[0], cfg.rep_range[1], inclusive="both")
        & df["weight"].notna()
    ].copy()

    df["e1rm"] = [calc_e1rm_modified_epley(w, r, alpha=alpha) for w, r in zip(df["weight"], df["rep"])]

    # select BEST set per (date, exercise) by e1RM, keeping its parameters
    df = df.sort_values(["date", "exercise_key", "e1rm"], ascending=[True, True, False])
    perf = (
        df.groupby(["date", "exercise_key"], as_index=False)
        .first()
        [[
        "date","exercise_key","primary_muscles","secondary_muscles",
        "e1rm","weight","rep","rir","rest",
        "effort_limiter","speed_loss","tec",
        ]]
        .sort_values(["exercise_key", "date"])
    )

    # rolling baseline (median of previous N days, per exercise)
    perf["baseline_e1rm"] = np.nan
    for ex, g in perf.groupby("exercise_key", sort=False):
        g = g.sort_values("date").copy()
        dates = g["date"].to_numpy()
        e = g["e1rm"].to_numpy()
        baselines = []
        for i, d in enumerate(dates):
            start = d - np.timedelta64(cfg.baseline_window_days, "D")
            mask = (dates >= start) & (dates < d)  # exclude current row
            vals = e[mask]
            baselines.append(np.nanmedian(vals) if len(vals) else np.nan)
        perf.loc[g.index, "baseline_e1rm"] = baselines

    perf["pct_change"] = perf["e1rm"] / perf["baseline_e1rm"] - 1.0
    return perf


def weekly_aggregate(perf: pd.DataFrame) -> pd.DataFrame:
    """Aggregate per-exercise weekly median pct_change (week starts Monday), carrying leaf-muscle metadata."""
    p = perf.copy()
    p["week_start"] = p["date"] - pd.to_timedelta(p["date"].dt.weekday, unit="D")
    wk = (
        p.groupby(["week_start", "exercise_key"], as_index=False)
        .agg(
            pct_change=("pct_change", "median"),
            primary_muscles=("primary_muscles", "first"),
            secondary_muscles=("secondary_muscles", "first"),
        )
        .sort_values(["week_start", "exercise_key"])
    )
    return wk


# ---------------------------
# Diagnostics (MVP additions)
# ---------------------------

@dataclass
class DiagnosticsConfig:
    """Config for diagnostic indicators.

    Notes:
    - `quality_drop_ratio`: define "high-quality" sets as e1RM >= best_e1rm * ratio.
    - `position_lookback_days`: compute position effect over the most recent N days.
    - `recovery_lookback_days`: compute interval response over the most recent N days.
    """

    quality_drop_ratio: float = 0.85
    position_lookback_days: int = 112
    recovery_lookback_days: int = 112


def _ensure_datetime_date_col(df: pd.DataFrame, col: str = "date") -> pd.Series:
    s = df[col]
    # Support both excel serial and already-datetime
    if np.issubdtype(s.dtype, np.number):
        return excel_serial_to_datetime(s).dt.normalize()
    return pd.to_datetime(s).dt.normalize()


def compute_quality_sets_per_exercise(
    sets_df: pd.DataFrame,
    exercise_lookup: Dict[str, dict],
    cfg: PerfTrendConfig,
    alpha: float = 0.4,
    quality_drop_ratio: float = 0.85,
) -> pd.DataFrame:
    """Estimate per-session "high-quality" set count for each exercise.

    Definition (per date + exercise_key):
    - Compute set-level e1RM (modified Epley) for sets within cfg filters.
    - Let best_e1rm be the max e1RM that day for that exercise.
    - A set is "high-quality" if e1RM >= best_e1rm * quality_drop_ratio.

    Returns columns:
      date, exercise_key, bodypart,
      best_e1rm, quality_sets, total_sets,
      first_below_set_index (1-based; NaN if never below)
    """
    if sets_df is None or sets_df.empty:
        return pd.DataFrame(columns=[
            "date",
            "exercise_key",
            "primary_muscles",
            "secondary_muscles",
            "best_e1rm",
            "quality_sets",
            "effective_sets",
            "total_sets",
            "first_below_set_index",
            "high_fatigue_sets",
            "fatigue_cost_rate",
            "limiter1_rate",
            "limiter2_rate",
            "speed2_rate",
            "tec1p_rate",
            "tec2_rate",
        ])

    df = sets_df.copy()
    df["date"] = _ensure_datetime_date_col(df, "date")
    df["weight"] = df["weight"].map(safe_float)
    df["rep"] = df["rep"].map(safe_float)
    df["rir"] = df["rir"].map(safe_float)
    if "rest" in df.columns:
        df["rest"] = df["rest"].map(safe_float)
    else:
        df["rest"] = np.nan

    # Optional set-level signals (may be absent)
    # Technique flag: prefer `tec` (0/1/2). Also accept legacy `tech`.
    if "tec" in df.columns:
        df["tec"] = df["tec"].map(safe_float)
    elif "tech" in df.columns:
        df["tec"] = df["tech"].map(safe_float)
    else:
        df["tec"] = np.nan

    if "speed_loss" in df.columns:
        df["speed_loss"] = df["speed_loss"].map(safe_float)
    else:
        df["speed_loss"] = np.nan

    if "effort_limiter" in df.columns:
        df["effort_limiter"] = df["effort_limiter"].map(safe_float)
    else:
        df["effort_limiter"] = np.nan

    if "rom_ok" in df.columns:
        df["rom_ok"] = df["rom_ok"].map(safe_bool)
    else:
        df["rom_ok"] = np.nan

    df["exercise_key"] = df["name"].astype(str).str.strip()
    df["primary_muscles"] = df["exercise_key"].map(lambda k: (exercise_lookup.get(k) or {}).get("primary_muscles") or [])
    df["secondary_muscles"] = df["exercise_key"].map(lambda k: (exercise_lookup.get(k) or {}).get("secondary_muscles") or [])

    # Fair comparison: same filters as perf
    df = df[
        df["rir"].between(cfg.rir_range[0], cfg.rir_range[1], inclusive="both")
        & df["rep"].between(cfg.rep_range[0], cfg.rep_range[1], inclusive="both")
        & df["weight"].notna()
    ].copy()

    # Effective-set gating (only applied when signals exist):
    # - tech <= 1 (0/1 allowed)
    # - rom_ok must be True if provided
    tech_ok = df["tec"].isna() | (df["tec"] <= 1)
    rom_ok = df["rom_ok"].isna() | (df["rom_ok"] == True)
    df["effective_set"] = (tech_ok & rom_ok)

    # High fatigue cost proxy (only applied when signals exist):
    # - speed_loss >= 2 OR effort_limiter == 2 OR tech >= 2 OR rom_ok is False
    sl_hi = (~df["speed_loss"].isna()) & (df["speed_loss"] >= 2)
    el_hi = (~df["effort_limiter"].isna()) & (df["effort_limiter"] >= 2)
    tec_hi = (~df["tec"].isna()) & (df["tec"] >= 2)
    rom_bad = (~df["rom_ok"].isna()) & (df["rom_ok"] == False)
    df["high_fatigue_set"] = (sl_hi | el_hi | tec_hi | rom_bad)

    if df.empty:
        return pd.DataFrame(columns=[
            "date",
            "exercise_key",
            "primary_muscles",
            "secondary_muscles",
            "best_e1rm",
            "quality_sets",
            "effective_sets",
            "total_sets",
            "first_below_set_index",
            "high_fatigue_sets",
            "fatigue_cost_rate",
            "limiter1_rate",
            "limiter2_rate",
            "speed2_rate",
            "tec1p_rate",
            "tec2_rate",
        ])

    # Preserve within-day order for "set index" heuristics
    df["_row_order"] = np.arange(len(df))
    df = df.sort_values(["date", "exercise_key", "_row_order"]).copy()

    df["e1rm"] = [calc_e1rm_modified_epley(w, r, alpha=alpha) for w, r in zip(df["weight"], df["rep"]) ]

    out_rows: List[dict] = []
    for (d, ex), g in df.groupby(["date", "exercise_key"], sort=False):
        g = g.sort_values("_row_order")
        best = np.nanmax(g["e1rm"].to_numpy())
        if not np.isfinite(best) or best <= 0:
            continue
        thr = best * float(quality_drop_ratio)
        total = int(len(g))

        eff_flags = g["effective_set"].to_numpy()
        effective_sets = int(np.nansum(eff_flags))

        quality_flags = ((g["e1rm"] >= thr) & (g["effective_set"] == True)).to_numpy()
        q_sets = int(np.nansum(quality_flags))

        # first set index (1-based) where set is NOT high-quality (by our definition)
        first_below = np.where(~quality_flags)[0]
        first_below_idx = float(first_below[0] + 1) if len(first_below) else np.nan

        hf_flags = g["high_fatigue_set"].to_numpy()
        high_fatigue_sets = int(np.nansum(hf_flags))
        fatigue_cost_rate = float(high_fatigue_sets / total) if total > 0 else np.nan
        # Per-session signal rates (0/1/2 coded columns)
        # effort_limiter: 1=muscle-limited, 2=system/neural-limited
        el = g["effort_limiter"].to_numpy()
        limiter1_rate = float(np.nanmean(el == 1)) if total > 0 else np.nan
        limiter2_rate = float(np.nanmean(el == 2)) if total > 0 else np.nan

        sl = g["speed_loss"].to_numpy()
        speed2_rate = float(np.nanmean(sl >= 2)) if total > 0 else np.nan

        tc = g["tec"].to_numpy()
        tec1p_rate = float(np.nanmean(tc >= 1)) if total > 0 else np.nan
        tec2_rate = float(np.nanmean(tc >= 2)) if total > 0 else np.nan
        out_rows.append(
            {
                "date": d,
                "exercise_key": ex,
                "primary_muscles": g["primary_muscles"].iloc[0],
                "secondary_muscles": g["secondary_muscles"].iloc[0],
                "best_e1rm": float(best),
                "quality_sets": q_sets,
                "effective_sets": effective_sets,
                "total_sets": total,
                "first_below_set_index": first_below_idx,
                "high_fatigue_sets": high_fatigue_sets,
                "fatigue_cost_rate": fatigue_cost_rate,
                "limiter1_rate": limiter1_rate,
                "limiter2_rate": limiter2_rate,
                "speed2_rate": speed2_rate,
                "tec1p_rate": tec1p_rate,
                "tec2_rate": tec2_rate,
            }
        )

    return pd.DataFrame(out_rows).sort_values(["date", "exercise_key"]).reset_index(drop=True)


def compute_session_positions(
    sets_df: pd.DataFrame,
    exercise_lookup: Dict[str, dict],
    name_col: str = "name",
) -> pd.DataFrame:
    """Assign each (date, exercise_key) a session `position` (1-based).

    MVP heuristic:
    - Sort rows by date then original row order.
    - For each date, order exercises by their first appearance that day.

    Returns columns: date, exercise_key, primary_muscles, secondary_muscles, position
    """
    if sets_df is None or sets_df.empty:
        return pd.DataFrame(columns=["date", "exercise_key", "primary_muscles", "secondary_muscles", "position"])

    df = sets_df.copy()
    df["date"] = _ensure_datetime_date_col(df, "date")
    df["exercise_key"] = df[name_col].astype(str).str.strip()
    df["primary_muscles"] = df["exercise_key"].map(lambda k: (exercise_lookup.get(k) or {}).get("primary_muscles") or [])
    df["secondary_muscles"] = df["exercise_key"].map(lambda k: (exercise_lookup.get(k) or {}).get("secondary_muscles") or [])

    df["_row_order"] = np.arange(len(df))
    df = df.sort_values(["date", "_row_order"]).copy()

    # First appearance order per date
    first = (
        df.groupby(["date", "exercise_key"], as_index=False)
        .agg(
            first_order=("_row_order", "min"),
            primary_muscles=("primary_muscles", "first"),
            secondary_muscles=("secondary_muscles", "first"),
        )
        .sort_values(["date", "first_order"])
    )

    first["position"] = first.groupby("date").cumcount() + 1
    return first[["date", "exercise_key", "primary_muscles", "secondary_muscles", "position"]]


def compute_position_effect_summary(
    perf_df: pd.DataFrame,
    positions_df: pd.DataFrame,
    lookback_days: int = 84,
) -> pd.DataFrame:
    """Summarize long-run position effect using pct_change (relative to rolling baseline).

    Returns columns: position, mean_pct_change, median_pct_change, n_sessions, n_exercises
    """
    if perf_df is None or perf_df.empty or positions_df is None or positions_df.empty:
        return pd.DataFrame(columns=["position", "mean_pct_change", "median_pct_change", "n_sessions", "n_exercises"]) 

    p = perf_df.copy()
    p["date"] = _ensure_datetime_date_col(p, "date")

    end_date = p["date"].max()
    start_date = end_date - pd.Timedelta(days=int(lookback_days))
    p = p[p["date"] >= start_date].copy()

    m = p.merge(positions_df, on=["date", "exercise_key"], how="left")
    m = m.dropna(subset=["position", "pct_change"]).copy()
    if m.empty:
        return pd.DataFrame(columns=["position", "mean_pct_change", "median_pct_change", "n_sessions", "n_exercises"]) 

    # Aggregate within session by position: median across exercises in that position that day
    per_day_pos = (
        m.groupby(["date", "position"], as_index=False)
        .agg(pos_median_pct_change=("pct_change", "median"), n_exercises=("exercise_key", "nunique"))
    )

    summary = (
        per_day_pos.groupby("position", as_index=False)
        .agg(
            mean_pct_change=("pos_median_pct_change", "mean"),
            median_pct_change=("pos_median_pct_change", "median"),
            n_sessions=("date", "nunique"),
            n_exercises=("n_exercises", "sum"),
        )
        .sort_values("position")
    )

    return summary.reset_index(drop=True)


def compute_recovery_interval_response(
    perf_df: pd.DataFrame,
    lookback_days: int = 168,
) -> pd.DataFrame:
    """Estimate interval-response using pct_change vs rolling baseline (per exercise_key).

    For each exercise_key, compute delta_days between consecutive sessions (sorted by date)
    and summarize pct_change in bins.

    Returns columns: muscle_leaf, exercise_key, delta_bin, median_pct_change, n
    """
    if perf_df is None or perf_df.empty:
        return pd.DataFrame(columns=["muscle_leaf", "exercise_key", "delta_bin", "median_pct_change", "n"])

    p = perf_df.copy()
    p["date"] = _ensure_datetime_date_col(p, "date")

    end_date = p["date"].max()
    start_date = end_date - pd.Timedelta(days=int(lookback_days))
    p = p[p["date"] >= start_date].copy()

    # perf_df is already per-date per-exercise best set, but keep a robust aggregation anyway
    pe = (
        p.groupby(["exercise_key", "date"], as_index=False)
        .agg(
            pct_change=("pct_change", "median"),
            primary_muscles=("primary_muscles", "first"),
        )
        .dropna(subset=["exercise_key", "pct_change"])
        .sort_values(["exercise_key", "date"])
    )
    if pe.empty:
        return pd.DataFrame(columns=["muscle_leaf", "exercise_key", "delta_bin", "median_pct_change", "n"])

    pe["prev_date"] = pe.groupby("exercise_key")["date"].shift(1)
    pe["delta_days"] = (pe["date"] - pe["prev_date"]).dt.days
    pe = pe.dropna(subset=["delta_days"]).copy()

    # bins: 1-2, 3-4, 5-7, 8-14, 15+
    def _bin(d):
        d = int(d)
        if d <= 2:
            return "1-2"
        if d <= 4:
            return "3-4"
        if d <= 7:
            return "5-7"
        if d <= 14:
            return "8-14"
        return "15+"

    pe["delta_bin"] = pe["delta_days"].map(_bin)

    # Explode to leaf-muscle level (primary muscles only for interval-response)
    pe = pe.explode("primary_muscles").rename(columns={"primary_muscles": "muscle_leaf"})
    pe = pe.dropna(subset=["muscle_leaf"]).copy()
    if pe.empty:
        return pd.DataFrame(columns=["muscle_leaf", "exercise_key", "delta_bin", "median_pct_change", "n"])

    out = (
        pe.groupby(["muscle_leaf", "exercise_key", "delta_bin"], as_index=False)
        .agg(median_pct_change=("pct_change", "median"), n=("pct_change", "size"))
        .sort_values(["muscle_leaf", "exercise_key", "delta_bin"])
    )
    return out.reset_index(drop=True)

def compute_diagnostics(
    sets_df: pd.DataFrame,
    perf_df: pd.DataFrame,
    exercise_lookup: Dict[str, dict],
    cfg: PerfTrendConfig,
    alpha: float = 0.4,
    dcfg: Optional[DiagnosticsConfig] = None,
) -> Dict[str, pd.DataFrame]:
    """Compute all three diagnostic indicators.

    Returns a dict of DataFrames:
      - quality_sets_per_exercise
      - position_effect_summary
      - recovery_interval_response
    """
    dcfg = dcfg or DiagnosticsConfig()

    quality = compute_quality_sets_per_exercise(
        sets_df=sets_df,
        exercise_lookup=exercise_lookup,
        cfg=cfg,
        alpha=alpha,
        quality_drop_ratio=dcfg.quality_drop_ratio,
    )

    pos = compute_session_positions(sets_df=sets_df, exercise_lookup=exercise_lookup)
    pos_summary = compute_position_effect_summary(
        perf_df=perf_df,
        positions_df=pos,
        lookback_days=dcfg.position_lookback_days,
    )

    interval = compute_recovery_interval_response(
        perf_df=perf_df,
        lookback_days=dcfg.recovery_lookback_days,
    )

    return {
        "quality_sets_per_exercise": quality,
        "position_effect_summary": pos_summary,
        "recovery_interval_response": interval,
    }


def compute_bodyweight_drop(daily_df: pd.DataFrame, window_days: int, drop_pct: float) -> bool:
    if daily_df is None or daily_df.empty:
        return False
    d = daily_df.copy()
    d["date"] = excel_serial_to_datetime(d["date"]).dt.normalize()
    d = d.sort_values("date")
    d["bodyweight"] = pd.to_numeric(d["bodyweight"], errors="coerce")
    d = d.dropna(subset=["bodyweight"])
    if d.empty:
        return False
    latest = d["date"].iloc[-1]
    start = latest - pd.Timedelta(days=window_days)
    w = d[d["date"] >= start]
    if len(w) < 2:
        return False
    bw0 = w["bodyweight"].iloc[0]
    bw1 = w["bodyweight"].iloc[-1]
    if bw0 <= 0:
        return False
    return (bw0 - bw1) / bw0 >= drop_pct
