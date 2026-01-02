#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
005_e1rm_export.py

用途：
  独立的“e1RM 计算与导出”脚本/模块。
  - 可独立运行：分别为 GBM / YL 两套独立管线（不做来源判断/合并），分别计算逐组 e1RM 与 (date, exercise) 聚合 e1RM，并导出 CSV。
  - 可被其他脚本 import 使用，复用统一的 e1RM 计算与聚合逻辑。

特性：
  - 严格依赖 02_configs/exercises.yml（不使用启发式）。
  - 负重量（助力）修正：W_eff = 体重 + 负值；体重可按 source 映射（如 GBM=72, YL=42），未知来源用默认体重。
  - 聚合策略可选：best（每日该动作 e1RM 最大值）或 mean（平均值）。
  - 输出：
      1) sets_e1rm.csv：逐组 e1RM（date/name/muscle/weight/rep/rir/e1rm/id/source）
      2) daily_exercise_e1rm.csv：按 (date, name, muscle) 聚合的 e1RM（best/mean）
      3) 若日志包含多个来源（如 GBM / YL），将分别为两套独立管线，在 <outdir>/<SOURCE>/<latest+1>/ 下各自导出一套同名文件（sets_e1rm.csv、daily_exercise_e1rm.csv），便于后续脚本按来源独立引用。

命令行示例：
  # 默认分别跑两套管线（不做来源判断/合并）：
  python 000_e1rm.py

  # 也可只跑其中一套：
  python 000_e1rm.py --yaml-gbm 01_data/merged_logs.yaml --yaml-yl ''
  python 000_e1rm.py --yaml-gbm '' --yaml-yl 01_data/merged_YL_logs.yaml

作为模块使用（在其他脚本里）：
  from 000_e1rm import export_e1rm
  # 分别为 GBM / YL 调用一次（不合并）：
  export_e1rm(
      yaml_path=None,
      exercises_path="02_configs/exercises.yml",
      outdir="03_reports/diagnosis/GBM",
      aggregate="best",
      default_weight=72.0,
      source_weights={"GBM":72.0, "YL":42.0},
      df_data=df_gbm_with_source,   # 已带 source="GBM"
      next_day_subdir=True,
      write_files=True,
      split_by_source=False,
  )
"""

from __future__ import annotations
import argparse
from dataclasses import dataclass
from pathlib import Path
from datetime import datetime, date as date_cls
from typing import Dict, List, Optional, Tuple
import re

import pandas as pd
import yaml

# -------------------- 通用工具 --------------------

def _norm_space(s: str) -> str:
    if s is None:
        return ""
    s = str(s).replace("\u3000", " ").strip()
    return re.sub(r"\s+", " ", s)


def _to_float(x):
    try:
        if x is None or (isinstance(x, str) and not x.strip()):
            return None
        return float(x)
    except Exception:
        return None


def _safe_date_to_str(x) -> str:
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

def _load_yaml_list(path: Path) -> list:
    if not path or not path.exists():
        return []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    if not isinstance(data, list):
        raise ValueError(f"YAML 内容不是列表: {path}")
    return data

def _df_from_yaml_with_source(path: Path, source_label: str) -> pd.DataFrame:
    rows = _load_yaml_list(path)
    df = pd.DataFrame(rows)
    # 确保必要列存在
    for c in ["date","name","weight","rep","rir","id","source"]:
        if c not in df.columns:
            df[c] = None
    # 标准化
    df["date"] = df["date"].map(_safe_date_to_str)
    df["name"] = df["name"].map(_norm_space)
    # 覆盖/填充来源
    df["source"] = source_label
    return df

# -------------------- 配置模型 --------------------

@dataclass
class ExMeta:
    name_cn: str
    muscle: str
    is_compound: bool
    is_free_weight: bool
    aliases: List[str]


def load_exercises_cfg(path: Path) -> Tuple[Dict[str, ExMeta], Dict[str, str]]:
    """返回 (meta_by_canonical, alias_map)。必须提供配置；否则报错。"""
    if not path or not path.exists():
        raise FileNotFoundError(f"未找到动作配置：{path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    meta: Dict[str, ExMeta] = {}
    alias: Dict[str, str] = {}
    for item in data:
        name = _norm_space(item.get("name_cn", ""))
        if not name:
            continue
        m = _norm_space(item.get("muscle", "未标注"))
        is_comp = bool(item.get("is_compound", False))
        is_free = bool(item.get("is_free_weight", False))
        als = [_norm_space(a) for a in (item.get("aliases_cn", []) or [])]
        meta[name] = ExMeta(name, m, is_comp, is_free, als)
        alias[name] = name
        for a in als:
            alias[a] = name
    return meta, alias


def canonicalize(name: str, alias: Dict[str, str]) -> str:
    n = _norm_space(name)
    if n in alias:
        return alias[n]
    n2 = n.replace(" ", "")
    for k, v in alias.items():
        if k.replace(" ", "") == n2:
            return v
    return n

# -------------------- e1RM 计算 --------------------

def parse_source_weights(s: Optional[str]) -> Dict[str, float]:
    """将 "GBM=72,YL=42" 解析为 {"GBM":72.0, "YL":42.0}。大小写不敏感。"""
    mapping: Dict[str, float] = {}
    if not s:
        return mapping
    for part in str(s).split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            k = _norm_space(k).upper()
            try:
                mapping[k] = float(v)
            except Exception:
                continue
    return mapping


def effective_weight(weight: Optional[float], source: Optional[str], default_weight: float, src_map: Dict[str, float]) -> Optional[float]:
    if weight is None:
        return None
    w = float(weight)
    if w >= 0:
        return w
    # 助力：负重量表示协助负载
    src = _norm_space(source or "").upper()
    body = src_map.get(src, default_weight)
    return body + w


def e1rm_epley(weight: Optional[float], reps: Optional[float], rir: Optional[float]) -> Optional[float]:
    if weight is None or reps is None:
        return None
    _rir = float(rir) if (rir is not None) else 0.0
    reps_eff = max(0.0, float(reps) + _rir)
    return float(weight) * (1.0 + reps_eff / 30.0)

# -------------------- 主计算流程（可复用） --------------------

def compute_sets_and_daily(
    yaml_path: Path | None,
    exercises_path: Path,
    aggregate: str = "best",
    default_weight: float = 72.0,
    source_weights: Optional[Dict[str, float]] = None,
    df_data: Optional[pd.DataFrame] = None,
) -> Tuple[pd.DataFrame, pd.DataFrame, str, str]:
    """读取日志 + 配置，输出 (df_sets, df_daily, latest_date, next_date)。

    df_sets：逐组 e1RM
    df_daily：按 (date, name, muscle) 聚合后的 e1RM（best/mean）
    latest_date：日志中最晚日期
    next_date：latest_date + 1 天（ISO 字符串）
    """
    source_weights = source_weights or {}

    # 读取数据：优先使用 df_data，其次从 yaml_path 读取
    if df_data is not None:
        df = df_data.copy()
    else:
        data = yaml.safe_load(Path(yaml_path).read_text(encoding="utf-8")) or []
        if not isinstance(data, list):
            raise ValueError("YAML 内容不是列表")
        df = pd.DataFrame(data)
        for c in ["date", "name", "weight", "rep", "rir", "id", "source"]:
            if c not in df.columns:
                df[c] = None
        df["date"] = df["date"].map(_safe_date_to_str)
        df["name"] = df["name"].map(_norm_space)

    latest_date = max(df["date"].dropna()) if not df.empty else datetime.today().date().isoformat()
    next_date = (pd.to_datetime(latest_date) + pd.Timedelta(days=1)).date().isoformat()

    # 配置
    meta_by_name, alias_map = load_exercises_cfg(Path(exercises_path))

    # 规范动作名 + 肌群映射
    df["name"] = df["name"].map(lambda x: canonicalize(x, alias_map))
    def _muscle_of(n: str) -> str:
        m = meta_by_name.get(n)
        return m.muscle if m is not None else "未标注"
    df["muscle"] = df["name"].map(_muscle_of)

    # 逐组 e1RM
    eff_w = [
        effective_weight(_to_float(w), s, default_weight, source_weights)
        for w, s in zip(df["weight"], df["source"])
    ]
    e1 = [e1rm_epley(w, _to_float(rp), _to_float(rr)) for w, rp, rr in zip(eff_w, df["rep"], df["rir"])]
    df_sets = df.copy()
    df_sets["weight_eff"] = eff_w
    df_sets["e1rm"] = e1

    # (date, exercise) 聚合，保留 source 以便后续分来源导出
    group_keys = ["date","name","muscle","source"]
    df_e = df_sets.dropna(subset=["e1rm"]).copy()
    if aggregate == "mean":
        df_daily = df_e.groupby(group_keys, as_index=False)["e1rm"].mean()
    else:
        df_daily = df_e.groupby(group_keys, as_index=False)["e1rm"].max()

    return df_sets, df_daily, latest_date, next_date


def export_e1rm(
    yaml_path: str | Path | None,
    exercises_path: str | Path,
    outdir: str | Path,
    aggregate: str = "best",
    default_weight: float = 72.0,
    source_weights: Optional[Dict[str, float]] = None,
    write_files: bool = True,
    df_data: Optional[pd.DataFrame] = None,
    split_by_source: bool = True,
) -> Tuple[pd.DataFrame, pd.DataFrame, str, str]:
    """高层接口：计算并（可选）写出 CSV。
    split_by_source: 是否按 source 再次拆分导出（默认 True）。在“单一来源管线”中应设为 False。

    返回：df_sets, df_daily, latest_date, next_date
    """
    df_sets, df_daily, latest_date, next_date = compute_sets_and_daily(
        yaml_path=Path(yaml_path) if yaml_path is not None else None,
        exercises_path=Path(exercises_path),
        aggregate=aggregate,
        default_weight=default_weight,
        source_weights=source_weights,
        df_data=df_data,
    )

    out_dir_final = Path(outdir)
    if write_files:
        out_dir_final.mkdir(parents=True, exist_ok=True)
        df_sets[
            ["date","name","muscle","weight","weight_eff","rep","rir","e1rm","id","source"]
        ].to_csv(out_dir_final / "sets_e1rm.csv", index=False, encoding="utf-8-sig")
        df_daily.to_csv(out_dir_final / "daily_exercise_e1rm.csv", index=False, encoding="utf-8-sig")

        if split_by_source:
            # 按来源分别导出一套文件，便于下游独立引用
            def _norm_src(x: str) -> str:
                return _norm_space(x).upper() if x is not None else "UNKNOWN"

            src_list = sorted({_norm_src(s) for s in df_sets["source"].tolist()})
            for src in src_list:
                subdir = Path(outdir) / src
                subdir.mkdir(parents=True, exist_ok=True)
                df_sets_src = df_sets[df_sets["source"].map(lambda x: _norm_src(x) == src)].copy()
                df_daily_src = df_daily[df_daily["source"].map(lambda x: _norm_src(x) == src)].copy()

                df_sets_src[
                    ["date","name","muscle","weight","weight_eff","rep","rir","e1rm","id","source"]
                ].to_csv(subdir / "sets_e1rm.csv", index=False, encoding="utf-8-sig")
                df_daily_src[
                    ["date","name","muscle","source","e1rm"]
                ].to_csv(subdir / "daily_exercise_e1rm.csv", index=False, encoding="utf-8-sig")

    return df_sets, df_daily, latest_date, next_date

# -------------------- CLI --------------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="e1RM 计算与导出（独立脚本/可复用模块）")
    ap.add_argument("--yaml", type=Path, default=Path("01_data/merged_logs.yaml"), help="训练日志 YAML（默认 01_data/merged_logs.yaml）")
    ap.add_argument("--yaml-gbm", type=Path, default=Path("01_data/merged_logs.yaml"), help="GBM 日志 YAML（默认 01_data/merged_logs.yaml）")
    ap.add_argument("--yaml-yl",  type=Path, default=Path("01_data/merged_YL_logs.yaml"), help="YL 日志 YAML（默认 01_data/merged_YL_logs.yaml）")
    ap.add_argument("--exercises", type=Path, default=Path("02_configs/exercises.yml"), help="动作配置 YAML，必须存在（默认 02_configs/exercises.yml）")
    ap.add_argument("--aggregate", choices=["best","mean"], default="best", help="(date,exercise) 聚合 e1RM 的方式（默认 best）")
    ap.add_argument("--profile-weight", type=float, default=72.0, help="默认体重 kg（当 source 无匹配时使用，默认 72.0）")
    ap.add_argument("--source-weights", type=str, default="GBM=72,YL=42", help="按来源映射体重，形如 'GBM=72,YL=42'；大小写不敏感（默认 'GBM=72,YL=42'）")
    ap.add_argument("--outdir", type=Path, default=Path("03_reports/diagnosis"), help="输出目录（默认 03_reports/diagnosis）")
    args = ap.parse_args(argv)

    src_map = parse_source_weights(args.source_weights)

    tasks = [
        ("GBM", args.yaml_gbm),
        ("YL",  args.yaml_yl),
    ]
    any_ran = False
    for label, ypath in tasks:
        if not ypath or str(ypath).strip() == "" or not Path(ypath).exists():
            print(f"[WARN] 跳过 {label}：未提供或文件不存在：{ypath}")
            continue
        df_src = _df_from_yaml_with_source(Path(ypath), label)
        try:
            df_sets, df_daily, latest_date, next_date = export_e1rm(
                yaml_path=None,
                exercises_path=args.exercises,
                outdir=args.outdir / label,   # 各自独立目录，如 03_reports/diagnosis/GBM
                aggregate=args.aggregate,
                default_weight=args["profile_weight"] if isinstance(args, dict) else args.profile_weight,
                source_weights=src_map,
                write_files=True,
                df_data=df_src,
                split_by_source=False,        # 单来源管线，不再二次分拆
            )
        except FileNotFoundError as e:
            print(f"[ERROR] {label}: {e}")
            continue

        print(f"[OK] [{label}] sets_e1rm.csv → {args.outdir / label / 'sets_e1rm.csv'}")
        print(f"[OK] [{label}] daily_exercise_e1rm.csv → {args.outdir / label / 'daily_exercise_e1rm.csv'}")
        any_ran = True

    if not any_ran:
        print("[ERROR] 未找到任何来源的 YAML，未生成输出。")
        return 2

    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
