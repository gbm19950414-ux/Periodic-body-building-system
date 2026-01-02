#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
006_eval_performance.py

功能（基于 02_configs/matrix.yaml 的口径）：
  从 000_e1rm.py 产出的 daily_exercise_e1rm.csv 读取 (date, name, muscle, e1rm)，
  按 matrix.yaml 的 movement/day/week 定义计算并输出：
    - eval_moves.csv ：含 baseline28、rel_state（以及原始 e1rm）
    - eval_daily.csv ：S_day, V_day, Floor_day, 以及动作计数/比例
    - eval_week.csv  ：S_week, V_week, num_red_days 及参考中位数

输入：
  --daily : Path to daily_exercise_e1rm.csv（可选；未提供则按 --sources 自动查找）
  --matrix: 02_configs/matrix.yaml（默认）
  --out   : 输出根目录（默认 03_reports/diagnosis），最终写入 <outdir>/<SOURCE>/
  --sources: 逗号分隔来源列表（默认 GBM,YL）

依赖：pandas, pyyaml
"""
from __future__ import annotations
import argparse
from pathlib import Path
from dataclasses import dataclass
from typing import List, Dict, Tuple, Optional, Any
import pandas as pd
import yaml
import math

# -------------- utils --------------

def winsorize_series(s: pd.Series, pct: float | None) -> pd.Series:
    if pct is None or pct <= 0:
        return s
    lower = s.quantile(pct)
    upper = s.quantile(1 - pct)
    return s.clip(lower, upper)


def mad(series: pd.Series) -> float:
    med = series.median()
    return float((series - med).abs().median())


def stdev(series: pd.Series) -> float:
    return float(series.std(ddof=0))


# -------------- config helpers --------------

def _get(d: dict, path: str, default=None):
    cur = d
    for k in path.split('.'):
        if not isinstance(cur, dict) or k not in cur:
            return default
        cur = cur[k]
    return cur


# -------------- core calcs --------------

def compute_rel(df_daily: pd.DataFrame, matrix: Dict[str, Any]) -> pd.DataFrame:
    """基于 matrix.yaml：movement.baseline28.* 配置计算 baseline 与 rel_state。
    - baseline = 过去 window_days 的 e1RM 分位峰值（不含当日），默认 P90；
    - 冷启动：若窗口内无历史，使用“至今最大”或“当日值”；
    - 可选 winsorize：movement.relative_indices.rel_state_winsor_pct
    """
    window_days = int(_get(matrix, 'movement.baseline28.window_days', 28))
    peak_pct    = float(_get(matrix, 'movement.baseline28.peak_percentile', 0.90))
    cold_start  = str(_get(matrix, 'movement.baseline28.cold_start', 'max_to_date_or_today'))
    winsor_pct  = float(_get(matrix, 'movement.relative_indices.rel_state_winsor_pct', 0.0) or 0.0)

    df = df_daily.copy()
    df['date'] = pd.to_datetime(df['date'])

    out_list = []
    for name, sub in df.groupby('name'):
        sub = sub.sort_values('date').reset_index(drop=True)
        baselines = []
        rels = []
        for i, row in sub.iterrows():
            d = row['date']
            cutoff = d - pd.Timedelta(days=window_days)
            prev = sub[(sub['date'] < d) & (sub['date'] >= cutoff)]
            if prev.empty:
                if cold_start == 'today':
                    baseline = float(row['e1rm'])
                else:  # 'max_to_date_or_today'
                    up_to_now = sub.loc[:i, 'e1rm']
                    baseline = float(up_to_now.max()) if not up_to_now.empty else float(row['e1rm'])
            else:
                # 稳健峰值：用分位数近似“峰值”
                baseline = float(prev['e1rm'].quantile(peak_pct))
            baselines.append(baseline)
            rels.append(row['e1rm'] / baseline if baseline else 1.0)
        sub['baseline28'] = baselines
        sub['rel_state_raw'] = rels
        sub['rel_state'] = winsorize_series(sub['rel_state_raw'], winsor_pct)
        out_list.append(sub)

    out = pd.concat(out_list, ignore_index=True)

    # 可选：长期进步指标 rel_progress = e1RM / e1RM_PR（若 e1RM_PR 列存在）
    if 'e1RM_PR' in out.columns:
        with pd.option_context('mode.use_inf_as_na', True):
            out['rel_progress'] = out['e1rm'] / out['e1RM_PR']
    return out


def compute_day_level(df_rel: pd.DataFrame, matrix: Dict[str, Any]) -> pd.DataFrame:
    on = str(_get(matrix, 'day.aggregates.S_day.on', 'rel_state'))
    s_method = str(_get(matrix, 'day.aggregates.S_day.method', 'mean')).lower()
    v_disp   = str(_get(matrix, 'day.aggregates.V_day.dispersion', 'MAD')).upper()
    floor_on = str(_get(matrix, 'day.aggregates.Floor_day.on', on))

    # 权重：复合/孤立（若 df 有列 movement_class，可加权；否则退化为等权）
    w_comp = float(_get(matrix, 'day.aggregates.S_day.weighted_mean.weight_compound', 1.0))
    w_iso  = float(_get(matrix, 'day.aggregates.S_day.weighted_mean.weight_isolation', 1.0))

    df = df_rel.copy()
    df['date'] = pd.to_datetime(df['date'])
    # 计算权重（若无 movement_class 列，则统一权重=1）
    if 'movement_class' in df.columns and s_method == 'weighted_mean':
        df['_w'] = df['movement_class'].map({'compound': w_comp, 'isolation': w_iso}).fillna(1.0)
    else:
        df['_w'] = 1.0

    def _agg_day(sub: pd.DataFrame) -> pd.Series:
        vals = sub[on].astype(float)
        if s_method == 'median':
            S = float(vals.median())
        elif s_method == 'weighted_mean':
            S = float((vals * sub['_w']).sum() / sub['_w'].sum()) if sub['_w'].sum() > 0 else float(vals.mean())
        else:
            S = float(vals.mean())
        V = mad(vals) if v_disp == 'MAD' else stdev(vals)
        Floor = float(sub[floor_on].min())
        # 颜色计数（若 action_color 列存在）
        if 'action_color' in sub.columns:
            num_red = int((sub['action_color'] == 'red').sum())
            num_yel = int((sub['action_color'] == 'yellow').sum())
        else:
            num_red = int((vals < 0.97).sum())
            num_yel = int(((vals >= 0.97) & (vals < 1.00)).sum())
        n_moves = int(len(sub))
        reds_ratio = (num_red / n_moves) if n_moves > 0 else 0.0
        yellows_ratio = (num_yel / n_moves) if n_moves > 0 else 0.0
        return pd.Series({
            'S_day': S,
            'V_day': V,
            'Floor_day': Floor,
            'num_moves': n_moves,
            'num_red_moves': num_red,
            'num_yellow_moves': num_yel,
            'reds_ratio': reds_ratio,
            'yellows_ratio': yellows_ratio,
        })

    out = df.groupby('date').apply(_agg_day).reset_index()
    return out


def compute_cycle_level(df_day: pd.DataFrame, cycles_median_window: int) -> pd.DataFrame:
    """[Deprecated path] 若未来在 matrix.yaml 定义 cycle 聚合再启用。当前返回空 DataFrame。"""
    return pd.DataFrame(columns=['cycle_id','S_cycle','V_cycle','Floor_cycle','Reds_cycle','n_days','S_cycle_ref_med'])


def compute_week_level(df_day: pd.DataFrame, matrix: Dict[str, Any]) -> pd.DataFrame:
    look = int(_get(matrix, 'week.references.S_week_ref.lookback_weeks', 4))
    df = df_day.copy()
    df['year'] = df['date'].dt.isocalendar().year.astype(int)
    df['week_id'] = df['date'].dt.isocalendar().week.astype(int)

    agg = df.groupby(['year','week_id'], as_index=False).agg(
        S_week=('S_day', 'mean'),
        V_week=('S_day', mad),
        num_red_days=('num_red_moves', lambda s: int((s > 0).sum())),
        n_days=('S_day', 'count'),
    )
    # 为每个 year/week 计算具体周起始日期（ISO 周的周一）
    agg['week_start_date'] = pd.to_datetime(agg['year'].astype(str) + agg['week_id'].astype(str) + '1', format='%G%V%u')

    # 参考中位数（滚动窗口，包括当前周，便于作为“至今”参考；如需严格历史，可改为 [:i-1]）
    ref = []
    for i in range(len(agg)):
        start = max(0, i - look + 1)
        ref.append(float(agg.loc[start:i, 'S_week'].median()))
    agg['S_week_ref'] = ref

    refv = []
    for i in range(len(agg)):
        start = max(0, i - look + 1)
        refv.append(float(agg.loc[start:i, 'V_week'].median()))
    agg['V_week_ref'] = refv
    return agg


# -------------- auto-discovery helpers --------------

def _is_date_dir(name: str) -> bool:
    try:
        pd.to_datetime(name, format='%Y-%m-%d')
        return True
    except Exception:
        return False


def find_latest_daily_for_source(src: str) -> Optional[Path]:
    base = Path('03_reports/diagnosis') / src
    # 1) 新的固定路径（无日期子目录）
    fixed = base / 'daily_exercise_e1rm.csv'
    if fixed.exists():
        return fixed
    # 2) 兼容旧的日期子目录布局
    if base.exists() and base.is_dir():
        date_dirs = [p for p in base.iterdir() if p.is_dir() and _is_date_dir(p.name)]
        if date_dirs:
            latest_dir = sorted(date_dirs, key=lambda p: p.name)[-1]
            cand = latest_dir / 'daily_exercise_e1rm.csv'
            if cand.exists():
                return cand
        # 3) 兼容 literal "latest"
        cand = base / 'latest' / 'daily_exercise_e1rm.csv'
        if cand.exists():
            return cand
    return None


def _derive_src_from_daily_path(p: Path) -> str:
    parts = list(p.parts)
    # try to find 'diagnosis' segment and take the next as source
    if 'diagnosis' in parts:
        i = parts.index('diagnosis')
        if i + 1 < len(parts):
            return parts[i + 1]
    # fallback to parent directory name
    return p.parent.name


def run_one(daily_csv: Path, matrix_path: Path, out_dir: Optional[Path], src: str) -> Tuple[Path, Optional[Path], Path]:
    df = pd.read_csv(daily_csv)
    matrix = yaml.safe_load(matrix_path.read_text(encoding='utf-8'))

    # 计算 movement-level 的 baseline 与 rel_state
    df_rel = compute_rel(df, matrix)
    # 日级聚合
    df_day = compute_day_level(df_rel, matrix)
    # 周级聚合
    df_week = compute_week_level(df_day, matrix)

    # 输出
    out_base = out_dir or Path('03_reports/diagnosis')
    out = Path(out_base) / src
    out.mkdir(parents=True, exist_ok=True)

    # 明细
    p_moves = out / 'eval_moves.csv'
    keep_cols = [c for c in ['date','name','muscle','e1rm','baseline28','rel_state','rel_progress','action_color'] if c in df_rel.columns]
    m = df_rel.copy()
    if pd.api.types.is_datetime64_any_dtype(m['date']):
        m['date'] = m['date'].dt.strftime('%Y-%m-%d')
    m[keep_cols].to_csv(p_moves, index=False, encoding='utf-8-sig')

    # 日/周
    p_day = out / 'eval_daily.csv'
    p_wk  = out / 'eval_week.csv'
    df_day.to_csv(p_day, index=False, encoding='utf-8-sig')
    df_week.to_csv(p_wk,  index=False, encoding='utf-8-sig')

    return p_day, None, p_wk


# -------------- IO & main --------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='运动表现评估（日/周；基于 matrix.yaml）')
    ap.add_argument('--daily', type=Path, default=None,
                    help='指定单个 daily_exercise_e1rm.csv。若不提供，将按 --sources 自动查找最新文件并分别运行。')
    ap.add_argument('--matrix', type=Path, default=Path('02_configs/matrix.yaml'),
                    help='02_configs/matrix.yaml（默认）')
    ap.add_argument('--out', type=Path, default=None, help='输出根目录（默认 03_reports/diagnosis），最终写入 <outdir>/<SOURCE>/*.csv')
    ap.add_argument('--sources', type=str, default='GBM,YL',
                    help='逗号分隔的来源列表（默认 GBM,YL）。当未显式提供 --daily 时，将为每个来源自动定位最新 daily_exercise_e1rm.csv 并独立运行。')
    args = ap.parse_args(argv)

    # 若显式提供了 --daily 且存在，则仅处理该文件
    if args.daily and Path(args.daily).exists():
        # derive source from daily path parts
        src = _derive_src_from_daily_path(Path(args.daily))
        p_day, _p_cyc, p_wk = run_one(Path(args.daily), args.matrix, out_dir=args.out, src=src)
        print(f'[OK] [{src}] eval_daily.csv → {p_day}')
        print(f'[OK] [{src}] eval_week.csv  → {p_wk}')
        return 0

    # 否则按 --sources 自动查找最新日期文件，并为每个来源分别运行
    sources = [s.strip() for s in str(args.sources).split(',') if s.strip()]
    any_ok = False
    for src in sources:
        daily_csv = find_latest_daily_for_source(src)
        if daily_csv is None:
            print(f'[WARN] 未找到 {src} 的 latest daily_exercise_e1rm.csv，跳过。')
            continue
        p_day, _p_cyc, p_wk = run_one(daily_csv, args.matrix, out_dir=args.out, src=src)
        print(f'[OK] [{src}] eval_daily.csv → {p_day}')
        print(f'[OK] [{src}] eval_week.csv  → {p_wk}')
        any_ok = True

    if not any_ok:
        print('[ERROR] 未提供 --daily，且按 --sources 未能定位任何来源的最新 daily_exercise_e1rm.csv。')
        return 2
    return 0

if __name__ == '__main__':
    import sys
    sys.exit(main())