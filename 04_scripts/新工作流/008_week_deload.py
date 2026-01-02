#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
008_week_deload.py

功能（前瞻式，完全由 02_configs/rules.yaml 与 02_configs/prescriptions.yaml 驱动）：
  读取 006 的 eval_week.csv（<out>/<SOURCE>/eval_week.csv），
  按 rules.yaml 的判定顺序（PEAK_DELOAD→L2→L1→NORMAL）对“本周→下周”做分级，
  再用 prescriptions.yaml 将分级映射为具体训练建议。

输入：
  --eval-week : eval_week.csv（可选；若不提供，将按 --sources 在 <out>/<SOURCE>/ 下自动查找）
  --rules     : 02_configs/rules.yaml（默认）
  --presc     : 02_configs/prescriptions.yaml（默认）
  --out       : 输出根目录（默认 03_reports/diagnosis），最终写入 <outdir>/<SOURCE>/
  --sources   : 逗号分隔的来源列表（默认 GBM,YL；仅在未提供 --eval-week 时生效）

输出：
  - week_decision.csv  （分级与触发）
  - week_decision.md   （摘要）
  - week_plan.csv      （下一周处方建议）
  - week_plan.md       （摘要）

依赖：pandas, pyyaml
"""
from __future__ import annotations
import argparse
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple
import math
import pandas as pd
import yaml

# ---------------- helpers ----------------

def _get(d: dict, path: str, default=None):
    cur = d
    for k in path.split('.'):
        if not isinstance(cur, dict) or k not in cur:
            return default
        cur = cur[k]
    return cur


def _derive_src_from_path(p: Path) -> str:
    parts = list(p.parts)
    if 'diagnosis' in parts:
        i = parts.index('diagnosis')
        if i + 1 < len(parts):
            return parts[i + 1]
    return p.parent.name


def _default_paths_for_source(out_root: Path, src: str) -> tuple[Path, Path]:
    """返回 (eval_week_csv, out_dir_for_src)"""
    base = out_root / src
    return (base / 'eval_week.csv', base)


def _iso_week_sort(df: pd.DataFrame) -> pd.DataFrame:
    if 'week_start_date' in df.columns:
        return df.sort_values('week_start_date').reset_index(drop=True)
    return df.sort_values(['year','week_id']).reset_index(drop=True)


def _week_id_str(y: int, w: int) -> str:
    return f"{int(y)}W{int(w):02d}"


def _ema(values: List[float], span: int) -> List[float]:
    if not values:
        return []
    alpha = 2 / (span + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(alpha * v + (1 - alpha) * out[-1])
    return out

def _ensure_triggers_col(df: pd.DataFrame) -> None:
    if 'triggers' not in df.columns:
        if 'triggers_raw' in df.columns:
            df['triggers'] = df['triggers_raw']
        else:
            df['triggers'] = ''
    df['triggers'] = df['triggers'].astype('string').fillna('')


def _append_trigger(df: pd.DataFrame, mask: pd.Series, tag: str) -> None:
    _ensure_triggers_col(df)
    s = df.loc[mask, 'triggers'].astype('string').fillna('')
    # 若为空则直接写入 tag，否则在末尾追加 ";tag"
    s = s.apply(lambda x: tag if x == '' else f"{x};{tag}")
    df.loc[mask, 'triggers'] = s

# ---------------- decision engine ----------------

def decide_weeks(df_week: pd.DataFrame, rules: Dict[str, Any]) -> pd.DataFrame:
    """按 rules.yaml 的 week_decision 生成本周→下周的 level 与 triggers。
    需要列：S_week, V_week, num_red_days, （可选）S_week_ref, V_week_ref, Floor_week, week_start_date, year, week_id。
    """
    wk = _iso_week_sort(df_week.copy())

    # 兼容不同列名
    if 'Reds_week' in wk.columns and 'num_red_days' not in wk.columns:
        wk = wk.rename(columns={'Reds_week': 'num_red_days'})
    if 'S_week_ref_med' in wk.columns and 'S_week_ref' not in wk.columns:
        wk = wk.rename(columns={'S_week_ref_med': 'S_week_ref'})

    # 预取规则
    dec = rules.get('week_decision', {})
    priority = dec.get('priority', ["PEAK_DELOAD","L2","L1","NORMAL"])
    peak = dec.get('peak_detect', {}) or {}
    L2 = dec.get('L2', {}) or {}
    L1 = dec.get('L1', {}) or {}

    # 参考中位（如果没给列，则按 lookback 计算一个“至今中位”）
    look = int(_get(dec, 'references.lookback_weeks', 4))

    out_rows = []
    s_hist: List[float] = []
    v_hist: List[float] = []

    for i, row in wk.iterrows():
        S = float(row.get('S_week', float('nan')))
        V = float(row.get('V_week', float('nan')))
        reds = int(row.get('num_red_days', 0))
        y = int(row.get('year', 0)); w = int(row.get('week_id', 0))
        sid = _week_id_str(y, w)

        # audit placeholders
        peak_pri = None; peak_dS_ok = None; peak_ema_ok = None; peak_curv_ok = None; peak_side = None
        L2_s = None; L2_floor = None; L2_v = None; L2_reds = None
        L1_s = None; L1_v = None; L1_reds_eq = None

        # 参考
        if 'S_week_ref' in wk.columns:
            S_ref = float(row['S_week_ref'])
        else:
            start = max(0, i - look + 1)
            S_ref = float(pd.Series(s_hist[start:i+1]).median()) if s_hist else S
        if 'V_week_ref' in wk.columns:
            V_ref = float(row['V_week_ref'])
        else:
            start = max(0, i - look + 1)
            V_ref = float(pd.Series(v_hist[start:i+1]).median()) if v_hist else max(V, 1e-9)

        triggers: List[str] = []
        level = 'NORMAL'

        # ---- 1) 峰顶前瞻（可选） ----
        if peak.get('enable', False) and 'PEAK_DELOAD' in priority:
            K = int(peak.get('lookback_weeks', 6))
            # P95 over过去K周（不含本周）
            s_window = s_hist[-K:] if K > 0 else s_hist
            if s_window:
                import numpy as np
                p95 = float(np.percentile(s_window, 95))
                pri = S / p95 if p95 > 0 else 1.0
            else:
                pri = 0.0
            # ΔS, EMA 动量与二阶差分
            s_seq = s_hist + [S]
            dS = 0.0 if len(s_seq) < 2 else (s_seq[-1] - s_seq[-2])
            ema_span = int(max(2, min(8, peak.get('ema_window', 3))))
            ema_seq = _ema(s_seq, ema_span)
            ema_slope = 0.0 if len(ema_seq) < 2 else (ema_seq[-1] - ema_seq[-2])
            curvature_neg = False
            if len(s_seq) >= 3:
                curvature_neg = (s_seq[-1] - 2*s_seq[-2] + s_seq[-3]) < 0

            side_ok = False
            v_rel_min = peak.get('side_evidence', {}).get('v_rel_min')
            reds_min = peak.get('side_evidence', {}).get('reds_min')
            if v_rel_min is not None and V_ref > 0:
                side_ok = side_ok or (V / V_ref >= float(v_rel_min))
            if reds_min is not None:
                side_ok = side_ok or (reds >= int(reds_min))

            peak_pri = (pri >= float(peak.get('pri_min', 0.99)))
            peak_dS_ok = (abs(dS) <= float(peak.get('delta_s_abs_max', 0.003)))
            peak_ema_ok = (ema_slope <= 0)
            peak_curv_ok = (not peak.get('curvature_neg', False) or curvature_neg)
            peak_side = side_ok
            if peak_pri and peak_dS_ok and peak_ema_ok and peak_curv_ok and peak_side:
                level = peak.get('decision', 'PEAK_DELOAD')
                triggers.append('peak_detect')

        # ---- 2) L2 强信号 ----
        if level == 'NORMAL' and 'L2' in priority:
            L2_s = ('s_week_floor' in L2) and (S <= float(L2['s_week_floor']))
            L2_floor = ('floor_week_floor' in L2 and 'Floor_week' in wk.columns) and (float(row['Floor_week']) <= float(L2['floor_week_floor']))
            L2_v = ('v_week_mult' in L2 and V_ref > 0) and (V >= float(L2['v_week_mult']) * V_ref)
            L2_reds = ('reds_week_min' in L2) and (reds >= int(L2['reds_week_min']))
            if any([L2_s, L2_floor, L2_v, L2_reds]):
                level = 'L2'
                triggers.append('L2')

        # ---- 3) L1 中等信号（仅在未触发 L2 时） ----
        if level == 'NORMAL' and 'L1' in priority:
            L1_s = ('s_week_floor' in L1) and (S <= float(L1['s_week_floor']))
            L1_v = ('v_week_mult' in L1 and V_ref > 0) and (V >= float(L1['v_week_mult']) * V_ref)
            L1_reds_eq = ('reds_week_eq' in L1) and (reds == int(L1['reds_week_eq']))
            if any([L1_s, L1_v, L1_reds_eq]):
                level = 'L1'
                triggers.append('L1')

        # ---- 4) NORMAL ----
        if level == 'NORMAL':
            triggers.append('NORMAL')

        # 记录
        out_rows.append({
            'year': y,
            'week_id': w,
            'week_start_date': row.get('week_start_date', ''),
            'S_week': S,
            'V_week': V,
            'num_red_days': reds,
            'S_week_ref': S_ref,
            'V_week_ref': V_ref,
            'level_raw': level,
            'triggers_raw': ';'.join(triggers),
            # audit fields
            'peak_pri_ok': peak_pri,
            'peak_delta_ok': peak_dS_ok,
            'peak_ema_ok': peak_ema_ok,
            'peak_curv_ok': peak_curv_ok,
            'peak_side_ok': peak_side,
            'L2_s_week_floor': L2_s,
            'L2_floor_week_floor': L2_floor,
            'L2_v_week_mult': L2_v,
            'L2_reds_min': L2_reds,
            'L1_s_week_floor': L1_s,
            'L1_v_week_mult': L1_v,
            'L1_reds_eq': L1_reds_eq,
        })

        # 更新历史
        s_hist.append(S)
        v_hist.append(V)

    return pd.DataFrame(out_rows)

# ----------- hysteresis/post-process -----------
def apply_hysteresis(df_dec: pd.DataFrame, rules: Dict[str, Any]) -> pd.DataFrame:
    hys = rules.get('hysteresis', {}) or {}
    out = df_dec.copy()

    _ensure_triggers_col(out)

    # two greens → PROGRESS
    tg = hys.get('two_greens_progress', {})
    if tg.get('enable', False):
        win = int(tg.get('window_weeks', 2))
        s_min = float(tg.get('s_min', 1.01))
        v_rel_max = float(tg.get('v_rel_max', 1.10))
        reds_max = int(tg.get('reds_max', 0))
        # 逐周检查最近 win 周是否均满足
        flags = []
        for i in range(len(out)):
            l = max(0, i - win + 1)
            sub = out.iloc[l:i+1]
            ok = (
                len(sub) == win and
                (sub['S_week'] >= s_min).all() and
                (sub['num_red_days'] <= reds_max).all() and
                (sub['V_week'] / sub['V_week_ref'] <= v_rel_max).all()
            )
            flags.append(ok)
        out['two_greens'] = flags
        mask = out['two_greens']
        out.loc[mask, 'level'] = tg.get('effect', 'PROGRESS')
        _append_trigger(out, mask, 'two_greens')

    # one yellow conservative → 至少 L1（若原判更严，则保留更严）
    if hys.get('one_yellow_conservative', False):
        # 这里以阈值近似：S_week in [0.97,1.00)
        mask_y = (out['S_week'] >= 0.97) & (out['S_week'] < 1.00)
        mask = mask_y
        out.loc[mask & (out['level'].isin(['NORMAL'])), 'level'] = 'L1'
        _append_trigger(out, mask, 'one_yellow')

    # one red deload → 至少 L2
    if hys.get('one_red_deload', False):
        mask_r = (out['S_week'] < 0.97) | (out['num_red_days'] >= 1)
        mask = mask_r
        out.loc[mask & (out['level'].isin(['NORMAL','L1'])), 'level'] = 'L2'
        _append_trigger(out, mask, 'one_red')

    # 若没有上述触发，或存在未覆盖的 NaN，回填为 level_raw
    if 'level' not in out.columns:
        out['level'] = out['level_raw']
    else:
        out['level'] = out['level'].astype('string')
        out['level'] = out['level'].fillna(out['level_raw'].astype('string'))

    # 触发字段同样做空值回填
    _ensure_triggers_col(out)
    if 'triggers_raw' in out.columns:
        empty_mask = out['triggers'].astype('string').fillna('') == ''
        out.loc[empty_mask, 'triggers'] = out.loc[empty_mask, 'triggers_raw'].astype('string').fillna('')

    return out

# ----------- prescription mapping -----------
def map_to_prescriptions(df: pd.DataFrame, presc: Dict[str, Any]) -> pd.DataFrame:
    levels = presc.get('levels', {}) or {}
    out = []
    for _, r in df.iterrows():
        raw_lvl = r.get('level', r.get('level_raw', 'NORMAL'))
        lvl = ('' if pd.isna(raw_lvl) else str(raw_lvl)).upper()
        if lvl in ('', 'NAN', 'NA', 'NONE'):
            lvl = str(r.get('level_raw', 'NORMAL')).upper()
        p = levels.get(lvl, levels.get('NORMAL', {}))
        out.append({
            'year': int(r['year']),
            'week_id': int(r['week_id']),
            'week_start_date': r.get('week_start_date', ''),
            'level': lvl,
            'sets': p.get('sets', ''),
            'rir': p.get('rir', ''),
            'notes': p.get('notes', ''),
            'triggers': r.get('triggers', r.get('triggers_raw','')),
        })
    return pd.DataFrame(out)

# -------------- IO & main --------------

# --------- run one pipeline -----------
def _run_one(eval_week_csv: Path, rules: Dict[str, Any], presc: Dict[str, Any], out_dir: Path, src: str, debug: bool = False):
    df_week = pd.read_csv(eval_week_csv)
    df_week = _iso_week_sort(df_week)

    dec_raw = decide_weeks(df_week, rules)
    dec = apply_hysteresis(dec_raw, rules)

    if debug:
        wd = dec.copy()
    else:
        wd = dec[['year','week_id','week_start_date','S_week','V_week','num_red_days','S_week_ref','V_week_ref','level','triggers']].copy()
    wd.to_csv(out_dir / 'week_decision.csv', index=False, encoding='utf-8-sig')
    md = [f"# 周减载判断 ({src})\n"]
    for _, r in wd.iterrows():
        md.append(f"- {_week_id_str(r['year'], r['week_id'])} @ {str(r.get('week_start_date',''))}: {r['level']} (triggers={r['triggers']})")
    (out_dir / 'week_decision.md').write_text('\n'.join(md), encoding='utf-8')

    # 输出 week_plan（处方）
    plan = map_to_prescriptions(wd, presc)
    plan.to_csv(out_dir / 'week_plan.csv', index=False, encoding='utf-8-sig')
    mdp = [f"# 下周处方建议 ({src})\n"]
    for _, r in plan.iterrows():
        mdp.append(f"- {_week_id_str(r['year'], r['week_id'])} → next week: {r['level']} | sets={r['sets']} | rir={r['rir']} | {r['notes']}")
    (out_dir / 'week_plan.md').write_text('\n'.join(mdp), encoding='utf-8')

    if debug:
        audit_path = out_dir / 'week_decision_audit.csv'
        dec_raw.to_csv(audit_path, index=False, encoding='utf-8-sig')
        # 打印最近一周的审计摘要
        last = dec_raw.tail(1).iloc[0]
        print('[DEBUG] 最近一周判定：', last.get('level_raw'))
        print('[DEBUG] 条件：', {
            'peak_pri_ok': last.get('peak_pri_ok'),
            'peak_delta_ok': last.get('peak_delta_ok'),
            'peak_ema_ok': last.get('peak_ema_ok'),
            'peak_curv_ok': last.get('peak_curv_ok'),
            'peak_side_ok': last.get('peak_side_ok'),
            'L2_s_week_floor': last.get('L2_s_week_floor'),
            'L2_floor_week_floor': last.get('L2_floor_week_floor'),
            'L2_v_week_mult': last.get('L2_v_week_mult'),
            'L2_reds_min': last.get('L2_reds_min'),
            'L1_s_week_floor': last.get('L1_s_week_floor'),
            'L1_v_week_mult': last.get('L1_v_week_mult'),
            'L1_reds_eq': last.get('L1_reds_eq'),
        })

    print(f"[OK] [{src}] week_decision.csv → {out_dir / 'week_decision.csv'}")
    print(f"[OK] [{src}] week_plan.csv     → {out_dir / 'week_plan.csv'}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='周级前瞻分级与处方（rules.yaml → prescriptions.yaml）')
    ap.add_argument('--eval-week', type=Path, default=None,
                    help='eval_week.csv；若不提供，将按 --sources 在 <out>/<SOURCE>/ 下自动查找')
    ap.add_argument('--rules', type=Path, default=Path('02_configs/rules.yaml'),
                    help='规则配置（默认 02_configs/rules.yaml）')
    ap.add_argument('--presc', type=Path, default=Path('02_configs/prescriptions.yaml'),
                    help='处方配置（默认 02_configs/prescriptions.yaml）')
    ap.add_argument('--out', type=Path, default=Path('03_reports/diagnosis'),
                    help='输出根目录（默认 03_reports/diagnosis），最终写入 <outdir>/<SOURCE>/*')
    ap.add_argument('--sources', type=str, default='GBM,YL',
                    help='逗号分隔的来源列表（默认 GBM,YL；仅在未提供 --eval-week 时生效）')
    ap.add_argument('--debug', action='store_true', help='输出规则命中审计（*_audit.csv）并在控制台显示触发细节')
    args = ap.parse_args(argv)

    rules = yaml.safe_load(args.rules.read_text(encoding='utf-8'))
    presc = yaml.safe_load(args.presc.read_text(encoding='utf-8'))

    # 单文件模式
    if args.eval_week and args.eval_week.exists():
        src = _derive_src_from_path(args.eval_week)
        out_dir = _default_paths_for_source(args.out, src)[1]
        out_dir.mkdir(parents=True, exist_ok=True)
        _run_one(args.eval_week, rules, presc, out_dir, src, debug=args.debug)
        return 0

    # 多来源模式
    any_ok = False
    for src in [s.strip() for s in str(args.sources).split(',') if s.strip()]:
        eval_week_csv, out_dir = _default_paths_for_source(args.out, src)
        if not eval_week_csv.exists():
            print(f"[WARN] 未找到 {src} 的 eval_week.csv，跳过。")
            continue
        out_dir.mkdir(parents=True, exist_ok=True)
        _run_one(eval_week_csv, rules, presc, out_dir, src, debug=args.debug)
        any_ok = True

    if not any_ok:
        print("[ERROR] 未提供 --eval-week，且未能在 --out/<SOURCE>/ 下定位任何来源的 eval_week.csv。")
        return 2
    return 0

if __name__ == '__main__':
    import sys
    sys.exit(main())