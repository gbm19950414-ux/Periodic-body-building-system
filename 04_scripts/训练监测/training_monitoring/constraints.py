# -*- coding: utf-8 -*-
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple, List, Optional

import numpy as np
import pandas as pd

from .features import compute_bodyweight_drop


@dataclass
class TrendLabels:
    up_pct: float
    down_pct: float
    stable_band: Tuple[float, float]


def label_trend(pct_change: float, t: TrendLabels) -> str:
    if pd.isna(pct_change):
        return "na"
    if pct_change >= t.up_pct:
        return "up"
    if pct_change <= t.down_pct:
        return "down"
    if t.stable_band[0] <= pct_change <= t.stable_band[1]:
        return "stable"
    return "stable"


# --- State judgement helper ---
def decide_state(
    constraint: str,
    global_label: str,
    stim: bool,
    local_fatigue_muscles: List[str],
) -> Tuple[str, str, Dict[str, str]]:
    """Decide plan state: maintain/advance/retreat.

    Returns:
      - state: one of {"maintain","advance","retreat"}
      - reason: short machine-readable reason
      - muscle_states: per-bodypart state overrides (mostly "maintain", with local muscles -> "retreat")

    Policy (MVP):
      - system constraint => retreat (global downshift / recovery priority)
      - local constraint => maintain overall, but retreat for affected muscles
      - stimulus_insufficient => advance (increase stimulus)
      - otherwise: if global up => advance; else maintain

    Notes:
      - "advance" means you are allowed to progress stimulus (volume/frequency/intensity) *within your adjustment rules*.
      - "retreat" means you should reduce stimulus / increase recovery focus.
    """
    # Default per-muscle states
    muscle_states: Dict[str, str] = {}
    for m in local_fatigue_muscles:
        muscle_states[m] = "retreat"

    if constraint == "system":
        return "retreat", "system_fatigue", muscle_states

    if constraint == "local":
        # Overall training can continue, but protect locally fatigued muscles.
        return "maintain", "local_fatigue", muscle_states

    if constraint == "stimulus_insufficient" or stim:
        return "advance", "stimulus_insufficient", muscle_states

    if global_label == "up":
        return "advance", "global_up", muscle_states

    return "maintain", "stable_or_unclear", muscle_states


def assess_constraints(
    weekly_df: pd.DataFrame,
    rules: dict,
    daily_df: pd.DataFrame,
) -> dict:
    """
    MVP:
    - global trend: median pct_change across exercises in latest week
    - muscle trend: median pct_change across exercises grouped by leaf muscle (derived from primary_muscles)
    - optional signals: if present in weekly_df, incorporate limiter/speed/tech rates into system/local/stimulus decisions
    - system fatigue: prefer ">= min_declining_days" days with >= min_declining_exercises declines (daily-level); fallback to weekly count (weekly-level) OR bodyweight_drop
    - local fatigue: global stable AND any bodypart down beyond threshold
    - stimulus insufficient: confirm_weeks of global stable_or_up AND any bodypart stable_or_down
    """
    if weekly_df is None or weekly_df.empty:
        return {"constraint": "ok", "reason": "no_weekly_data"}

    perf_rules = rules["performance"]
    tr = perf_rules["trend"]
    tlabels = TrendLabels(
        up_pct=float(tr["up_pct"]),
        down_pct=float(tr["down_pct"]),
        stable_band=(float(tr["stable_band"][0]), float(tr["stable_band"][1])),
    )
    confirm_weeks = int(tr.get("confirm_weeks", 2))

    latest_week = weekly_df["week_start"].max()
    wk_latest = weekly_df[weekly_df["week_start"] == latest_week].copy()

    global_median = float(np.nanmedian(wk_latest["pct_change"].to_numpy())) if len(wk_latest) else np.nan
    global_label = label_trend(global_median, tlabels)
    global_stable_or_up = global_label in ("stable", "up")

    # system fatigue
    sys_rules = rules["fatigue"]["system"]
    min_decl = int(sys_rules["min_declining_exercises"])
    decl_thr = float(sys_rules["decline_threshold_pct"])

    # Prefer a "multiple days" rule if daily-level columns are available.
    # - daily-level: has 'date' column (per-day per-exercise pct_change)
    # - weekly-level (current MVP input): only has 'week_start' aggregated rows
    declining_days = 0

    if "date" in wk_latest.columns:
        # Daily-level mode: count how many distinct training days meet the decline criterion
        wk_latest = wk_latest.copy()
        wk_latest["date"] = pd.to_datetime(wk_latest["date"]).dt.normalize()
        per_day_declines = (
            wk_latest[wk_latest["pct_change"] <= decl_thr]
            .groupby("date")["exercise_key"]
            .nunique()
        )
        min_declining_days = int(sys_rules.get("min_declining_days", 2))
        declining_days = int((per_day_declines >= min_decl).sum())
        declining_exercises = int(wk_latest[wk_latest["pct_change"] <= decl_thr]["exercise_key"].nunique())
        system_fatigue_by_perf = declining_days >= min_declining_days
    else:
        # Weekly-level fallback: count declining exercises in the latest week
        declining_exercises = int(wk_latest[wk_latest["pct_change"] <= decl_thr]["exercise_key"].nunique())
        system_fatigue_by_perf = declining_exercises >= min_decl

    bw_drop = False
    bw_cfg = sys_rules.get("bodyweight_drop", {}) or {}
    if bool(bw_cfg.get("enabled", False)):
        bw_drop = compute_bodyweight_drop(
            daily_df=daily_df,
            window_days=int(bw_cfg.get("window_days", 7)),
            drop_pct=float(bw_cfg.get("drop_pct", 0.01)),
        )

    system_fatigue = bool(system_fatigue_by_perf or bw_drop)

    # Optional per-exercise signal rates (if available in weekly_df)
    # These are expected to be already aggregated at (week_start, exercise_key) level.
    signal_cols = ["limiter1_rate", "limiter2_rate", "speed2_rate", "tec1p_rate", "tec2_rate"]
    has_signals = all(c in wk_latest.columns for c in signal_cols)

    global_signals = {}
    system_fatigue_by_signals = False
    if has_signals and len(wk_latest):
        # Use median across exercises for robustness
        global_signals = {
            c: float(np.nanmedian(wk_latest[c].to_numpy())) if c in wk_latest.columns else np.nan
            for c in signal_cols
        }

        # Thresholds (configurable). If missing in rules.yml, use conservative defaults.
        sig_cfg = (rules.get("fatigue", {}).get("signals", {}) or {})
        thr_l2 = float(sig_cfg.get("system_limiter2_rate", 0.20))
        thr_s2 = float(sig_cfg.get("system_speed2_rate", 0.15))
        thr_t2 = float(sig_cfg.get("system_tec2_rate", 0.05))

        # System fatigue: high neural/system limiter OR lots of grinding OR frequent severe technique breakdown
        system_fatigue_by_signals = (
            (not pd.isna(global_signals.get("limiter2_rate", np.nan)) and global_signals["limiter2_rate"] >= thr_l2)
            or (not pd.isna(global_signals.get("speed2_rate", np.nan)) and global_signals["speed2_rate"] >= thr_s2)
            or (not pd.isna(global_signals.get("tec2_rate", np.nan)) and global_signals["tec2_rate"] >= thr_t2)
        )

    # Final system fatigue (performance-based OR bodyweight OR signal-based)
    system_fatigue = bool(system_fatigue or system_fatigue_by_signals)

    # muscle trends (by leaf muscle, derived from primary_muscles)
    # weekly_df rows carry list-valued primary_muscles; explode to one row per leaf
    muscle_rows = wk_latest.copy()
    if "primary_muscles" not in muscle_rows.columns:
        # Backward-compat fallback (legacy bodypart). Treat as muscle key.
        muscle_rows = muscle_rows.dropna(subset=["bodypart"]).copy()
        muscles = (
            muscle_rows.groupby("bodypart", as_index=False)
            .agg(pct_change=("pct_change", "median"), n_ex=("exercise_key", "nunique"))
        )
        muscle_trend_map = {r["bodypart"]: float(r["pct_change"]) for _, r in muscles.iterrows()}
        muscle_signals_map = {}
    else:
        muscle_rows["primary_muscles"] = muscle_rows["primary_muscles"].apply(lambda x: x if isinstance(x, list) else [])
        muscle_rows = muscle_rows.explode("primary_muscles").rename(columns={"primary_muscles": "muscle_leaf"})
        muscle_rows = muscle_rows.dropna(subset=["muscle_leaf"]).copy()
        if muscle_rows.empty:
            muscle_trend_map = {}
            muscle_signals_map = {}
        else:
            agg = {"pct_change": ("pct_change", "median"), "n_ex": ("exercise_key", "nunique")}
            if has_signals:
                agg.update(
                    {
                        "limiter1_rate": ("limiter1_rate", "median"),
                        "limiter2_rate": ("limiter2_rate", "median"),
                        "speed2_rate": ("speed2_rate", "median"),
                        "tec1p_rate": ("tec1p_rate", "median"),
                        "tec2_rate": ("tec2_rate", "median"),
                    }
                )

            muscles = muscle_rows.groupby("muscle_leaf", as_index=False).agg(**agg)
            muscle_trend_map = {r["muscle_leaf"]: float(r["pct_change"]) for _, r in muscles.iterrows()}
            muscle_signals_map = {}
            if has_signals:
                for _, r in muscles.iterrows():
                    k = r["muscle_leaf"]
                    muscle_signals_map[str(k)] = {
                        "limiter1_rate": float(r.get("limiter1_rate", np.nan)),
                        "limiter2_rate": float(r.get("limiter2_rate", np.nan)),
                        "speed2_rate": float(r.get("speed2_rate", np.nan)),
                        "tec1p_rate": float(r.get("tec1p_rate", np.nan)),
                        "tec2_rate": float(r.get("tec2_rate", np.nan)),
                    }

    muscle_label_map = {m: label_trend(v, tlabels) for m, v in muscle_trend_map.items()}

    # local fatigue
    loc_rules = rules["fatigue"]["local"]
    mus_decl_thr = float(loc_rules["muscle_decline_threshold_pct"])
    gsb = tuple(map(float, loc_rules["global_stable_band"]))
    global_stable = (gsb[0] <= global_median <= gsb[1]) if not pd.isna(global_median) else False

    local_fatigue_muscles: List[str] = []
    if global_stable:
        # Primary rule: performance down beyond threshold
        for m, v in muscle_trend_map.items():
            if v <= mus_decl_thr:
                local_fatigue_muscles.append(m)

        # Optional signal rule: high local muscle-limited fatigue or severe technique breakdown
        if has_signals and muscle_signals_map:
            sig_cfg = (rules.get("fatigue", {}).get("signals", {}) or {})
            thr_m1 = float(sig_cfg.get("local_limiter1_rate", 0.30))
            thr_mt2 = float(sig_cfg.get("local_tec2_rate", 0.10))
            for m, s in muscle_signals_map.items():
                if m in local_fatigue_muscles:
                    continue
                l1 = s.get("limiter1_rate", np.nan)
                t2 = s.get("tec2_rate", np.nan)
                if (not pd.isna(l1) and l1 >= thr_m1) or (not pd.isna(t2) and t2 >= thr_mt2):
                    local_fatigue_muscles.append(m)

    # stimulus insufficient confirmation
    stim = False
    recent_weeks = sorted(weekly_df["week_start"].unique())[-confirm_weeks:]
    if len(recent_weeks) == confirm_weeks:
        wk_recent = weekly_df[weekly_df["week_start"].isin(recent_weeks)]
        globals_recent = []
        for ws in recent_weeks:
            vals = wk_recent[wk_recent["week_start"] == ws]["pct_change"].to_numpy()
            globals_recent.append(float(np.nanmedian(vals)) if len(vals) else np.nan)

        if all(label_trend(v, tlabels) in ("stable", "up") for v in globals_recent if not pd.isna(v)) and not (has_signals and global_signals and ((not pd.isna(global_signals.get("limiter2_rate", np.nan)) and global_signals["limiter2_rate"] >= float((rules.get("fatigue", {}).get("signals", {}) or {}).get("gate_stim_limiter2_rate", 0.20))) or (not pd.isna(global_signals.get("tec2_rate", np.nan)) and global_signals["tec2_rate"] >= float((rules.get("fatigue", {}).get("signals", {}) or {}).get("gate_stim_tec2_rate", 0.05))))):
            # Safety gate: if system-level signals show high strain, do not label as stimulus_insufficient
            if has_signals and global_signals:
                sig_cfg = (rules.get("fatigue", {}).get("signals", {}) or {})
                gate_l2 = float(sig_cfg.get("gate_stim_limiter2_rate", 0.20))
                gate_t2 = float(sig_cfg.get("gate_stim_tec2_rate", 0.05))
                if (
                    (not pd.isna(global_signals.get("limiter2_rate", np.nan)) and global_signals["limiter2_rate"] >= gate_l2)
                    or (not pd.isna(global_signals.get("tec2_rate", np.nan)) and global_signals["tec2_rate"] >= gate_t2)
                ):
                    # Treat as maintain rather than stimulus-insufficient
                    pass
                else:
                    pass

            # Iterate over leaf muscles (primary_muscles) if available; otherwise fallback to legacy bodypart
            if "primary_muscles" in wk_recent.columns:
                wk_m = wk_recent.copy()
                wk_m["primary_muscles"] = wk_m["primary_muscles"].apply(lambda x: x if isinstance(x, list) else [])
                wk_m = wk_m.explode("primary_muscles").rename(columns={"primary_muscles": "muscle_leaf"})
                muscle_keys = set(wk_m["muscle_leaf"].dropna().unique())
            else:
                wk_m = wk_recent
                muscle_keys = set(wk_recent["bodypart"].dropna().unique())

            for mkey in muscle_keys:
                if "muscle_leaf" in wk_m.columns:
                    sub = wk_m[(wk_m["week_start"] == ws) & (wk_m["muscle_leaf"] == mkey)]
                else:
                    sub = wk_m[(wk_m["week_start"] == ws) & (wk_m["bodypart"] == mkey)]
                mus_vals = []
                for ws in recent_weeks:
                    if "muscle_leaf" in wk_m.columns:
                        sub = wk_m[(wk_m["week_start"] == ws) & (wk_m["muscle_leaf"] == mkey)]
                    else:
                        sub = wk_m[(wk_m["week_start"] == ws) & (wk_m["bodypart"] == mkey)]
                    mus_vals.append(float(np.nanmedian(sub["pct_change"].to_numpy())) if len(sub) else np.nan)
                if any(pd.isna(x) for x in mus_vals):
                    continue
                if all(label_trend(v, tlabels) in ("stable", "down") for v in mus_vals):
                    stim = True
                    break

    # decide constraint
    constraint = "ok"
    if system_fatigue:
        constraint = "system"
    elif len(local_fatigue_muscles) > 0:
        constraint = "local"
    elif stim and global_stable_or_up:
        constraint = "stimulus_insufficient"

    # Decide plan state (maintain/advance/retreat)
    state, state_reason, muscle_states = decide_state(
        constraint=constraint,
        global_label=global_label,
        stim=stim,
        local_fatigue_muscles=local_fatigue_muscles,
    )

    return {
        "week_start": str(pd.Timestamp(latest_week).date()),
        "constraint": constraint,
        "state": state,
        "state_reason": state_reason,
        "muscle_states": muscle_states,
        "global": {
            "median_pct_change": global_median,
            "label": global_label,
            "declining_exercises": declining_exercises,
            "declining_days": int(declining_days),
            "bodyweight_drop": bool(bw_drop),
            "signals": global_signals,
        },
        "muscles": {
            m: {
                "pct_change": v,
                "label": muscle_label_map[m],
                "signals": (muscle_signals_map.get(str(m)) if (has_signals and isinstance(muscle_signals_map, dict)) else None),
            }
            for m, v in sorted(muscle_trend_map.items(), key=lambda kv: kv[0])
        },
        "local_fatigue_muscles": local_fatigue_muscles,
    }
