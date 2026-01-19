# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Any, Dict, Optional, Tuple, List
import pandas as pd

from .base import Assessment
from ..features.base import FeatureContext


def _safe_get(d: Dict[str, Any], path: Tuple[str, ...], default=None):
    cur = d
    for k in path:
        if not isinstance(cur, dict) or k not in cur:
            return default
        cur = cur[k]
    return cur


def _pick_metric_col(df: pd.DataFrame, candidates: List[str]) -> Optional[str]:
    for c in candidates:
        if c in df.columns:
            return c
    return None


def assess_muscle_progress(
    perf_all: pd.DataFrame,
    exercise_lookup: Dict[str, dict],
    rules_raw: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Stage 2b：肌肉进步验证（动作趋势 -> 肌肉聚合）
    原则：以肌肉为决策对象；动作为观测证据（sensor）。
    """

    if perf_all is None or perf_all.empty:
        return {"skipped": False, "muscle_progress_df": pd.DataFrame(), "muscle_progress_status_by_muscle": {}}

    # ---- config ----
    window_days = int(_safe_get(rules_raw, ("meso_4w", "muscle_progress", "window_days"), 28))
    min_points_per_exercise = int(_safe_get(rules_raw, ("meso_4w", "muscle_progress", "min_points_per_exercise"), 3))
    primary_only = bool(_safe_get(rules_raw, ("meso_4w", "muscle_progress", "primary_only"), True))

    thr_improve = float(_safe_get(rules_raw, ("meso_4w", "muscle_progress", "thresholds", "improve"), 0.15))
    thr_regress = float(_safe_get(rules_raw, ("meso_4w", "muscle_progress", "thresholds", "regress"), -0.15))

    # 候选“趋势/标准化表现”列：优先用 performance.py 已有输出
    metric_candidates = _safe_get(
        rules_raw,
        ("meso_4w", "muscle_progress", "metric_candidates"),
        [
            # 你可以把 performance.py 真实列名放在最前面
            "trend_z", "perf_trend_z", "trend", "perf_trend",
            "perf_z", "z_perf", "score", "perf_score",
            "standardized_perf", "std_perf",
        ],
    )

    df = perf_all.copy()

    # ---- required cols ----
    # 1) 自动识别动作列
    EXERCISE_COL_CANDIDATES = [
        "exercise_key",
        "exercise", "movement",
        "exercise_name", "movement_name",
        "lift", "lift_name",
        "name", "exercise_id",
        "动作", "动作名称", "项目", "动作名",
    ]

    exercise_col = None
    for c in EXERCISE_COL_CANDIDATES:
        if c in df.columns:
            exercise_col = c
            break

    if exercise_col is None:
        raise ValueError(
            "perf_all has no exercise column. "
            f"Tried {EXERCISE_COL_CANDIDATES}. Available columns={list(df.columns)}"
        )

    if exercise_col != "exercise":
        df = df.rename(columns={exercise_col: "exercise"})

    # 2) 自动识别日期列
    DATE_COL_CANDIDATES = [
        "date", "session_date", "workout_date",
        "day", "datetime",
        "日期", "训练日期",
    ]

    date_col = None
    for c in DATE_COL_CANDIDATES:
        if c in df.columns:
            date_col = c
            break

    if date_col is None:
        raise ValueError(
            "perf_all has no date column. "
            f"Tried {DATE_COL_CANDIDATES}. Available columns={list(df.columns)}"
        )

    if date_col != "date":
        df = df.rename(columns={date_col: "date"})
    df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    df["exercise"] = df["exercise"].astype(str)

    metric_col = _pick_metric_col(df, metric_candidates)
    if metric_col is None:
        raise ValueError(f"perf_all has no usable metric col. candidates={metric_candidates}, cols={list(df.columns)}")

    # ---- restrict to last window_days ----
    end_date = df["date"].max()
    start_date = end_date - pd.Timedelta(days=window_days - 1)
    w = df[(df["date"] >= start_date) & (df["date"] <= end_date)].copy()
    import ast

    def _parse_muscle_list(x):
        """兼容 list / tuple / set / NaN / 字符串（如 \"['a','b']\" 或 'a,b'）"""
        if x is None or (isinstance(x, float) and pd.isna(x)):
            return []
        if isinstance(x, (list, tuple, set)):
            return [str(i).strip() for i in x if str(i).strip()]
        if isinstance(x, str):
            s = x.strip()
            if not s:
                return []
            # 尝试解析形如 "['a','b']"
            if (s.startswith("[") and s.endswith("]")) or (s.startswith("(") and s.endswith(")")):
                try:
                    v = ast.literal_eval(s)
                    if isinstance(v, (list, tuple, set)):
                        return [str(i).strip() for i in v if str(i).strip()]
                except Exception:
                    pass
            # 兜底：按逗号/分号拆
            sep = "," if "," in s else (";" if ";" in s else None)
            if sep:
                return [p.strip() for p in s.split(sep) if p.strip()]
            return [s]
        return [str(x).strip()]
    # ---- build mapping from perf_all itself (exercise -> primary/secondary muscles) ----
    perf_map = {}
    if ("primary_muscles" in w.columns) or ("secondary_muscles" in w.columns):
        tmp = w[["exercise"]].copy()
        if "primary_muscles" in w.columns:
            tmp["primary_muscles"] = w["primary_muscles"]
        else:
            tmp["primary_muscles"] = None
        if "secondary_muscles" in w.columns:
            tmp["secondary_muscles"] = w["secondary_muscles"]
        else:
            tmp["secondary_muscles"] = None

        # 每个 exercise 取第一条非空（因为同一动作的 muscle 列通常一致）
        tmp = tmp.drop_duplicates(subset=["exercise"])
        for _, rr in tmp.iterrows():
            ex = str(rr["exercise"])
            prim = _parse_muscle_list(rr.get("primary_muscles"))
            sec = _parse_muscle_list(rr.get("secondary_muscles"))
            perf_map[ex] = (prim, sec)
    if w.empty:
        return {"skipped": False, "muscle_progress_df": pd.DataFrame(), "muscle_progress_status_by_muscle": {}}
    print(f"[MP] perf_map size={len(perf_map)} sample={list(perf_map.items())[:3]}")
    # ---- exercise progress score (sensor layer) ----
    # MVP：窗口前半 vs 后半均值差（避免回归噪声）
    mid_date = start_date + pd.Timedelta(days=(window_days // 2))

    ex_rows = []
    for ex, g in w.groupby("exercise"):
        g = g.sort_values("date")
        g_metric = pd.to_numeric(g[metric_col], errors="coerce").dropna()
        if len(g_metric) < min_points_per_exercise:
            continue

        g1 = g[g["date"] <= mid_date]
        g2 = g[g["date"] > mid_date]

        m1 = pd.to_numeric(g1[metric_col], errors="coerce").dropna()
        m2 = pd.to_numeric(g2[metric_col], errors="coerce").dropna()
        if len(m1) == 0 or len(m2) == 0:
            continue

        score = float(m2.mean() - m1.mean())
        ex_rows.append({
            "exercise": ex,
            "metric_col": metric_col,
            "n_points": int(len(g_metric)),
            "score": score,
            "start_date": start_date,
            "end_date": end_date,
        })

    ex_df = pd.DataFrame(ex_rows)
    if ex_df.empty:
        return {"skipped": False, "muscle_progress_df": pd.DataFrame(), "muscle_progress_status_by_muscle": {}}

    # ---- map exercise -> muscles (primary/secondary lists) ----
    # exercise_lookup[ex] 结构：你当前体系里有 primary / secondary（或类似）
    def _get_lists(ex_name: str):
        # ✅ 第一优先：perf_all / w 自带 mapping
        if ex_name in perf_map:
            return perf_map[ex_name]

        # 兜底：如果你还想保留 exercise_lookup，也可以留着（不留也行）
        info = exercise_lookup.get(ex_name, {}) if isinstance(exercise_lookup, dict) else {}
        prim = info.get("primary_muscles") or info.get("primary") or info.get("primary_muscle") or []
        sec = info.get("secondary_muscles") or info.get("secondary") or info.get("secondary_muscle") or []
        if isinstance(prim, str): prim = [prim]
        if isinstance(sec, str): sec = [sec]
        prim = [str(x) for x in prim if x]
        sec = [str(x) for x in sec if x]
        return prim, sec

    map_rows = []
    for _, r in ex_df.iterrows():
        prim, sec = _get_lists(r["exercise"])
        if primary_only:
            muscles = prim
            role = "primary"
        else:
            muscles = list(dict.fromkeys(prim + sec))
            role = "any"

        for m in muscles:
            map_rows.append({
                "muscle": m,
                "exercise": r["exercise"],
                "role": role,
                "exercise_score": r["score"],
                "exercise_points": r["n_points"],
            })

    map_df = pd.DataFrame(map_rows)
    if map_df.empty:
        return {"skipped": False, "muscle_progress_df": pd.DataFrame(), "muscle_progress_status_by_muscle": {}}

    # ---- aggregate to muscle (control layer) ----
    # ✅ 注意：这里必须让函数拿到“整组 DataFrame”，不能用 .agg 把 Series 传进去
    def _weighted_mean_df(g: pd.DataFrame) -> Optional[float]:
        vals = pd.to_numeric(g.get("exercise_score"), errors="coerce")
        wts = pd.to_numeric(g.get("exercise_points"), errors="coerce").fillna(1.0)

        if vals is None or vals.isna().all():
            return None

        # 对齐 NaN：只在 vals 有效处加权
        mask = vals.notna()
        vals = vals[mask]
        wts = wts[mask]

        if len(vals) == 0:
            return None

        denom = float(wts.sum())
        if denom == 0:
            return float(vals.mean())

        return float((vals * wts).sum() / denom)

    grp = map_df.groupby("muscle", sort=False)

    mus = grp.apply(
        lambda g: pd.Series({
            "muscle_score": _weighted_mean_df(g),
            "n_exercises": int(g["exercise"].nunique()),
            "n_total_points": int(pd.to_numeric(g["exercise_points"], errors="coerce").fillna(0).sum()),
        })
    ).reset_index()

    def _status(score):
        if score is None or pd.isna(score):
            return "unknown"
        s = float(score)
        if s >= thr_improve:
            return "improving"
        if s <= thr_regress:
            return "regressing"
        # 在阈值内：稳定（你如果想区分 stalled，可在未来引入“稳定但覆盖足够且长期无提升”）
        return "stable"

    mus["status"] = mus["muscle_score"].apply(_status)

    # 输出表：把证据也带上（哪些动作贡献了这个肌肉判断）
    # MVP：先输出肌肉级表；动作证据可单独在 report 里按需展开
    cols = ["muscle", "status", "muscle_score", "n_exercises", "n_total_points"]
    df_out = mus[cols].sort_values(["status", "muscle"]).reset_index(drop=True)

    status_by_muscle = {row["muscle"]: row["status"] for _, row in df_out.iterrows()}

    # detail：每块肌肉对应的动作证据（report 可展开）
    detail = {}
    for m, g in map_df.groupby("muscle"):
        detail[m] = g.sort_values(["exercise_score", "exercise_points"], ascending=[False, False]).to_dict(orient="records")

    return {
        "skipped": False,
        "muscle_progress_df": df_out,
        "muscle_progress_status_by_muscle": status_by_muscle,
        "muscle_progress_detail_by_muscle": detail,
        "metric_col": metric_col,
        "window_days": window_days,
    }


class MuscleProgressAssessment(Assessment):
    name = "muscle_progress"

    def assess(self, ctx: FeatureContext) -> None:
        perf_all = ctx.artifacts.get("perf_all")
        if perf_all is None:
            perf_all = ctx.artifacts.get("performance_df")
        exercise_lookup = getattr(ctx, "exercise_lookup", None) or ctx.artifacts.get("exercise_lookup") or {}

        rules_raw = ctx.rules.raw if hasattr(ctx.rules, "raw") else getattr(ctx.rules, "__dict__", {})

        out = assess_muscle_progress(
            perf_all=perf_all,
            exercise_lookup=exercise_lookup,
            rules_raw=rules_raw,
        )

        ctx.artifacts["muscle_progress"] = out
        ctx.artifacts["muscle_progress_df"] = out.get("muscle_progress_df")
        ctx.artifacts["muscle_progress_status_by_muscle"] = out.get("muscle_progress_status_by_muscle")
        ctx.artifacts["muscle_progress_detail_by_muscle"] = out.get("muscle_progress_detail_by_muscle")
        ctx.artifacts["muscle_progress_metric_col"] = out.get("metric_col")
        ctx.artifacts["muscle_progress_window_days"] = out.get("window_days")
        mp_df = ctx.artifacts.get("muscle_progress_df")
        print("[MP] ctx.artifacts has muscle_progress_df:", mp_df is not None)
        print("[MP] muscle_progress_df shape:", None if mp_df is None else mp_df.shape)
        if mp_df is not None and not mp_df.empty:
            print("[MP] muscle_progress_df head:\n", mp_df.head(5).to_string(index=False))