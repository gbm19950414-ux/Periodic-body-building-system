# -*- coding: utf-8 -*-
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple

import pandas as pd

from .base import Feature, FeatureContext


@dataclass(frozen=True)
class ExposureConfig:
    """
    定义“有效刺激暴露”的过滤与计数规则（只用于暴露结构，不评估刺激量是否足够）。
    """
    # 与表现趋势一致的“质量集合”过滤（默认：只统计较接近工作组的 set）
    rir_range: Tuple[float, float] = (0.0, 4.0)
    rep_range: Tuple[float, float] = (5.0, 30.0)

    # 每个 session 内，至少多少个“质量 set”才算该肌肉在该日发生一次有效暴露
    # 注意：这是“暴露门槛”，不是训练量目标；通常设 1 即可
    min_primary_sets_per_session: int = 1
    min_secondary_sets_per_session: int = 1

    # 是否排除热身（如果 logs 里有 is_warmup 列）
    exclude_warmup: bool = True

    # secondary 是否计入 any_exposure（通常计入；你也可以在 stage2 再区分）
    count_secondary_for_any: bool = True


def _get_muscle_lists(ex_info: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    """
    兼容不同 exercises.yml 字段命名。
    返回 (primary_muscles, secondary_muscles)。
    """
    # 常见命名候选
    primary_keys = ["primary_muscles", "primary", "prime_movers", "main_muscles"]
    secondary_keys = ["secondary_muscles", "secondary", "assist_muscles", "synergists"]

    prim: List[str] = []
    sec: List[str] = []

    for k in primary_keys:
        if k in ex_info and ex_info[k]:
            prim = list(ex_info[k])
            break

    for k in secondary_keys:
        if k in ex_info and ex_info[k]:
            sec = list(ex_info[k])
            break

    # 兜底：如果只有 muscles 这种总表，就全部当 primary（保守）
    if not prim and "muscles" in ex_info and ex_info["muscles"]:
        prim = list(ex_info["muscles"])

    # 统一成小写/strip（避免同名不同写法）
    prim = [str(x).strip().lower() for x in prim if pd.notna(x)]
    sec = [str(x).strip().lower() for x in sec if pd.notna(x)]

    return prim, sec


def compute_effective_exposure_frequency(
    sets_df: pd.DataFrame,
    exercise_lookup: Dict[str, Dict[str, Any]],
    cfg: ExposureConfig,
) -> Dict[str, pd.DataFrame]:
    """
    基于 sets_df + 动作主/副肌映射，计算“有效刺激暴露频率”结构特征。

    Returns:
        {
          "exposure_session_df": 每日×肌肉，是否暴露（primary/secondary/any）+ 质量set计数,
          "exposure_week_df": 每周×肌肉，暴露次数汇总,
          "exposure_gap_df": 每肌肉，暴露日期间隔统计（mean/std/min/max）,
        }
    """

    df = sets_df.copy()

    # --- 基础列检查 ---
    required = {"date", "name"}
    miss = required - set(df.columns)
    if miss:
        raise ValueError(f"sets_df missing columns required for exposure frequency: {sorted(miss)}")

    df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    df["name"] = df["name"].astype(str)

    # --- warmup 过滤（如果存在） ---
    if cfg.exclude_warmup and "is_warmup" in df.columns:
        df = df[~df["is_warmup"].fillna(False)].copy()

    # --- RIR / reps 过滤（如果列存在则过滤；不存在则不过滤） ---
    if "rir" in df.columns:
        df = df[df["rir"].between(cfg.rir_range[0], cfg.rir_range[1], inclusive="both")].copy()
    if "reps" in df.columns:
        df = df[df["reps"].between(cfg.rep_range[0], cfg.rep_range[1], inclusive="both")].copy()

    # 没数据直接返回空表（避免后续报错）
    if df.empty:
        empty = pd.DataFrame()
        return {
            "exposure_session_df": empty,
            "exposure_week_df": empty,
            "exposure_gap_df": empty,
        }

    # --- 将每个 set 映射到主/副肌，并展开成 (set, muscle, role) ---
    rows: List[Dict[str, Any]] = []

    for _, r in df.iterrows():
        ex_name = r["name"]
        if ex_name not in exercise_lookup:
            # 动作不在库里：跳过（也可以改成 raise）
            continue

        prim, sec = _get_muscle_lists(exercise_lookup[ex_name])

        # primary
        for m in prim:
            rows.append(
                {
                    "date": r["date"],
                    "exercise": ex_name,
                    "muscle": m,
                    "role": "primary",
                }
            )
        # secondary
        for m in sec:
            rows.append(
                {
                    "date": r["date"],
                    "exercise": ex_name,
                    "muscle": m,
                    "role": "secondary",
                }
            )

    exp = pd.DataFrame(rows)
    if exp.empty:
        empty = pd.DataFrame()
        return {
            "exposure_session_df": empty,
            "exposure_week_df": empty,
            "exposure_gap_df": empty,
        }

    # 每个 (date, muscle, role) 的“质量 set 数”（这里每行代表一个 set 的肌肉归因）
    # 注意：这不是“量”，只是为了判断“是否达到暴露门槛”
    counts = (
        exp.groupby(["date", "muscle", "role"], as_index=False)
        .size()
        .rename(columns={"size": "quality_sets"})
    )

    # pivot 成每日×肌肉表
    piv = counts.pivot_table(
        index=["date", "muscle"],
        columns="role",
        values="quality_sets",
        fill_value=0,
        aggfunc="sum",
    ).reset_index()

    if "primary" not in piv.columns:
        piv["primary"] = 0
    if "secondary" not in piv.columns:
        piv["secondary"] = 0

    # 暴露判定（每日×肌肉）
    piv["primary_exposure"] = (piv["primary"] >= cfg.min_primary_sets_per_session).astype(int)
    piv["secondary_exposure"] = (piv["secondary"] >= cfg.min_secondary_sets_per_session).astype(int)

    if cfg.count_secondary_for_any:
        piv["any_exposure"] = ((piv["primary_exposure"] == 1) | (piv["secondary_exposure"] == 1)).astype(int)
    else:
        piv["any_exposure"] = (piv["primary_exposure"] == 1).astype(int)

    exposure_session_df = piv.sort_values(["muscle", "date"]).reset_index(drop=True)

    # 周汇总（周一作为 week_start，与 run.py 的 week_start 一致）
    exposure_session_df["week_start"] = exposure_session_df["date"] - pd.to_timedelta(
        exposure_session_df["date"].dt.weekday, unit="D"
    )

    exposure_week_df = (
        exposure_session_df.groupby(["week_start", "muscle"], as_index=False)[
            ["primary_exposure", "secondary_exposure", "any_exposure"]
        ]
        .sum()
        .rename(
            columns={
                "primary_exposure": "primary_exposures",
                "secondary_exposure": "secondary_exposures",
                "any_exposure": "any_exposures",
            }
        )
        .sort_values(["muscle", "week_start"])
        .reset_index(drop=True)
    )

    # 暴露间隔统计（基于 any_exposure==1 的日期序列）
    gap_rows: List[Dict[str, Any]] = []
    for muscle, g in exposure_session_df[exposure_session_df["any_exposure"] == 1].groupby("muscle"):
        dates = g["date"].sort_values().unique()
        if len(dates) <= 1:
            gap_rows.append(
                {
                    "muscle": muscle,
                    "n_exposure_days": int(len(dates)),
                    "mean_gap_days": None,
                    "std_gap_days": None,
                    "min_gap_days": None,
                    "max_gap_days": None,
                }
            )
            continue

        diffs = pd.Series(pd.to_datetime(dates)).diff().dropna().dt.days.astype(float)
        gap_rows.append(
            {
                "muscle": muscle,
                "n_exposure_days": int(len(dates)),
                "mean_gap_days": float(diffs.mean()),
                "std_gap_days": float(diffs.std(ddof=0)) if len(diffs) > 1 else 0.0,
                "min_gap_days": float(diffs.min()),
                "max_gap_days": float(diffs.max()),
            }
        )

    exposure_gap_df = pd.DataFrame(gap_rows).sort_values("muscle").reset_index(drop=True)

    return {
        "exposure_session_df": exposure_session_df,
        "exposure_week_df": exposure_week_df,
        "exposure_gap_df": exposure_gap_df,
    }


class EffectiveExposureFrequencyFeature(Feature):
    """
    Feature 插件：产出“有效刺激暴露频率”结构特征。
    """
    name = "effective_exposure_frequency"

    def compute(self, ctx: FeatureContext) -> None:
        # 先用默认 cfg；后续你可以把这些阈值写进 rules.yml
        cfg = ExposureConfig(
            rir_range=(0.0, 4.0),
            rep_range=(5.0, 30.0),
            min_primary_sets_per_session=1,
            min_secondary_sets_per_session=1,
            exclude_warmup=True,
            count_secondary_for_any=True,
        )

        out = compute_effective_exposure_frequency(
            sets_df=ctx.sets_df,
            exercise_lookup=ctx.exercise_lookup,
            cfg=cfg,
        )

        ctx.artifacts["exposure_cfg"] = cfg
        ctx.artifacts.update(out)