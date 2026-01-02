#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
before_training.py

功能（开练前总览）：
1) 读取 02_configs/splits.yml 判定“今天的训练部位”（或通过 --report-date 指定日期）。
2) 从 02_configs/exercises.yml 中筛出这些部位的动作，按 equipment 排序。
3) 从 01_data/merged_logs.yaml（可改 --yaml）中计算：
   - 上次训练最佳 e1RM 组（最近一次训练日内 e1RM 最大的那组）
   - 历史最佳 e1RM 组（全历史 e1RM 最大的那组）
   并回填参数：date、weight、rep、rir、rest。
4) 以表格图片输出到 outdir/report_date/today_training_summary.png（默认 outdir=03_reports）。
5) 另外：汇总“每天 × 每个动作”的当日最佳 e1RM （按日取 top-1）为一张表，可保存为 CSV（见 --export-daily-e1rm-csv）。
6) 支持同时从两份源文件运行：GBM=01_data/merged_logs.yaml，YL=01_data/merged_YL_logs.yaml；
   分别输出到 03_reports/GBM 和 03_reports/YL；“每天×动作”的 e1RM 表也分别导出。

用法（项目根目录执行）：
    python before_training.py \
        --yaml 01_data/merged_logs.yaml \
        --exercises 02_configs/exercises.yml \
        --splits 02_configs/splits.yml \
        --report-date 2025-10-17 \
        --outdir 03_reports

备注：
- e1RM 采用 Epley：e1RM = weight * (1 + (reps + max(RIR,0)) / 30)；RIR 缺失按 0 处理。
- merged_logs.yaml 期望字段：date / name / weight / rep / rir / rest（大小写/中英文不严格，脚本会尽量兼容）。
"""

from __future__ import annotations
import argparse
import math
from datetime import date as date_cls
from pathlib import Path

import yaml
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.font_manager as fm

# ------------------------- 常量 -------------------------

# 设备排序（你可按需调整）
EQUIP_ORDER = {
    "barbell": 0,
    "dumbbell": 1,
    "smith": 2,
    "machine": 3,
    "cable": 4,
    "bodyweight": 5,
    "other": 6,
    "": 7,
    None: 7,
}

# ------------------------- 工具函数 -------------------------

def _norm_space(s: str) -> str:
    if s is None:
        return ""
    s = str(s).replace("\u3000", " ").strip()
    import re
    return re.sub(r"\s+", " ", s)

def _to_float_or_none(x):
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    try:
        v = float(x)
        return 0.0 if abs(v) < 1e-9 else v
    except Exception:
        return None

def _safe_date_to_str(x) -> str:
    from datetime import datetime
    # Excel 序列号（1900 系统）
    if isinstance(x, (int, float)) and 20000 < x < 60000:
        try:
            return (datetime(1899, 12, 30) + pd.to_timedelta(x, unit="D")).date().isoformat()
        except Exception:
            pass
    if isinstance(x, (pd.Timestamp, datetime)):
        return x.date().isoformat()
    if isinstance(x, date_cls):
        return x.isoformat()
    s = str(x).strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y%m%d"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except Exception:
            pass
    try:
        return pd.to_datetime(s).date().isoformat()
    except Exception:
        return s

def e1rm_epley(weight: float, reps: float, rir: float | None) -> float | None:
    if weight is None or reps is None:
        return None
    reps_eff = float(reps) + (float(rir) if rir is not None else 0.0)
    if reps_eff < 0:
        reps_eff = 0.0
    return float(weight) * (1.0 + reps_eff / 30.0)

def load_yaml_any(path: Path):
    if not path.exists():
        return {}  # splits 默认空字典
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}

def load_yaml_list(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or []
    if not isinstance(data, list):
        raise ValueError(f"YAML 不是列表: {path}")
    return data

# ------------------------- 名称规范化 -------------------------

def build_alias_map(exercises_yml: Path) -> dict[str, str]:
    with exercises_yml.open("r", encoding="utf-8") as f:
        ex = yaml.safe_load(f) or []
    mapping = {}
    for item in ex:
        name_cn = _norm_space(item.get("name_cn", ""))
        if not name_cn:
            continue
        mapping[_norm_space(name_cn)] = name_cn
        for alias in item.get("aliases_cn", []) or []:
            alias = _norm_space(alias)
            if alias:
                mapping[alias] = name_cn
    return mapping

def canonicalize(name: str, alias_map: dict[str, str]) -> str:
    n = _norm_space(name)
    if n in alias_map:
        return alias_map[n]
    no_space = n.replace(" ", "")
    for k, v in alias_map.items():
        if k.replace(" ", "") == no_space:
            return v
    return n

# ------------------------- 今天的部位与动作 -------------------------

def _weekday_index_for(report_date: str | None) -> int:
    try:
        d = pd.to_datetime(report_date).date() if report_date else date_cls.today()
    except Exception:
        d = date_cls.today()
    return d.weekday()  # Mon=0

def build_today_exercises_from_splits(splits_path: Path, exercises_path: Path, report_date: str | None, day_index_override: int | None = None):
    splits = load_yaml_any(splits_path)
    with exercises_path.open("r", encoding="utf-8") as f:
        exercises = yaml.safe_load(f) or []

    def _infer_equipment(name):
        name = name.lower()
        if any(k in name for k in ["杠铃", "barbell"]): return "barbell"
        if any(k in name for k in ["哑铃", "dumbbell"]): return "dumbbell"
        if any(k in name for k in ["史密斯", "smith"]): return "smith"
        if any(k in name for k in ["器", "机", "machine"]): return "machine"
        if any(k in name for k in ["绳", "cable"]): return "cable"
        if any(k in name for k in ["自重", "push-up", "pull-up", "body"]): return "bodyweight"
        return "other"

    days = []
    if isinstance(splits, dict):
        days = (splits.get("PPLx2", {}) or {}).get("days", []) or splits.get("days", []) or []
    idx = day_index_override if day_index_override is not None else _weekday_index_for(report_date)
    day = days[idx % max(len(days), 1)] if days else {"name": f"Day{idx+1}", "muscles": []}
    day_name = day.get("name", f"Day{idx+1}")
    muscles = day.get("muscles", []) or []

    # 基于 splits 的 priorities 进行筛选与排序（priority=0 剔除）
    # splits 示例：day 中有 `muscles: [m1, m2, ...]` 与 `priorities: {m1:2, m2:1, ...}`
    priorities_map = day.get("priorities", {}) or {}
    # 默认优先级为 1（若未在 priorities_map 中出现）
    muscle_priorities = {m: int(priorities_map.get(m, 1)) for m in muscles}
    # 剔除 priority=0 的肌肉
    muscles = [m for m in muscles if muscle_priorities.get(m, 1) != 0]

    rows = []
    for ex in exercises:
        if not isinstance(ex, dict):
            continue
        if ex.get("bodypart") in muscles:
            if not ex.get("equipment"):
                ex["equipment"] = _infer_equipment(ex.get("name_cn", ""))
            rows.append(ex)

    rows = [ex for ex in rows if ex.get("bodypart") in muscles]

    rows.sort(key=lambda ex: (
        -muscle_priorities.get(ex.get('bodypart'), 0),  # priority 高的（2）在前
        EQUIP_ORDER.get(ex.get("equipment", ""), 99),
        ex.get("name_cn", "")
    ))
    return day_name, muscles, rows, muscle_priorities

 # ------------------------- 预计算：统一构建带 e1RM 的 DataFrame -------------------------

def build_precomputed_df(items: list[dict], alias_map: dict[str, str]) -> pd.DataFrame:
    """把原始 items 规范为一个可复用的 DataFrame，并在这里统一计算 e1RM。
    返回列：date(日期型)、name_cn、weight、reps、rir、rest、e1rm
    """
    recs = []
    for it in items:
        name = canonicalize(it.get("name", ""), alias_map)
        dt = pd.to_datetime(_safe_date_to_str(it.get("date")), errors="coerce")
        w = _to_float_or_none(it.get("weight"))
        r = _to_float_or_none(it.get("rep"))
        rir = _to_float_or_none(it.get("rir"))
        rest = _to_float_or_none(it.get("rest"))
        e = e1rm_epley(w, r, rir)
        recs.append({
            "date": dt,
            "name_cn": name,
            "weight": w,
            "reps": r,
            "rir": rir,
            "rest": rest,
            "e1rm": e,
        })
    df = pd.DataFrame(recs)
    if df.empty:
        return pd.DataFrame(columns=["date","name_cn","weight","reps","rir","rest","e1rm"])
    # 只保留有日期的记录
    df = df.dropna(subset=["date"]).copy()
    return df

# ------------------------- 从日志提取最佳组 -------------------------

def extract_best_sets_from_df(df: pd.DataFrame, ex_rows: list[dict]):
    """基于已经预计算好的 df（含 e1RM），为 ex_rows 中的每个动作提取：
    - 最近一次训练日内 e1RM 最大的那组（last_best）
    - 全历史 e1RM 最大的那组（all_time_best）
    返回结构与原先一致。
    """
    results = []
    if df is None or df.empty:
        # 没有任何记录时，也要为 ex_rows 返回占位
        for ex in ex_rows:
            results.append({
                "name_cn": _norm_space(ex.get("name_cn", "")),
                "bodypart": ex.get("bodypart", ""),
                "equipment": ex.get("equipment", ""),
                "last_best": None,
                "all_time_best": None,
            })
        return results

    for ex in ex_rows:
        name_cn = _norm_space(ex.get("name_cn", ""))
        bodypart = ex.get("bodypart", "")
        equipment = ex.get("equipment", "")
        sub = df[df["name_cn"] == name_cn].copy()
        if sub.empty:
            results.append({
                "name_cn": name_cn,
                "bodypart": bodypart,
                "equipment": equipment,
                "last_best": None,
                "all_time_best": None,
            })
            continue

        valid = sub.dropna(subset=["e1rm"]).copy()
        last_row = None
        best_row = None
        if not valid.empty:
            last_dt = valid["date"].max()
            last_sub = valid[valid["date"] == last_dt].sort_values("e1rm", ascending=False)
            last_row = last_sub.iloc[0]
            best_row = valid.sort_values("e1rm", ascending=False).iloc[0]

        def pack(row):
            if row is None:
                return None
            return {
                "date": (row["date"].date().isoformat() if pd.notna(row["date"]) else None),
                "weight": row.get("weight"),
                "rep": (int(row.get("reps")) if row.get("reps") is not None and not math.isnan(row.get("reps")) else None),
                "rir": (float(row.get("rir")) if row.get("rir") is not None and not math.isnan(row.get("rir")) else None),
                "rest": row.get("rest"),
                "e1rm": (float(row.get("e1rm")) if row.get("e1rm") is not None and not math.isnan(row.get("e1rm")) else None),
            }

        results.append({
            "name_cn": name_cn,
            "bodypart": bodypart,
            "equipment": equipment,
            "last_best": pack(last_row),
            "all_time_best": pack(best_row),
        })
    return results

def _format_cell(info: dict | None) -> str:
    if not info:
        return "—"
    parts = []
    if info.get("date"):
        parts.append(str(info["date"]))
    w = info.get("weight")
    if w is not None and not (isinstance(w, float) and math.isnan(w)):
        if abs(w - round(w)) < 1e-6:
            parts.append(f"{int(round(w))} kg")
        else:
            parts.append(f"{w:.2f} kg")
    r = info.get("rep")
    if r is not None and not (isinstance(r, float) and math.isnan(r)):
        parts.append(f"{int(r)} reps")
    rir = info.get("rir")
    if rir is not None and not (isinstance(rir, float) and math.isnan(rir)):
        parts.append(f"RIR {rir:g}")
    rest = info.get("rest")
    if rest not in (None, "", float("nan")):
        parts.append(f"rest {rest}")
    return ", ".join(parts) if parts else "—"

# ------------------------- 日×动作 e1RM 表构建 -------------------------

def build_daily_exercise_e1rm_table_from_df(df: pd.DataFrame) -> pd.DataFrame:
    """返回“每天 × 每个动作”的当日最佳 e1RM 表，并加入 hist_best_e1rm 列（全历史最大）。
    列：date, name_cn, day_best_e1rm, hist_best_e1rm
    """
    if df is None or df.empty:
        return pd.DataFrame(columns=["date","name_cn","day_best_e1rm","hist_best_e1rm"])

    # 当天取 top-1 e1RM（每个动作、每天）
    best = (
        df.dropna(subset=["e1rm"]).groupby(["date","name_cn"], as_index=False)["e1rm"].max()
    )
    best["date"] = best["date"].dt.date.astype(str)
    best = best.rename(columns={"e1rm":"day_best_e1rm"})

    # 全历史最佳 e1RM（每个动作）
    hist = (
        df.dropna(subset=["e1rm"]).groupby("name_cn", as_index=False)["e1rm"].max()
        .rename(columns={"e1rm":"hist_best_e1rm"})
    )

    out = best.merge(hist, on="name_cn", how="left")
    out["day_best_e1rm"] = pd.to_numeric(out["day_best_e1rm"], errors="coerce").round(2)
    out["hist_best_e1rm"] = pd.to_numeric(out["hist_best_e1rm"], errors="coerce").round(2)
    out = out.sort_values(["date","name_cn"]).reset_index(drop=True)
    return out

# ------------------------- 渲染图片 -------------------------

# ---- CJK Font helper (robust) ----
def _set_cjk_font():
    """Try to set a CJK-capable font by family or by file path (macOS/Linux)."""
    try:
        # 1) Try by family names first
        families = [
            "PingFang SC", "Hiragino Sans GB", "Heiti SC", "STHeiti",
            "SimHei", "Microsoft YaHei", "Noto Sans CJK SC", "Arial Unicode MS",
            "Songti SC",
        ]
        for fam in families:
            try:
                fp = fm.FontProperties(family=fam)
                path = fm.findfont(fp, fallback_to_default=False)
                if path and Path(path).exists():
                    plt.rcParams["font.family"] = fm.FontProperties(fname=path).get_name()
                    plt.rcParams["axes.unicode_minus"] = False
                    return
            except Exception:
                pass

        # 2) Try by known file paths (macOS common locations)
        candidates = [
            "/System/Library/Fonts/PingFang.ttc",
            "/System/Library/Fonts/PingFang SC.ttc",
            "/System/Library/Fonts/STHeiti Light.ttc",
            "/System/Library/Fonts/Hiragino Sans GB W3.ttc",
            "/Library/Fonts/NotoSansCJKsc-Regular.otf",
            "/Library/Fonts/Arial Unicode.ttf",
            "/Library/Fonts/SourceHanSansSC-Regular.otf",
        ]
        for p in candidates:
            try:
                if Path(p).exists():
                    fm.fontManager.addfont(p)
                    plt.rcParams["font.family"] = fm.FontProperties(fname=p).get_name()
                    plt.rcParams["axes.unicode_minus"] = False
                    return
            except Exception:
                pass
    except Exception:
        pass

def make_summary_table_image(day_name: str, muscles: list[str], entries: list[dict], out_path: Path, muscle_priorities: dict[str, int]):
    # Ensure Chinese-capable font
    _set_cjk_font()

    if not entries:
        fig = plt.figure(figsize=(9, 4.5))
        plt.text(0.5, 0.6, f"{day_name}", ha="center", va="center", fontsize=18)
        plt.text(0.5, 0.4, "休息日 / 无匹配动作", ha="center", va="center", fontsize=14)
        plt.axis("off")
        fig.tight_layout()
        fig.savefig(out_path, dpi=220, bbox_inches="tight")
        plt.close(fig)
        return

    # Group by bodypart
    groups = {}
    for e in entries:
        bp = e.get("bodypart") or "未标注部位"
        groups.setdefault(bp, []).append(e)

    # Order groups by priority (desc), then by name
    ordered_bodyparts = sorted(groups.keys(), key=lambda bp: (-muscle_priorities.get(bp, 0), bp))

    # Build table rows with group headers
    headers = ["动作", "部位", "器械", "上次最佳 e1RM 组", "历史最佳 e1RM 组"]
    table_rows = []
    header_row_idxs = []

    for bp in ordered_bodyparts:
        # Group header row
        header_row_idxs.append(len(table_rows))
        table_rows.append(["", bp, "", "", ""])  # show bodypart in the second column only

        # Sort items inside the group by equipment, then name
        items = sorted(groups[bp], key=lambda e: (
            EQUIP_ORDER.get(e.get("equipment", ""), 99),
            e.get("name_cn", "")
        ))
        for e in items:
            table_rows.append([
                e.get("name_cn", ""),
                "",  # bodypart left empty for item rows (header already shows it)
                e.get("equipment", ""),
                _format_cell(e.get("last_best")),
                _format_cell(e.get("all_time_best")),
            ])

    n = len(table_rows)
    fig_h = max(4.8, 0.60 * n + 2.8)  # a bit tighter per-row height since items are 1-line now
    fig_w = 14
    fig, ax = plt.subplots(figsize=(fig_w, fig_h))
    ax.axis("off")

    title = f"{day_name} | 部位: {', '.join(muscles) if muscles else '—'}"
    ax.set_title(title, fontsize=15, pad=14)

    col_widths = [0.32, 0.16, 0.12, 0.20, 0.20]
    the_table = ax.table(
        cellText=table_rows,
        colLabels=headers,
        loc="center",
        cellLoc="left",
        colWidths=col_widths,
    )

    the_table.auto_set_font_size(False)
    the_table.set_fontsize(10.5)
    the_table.scale(1.0, 1.10)

    # Style header row (table header)
    for (row, col), cell in the_table.get_celld().items():
        if row == 0:
            cell.set_text_props(weight="bold")
            cell.set_height(cell.get_height() * 1.15)

    # Style group header rows (note: row 0 is the table's column header, so group headers start at +1)
    for h in header_row_idxs:
        row_idx = h + 1  # offset by the header row
        for col in range(len(headers)):
            cell = the_table[row_idx, col]
            cell.set_facecolor("#f3f3f3")
            cell.set_text_props(weight="bold")
            cell.set_height(cell.get_height() * 1.25)
            # Put the bodypart text only in the second column; ensure first column empty
            if col == 0:
                the_table[row_idx, col].get_text().set_text("")

    fig.tight_layout()
    fig.savefig(out_path, dpi=220, bbox_inches="tight")
    plt.close(fig)

# ------------------------- 主流程 -------------------------

def render_before_training(yaml_path: Path, exercises_yml: Path, splits_yml: Path, outdir: Path, report_date: str | None):
    rep_date = (pd.to_datetime(report_date).date().isoformat() if report_date else date_cls.today().isoformat())
    day_dir = outdir / rep_date
    day_dir.mkdir(parents=True, exist_ok=True)

    items = load_yaml_list(yaml_path)
    alias_map = build_alias_map(exercises_yml)
    df_pre = build_precomputed_df(items, alias_map)

    outputs = []
    for i in range(7):
        day_name, muscles, ex_rows, muscle_priorities = build_today_exercises_from_splits(
            splits_yml, exercises_yml, report_date, day_index_override=i
        )
        best_entries = extract_best_sets_from_df(df_pre, ex_rows)
        safe_day = "".join(ch if (ch.isalnum() or ch in ('_','-')) else '_' for ch in str(day_name)).strip('_')
        out_path = day_dir / f"{i+1:02d}_{safe_day or f'Day{i+1}'}_summary.png"
        make_summary_table_image(day_name, muscles, best_entries, out_path, muscle_priorities)
        outputs.append(out_path)

    # —— 额外导出：每天×动作 的当日最佳 e1RM 表 ——
    daily_tbl = build_daily_exercise_e1rm_table_from_df(df_pre)
    return outputs, daily_tbl

def main(argv=None):
    p = argparse.ArgumentParser(description="开练前总览：今日部位 → 动作清单 → 上次/历史最佳 e1RM 组 → 表格图片")
    p.add_argument("--yaml", type=Path, default=Path("01_data/merged_logs.yaml"))
    p.add_argument("--yl-yaml", type=Path, default=Path("01_data/merged_YL_logs.yaml"))
    p.add_argument("--exercises", type=Path, default=Path("02_configs/exercises.yml"))
    p.add_argument("--splits", type=Path, default=Path("02_configs/splits.yml"))
    p.add_argument("--outdir", type=Path, default=Path("03_reports"))
    p.add_argument("--report-date", type=str, default=None, help="YYYY-MM-DD；为空则为今天")
    p.add_argument("--export-daily-e1rm-csv", type=Path, default=Path("01_data/daily_exercise_e1rm.csv"),
                   help="可选：把‘每天×动作’的当日最佳 e1RM 表导出为 CSV（默认写到 01_data/daily_exercise_e1rm.csv）")
    p.add_argument("--export-daily-e1rm-csv-yl", type=Path, default=Path("01_data/daily_exercise_e1rm_YL.csv"),
                   help="YL：把‘每天×动作’的当日最佳 e1RM 表导出为 CSV（默认 01_data/daily_exercise_e1rm_YL.csv）")
    args = p.parse_args(argv)

    # -------- GBM --------
    outdir_gbm = args.outdir / "GBM"
    outputs, daily_tbl = render_before_training(args.yaml, args.exercises, args.splits, outdir_gbm, args.report_date)
    print("[OK][GBM] 输出图片：")
    for pth in outputs:
        print(f" - {pth}")
    if args.export_daily_e1rm_csv:
        csv_path = args.export_daly_e1rm_csv if hasattr(args, "export_daly_e1rm_csv") else args.export_daily_e1rm_csv
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        daily_tbl.to_csv(csv_path, index=False)
        print(f"[OK][GBM] 日×动作 当日最佳 e1RM 表：{csv_path}（{len(daily_tbl)} 行）")

    # -------- YL --------
    if args.yl_yaml and args.yl_yaml.exists():
        outdir_yl = args.outdir / "YL"
        outputs_yl, daily_tbl_yl = render_before_training(args.yl_yaml, args.exercises, args.splits, outdir_yl, args.report_date)
        print("[OK][YL] 输出图片：")
        for pth in outputs_yl:
            print(f" - {pth}")
        if args.export_daily_e1rm_csv_yl:
            csv_path_yl = args.export_daily_e1rm_csv_yl
            csv_path_yl.parent.mkdir(parents=True, exist_ok=True)
            daily_tbl_yl.to_csv(csv_path_yl, index=False)
            print(f"[OK][YL] 日×动作 当日最佳 e1RM 表：{csv_path_yl}（{len(daily_tbl_yl)} 行）")
    else:
        print(f"[WARN][YL] 源不存在：{args.yl_yaml}")

if __name__ == "__main__":
    main()
