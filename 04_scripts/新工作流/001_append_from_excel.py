#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
001_append_from_excel.py

功能：
- 从 Excel（01_data/logs/logs.xlsx 与可选 01_data/logs/YL_logs.xlsx）读取训练记录；
- 将 **整个表** 转换为列表并 **覆盖写入** 对应 YAML（01_data/merged_logs.yaml 与 01_data/merged_YL_logs.yaml）；
- 统一日期/空白/数值格式；
- 为记录写入 `source` 字段（GBM 或 YL）。

示例：
python 001_append_from_excel.py   --yaml 01_data/merged_logs.yaml   --logs 01_data/logs/logs.xlsx   --yl-yaml 01_data/merged_YL_logs.yaml   --yl-logs 01_data/logs/YL_logs.xlsx
"""
from __future__ import annotations

import argparse
import re
from datetime import date as date_cls, datetime
from pathlib import Path

import pandas as pd
import yaml


# ------------------------- 基础工具 -------------------------

def _norm_space(s: str) -> str:
    """去除首尾空白，合并中间多空白，替换全角空格。"""
    if s is None:
        return ""
    s = str(s).replace("\u3000", " ").strip()
    s = re.sub(r"\s+", " ", s)
    return s


def _to_float_or_none(x):
    if pd.isna(x):
        return None
    try:
        v = float(x)
        if abs(v) < 1e-9:
            v = 0.0
        return v
    except Exception:
        return None


def _safe_date_to_str(x) -> str:
    """将多种日期类型统一为 YYYY-MM-DD 字符串。"""
    # Excel 日期序列号（1900系统）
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


def load_yaml_list(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or []
    if not isinstance(data, list):
        raise ValueError(f"YAML 内容不是列表: {path}")
    return data


def dump_yaml_list(path: Path, items: list[dict]):
    """以稳定键顺序写出 YAML（date, id, name, weight, rep, rir, rest, decision, 关键决策）。"""
    def order_item(d: dict) -> dict:
        keys = ["date", "id", "name", "weight", "rep", "rir", "rest", "decision", "关键决策"]
        out = {}
        for k in keys:
            if k in d and d[k] is not None:
                out[k] = d[k]
        for k, v in d.items():
            if k not in out and v is not None:
                out[k] = v
        return out

    def _to_builtin(obj):
        import numpy as np
        if isinstance(obj, (np.generic, pd.Timestamp, datetime)):
            if isinstance(obj, (pd.Timestamp, datetime)):
                return obj.date().isoformat()
            return obj.item()
        if isinstance(obj, dict):
            return {k: _to_builtin(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [_to_builtin(v) for v in obj]
        return obj

    normalized = []
    for it in items:
        tmp = dict(it)
        if "date" in tmp and tmp["date"] is not None:
            if isinstance(tmp["date"], (int, float)):
                try:
                    tmp["date"] = (datetime(1899, 12, 30) + pd.to_timedelta(tmp["date"], unit="D")).date().isoformat()
                except Exception:
                    tmp["date"] = str(tmp["date"])
            else:
                tmp["date"] = _safe_date_to_str(tmp["date"])
        normalized.append(tmp)

    normalized = [_to_builtin(x) for x in normalized]
    ordered = [order_item(x) for x in normalized]
    with path.open("w", encoding="utf-8") as f:
        yaml.safe_dump(ordered, f, allow_unicode=True, sort_keys=False)


def make_key(rec: dict) -> tuple:
    """用于判重的键： (date, id, name, weight, rep, rir, rest, decision)"""
    def nf(x):
        if x is None:
            return None
        try:
            return round(float(x), 3)
        except Exception:
            return None

    # 兼容历史：decision 可能存储在 "decision" 或 "关键决策"
    decision_val = rec.get("decision")
    if decision_val is None:
        decision_val = rec.get("关键决策")
    decision_val = _norm_space(decision_val) if isinstance(decision_val, str) else (str(decision_val).strip() if decision_val is not None else None)

    # id 统一成字符串；若 NaN/空则 None
    _id = rec.get("id")
    try:
        import math as _m
        if _id is None or (isinstance(_id, float) and _m.isnan(_id)):
            _id_norm = None
        else:
            _id_norm = str(int(float(_id))) if str(_id).strip() != "" else None
    except Exception:
        _id_norm = str(_id).strip() if _id is not None else None

    return (
        _safe_date_to_str(rec.get("date", "")),
        _id_norm,
        _norm_space(rec.get("name", "")),
        nf(rec.get("weight")),
        nf(rec.get("rep")),
        nf(rec.get("rir")),
        nf(rec.get("rest")),
        decision_val,
    )


# ------------------------- 转换逻辑（覆盖模式） -------------------------

def convert_all_from_excel(excel_path: Path, yaml_path: Path, source_label: str | None = None) -> int:
    """
    将 Excel 全表转换为 YAML（覆盖写入）。返回写入条数。
    - 不做增量去重；以 Excel 内容为准。
    """
    if not excel_path.exists():
        raise FileNotFoundError(f"Excel 不存在：{excel_path}")

    df = pd.read_excel(excel_path)

    # 列名映射
    col_map = {}
    for c in df.columns:
        lc = str(c).strip().lower()
        if lc in ("date", "日期"):
            col_map[c] = "date"
        elif lc in ("id", "编号", "记录id", "记录号"):
            col_map[c] = "id"
        elif lc in ("name", "动作", "项目", "exercise"):
            col_map[c] = "name"
        elif lc in ("weight", "重量", "kg"):
            col_map[c] = "weight"
        elif lc in ("rep", "reps", "次数"):
            col_map[c] = "rep"
        elif lc in ("rir", "rpe"):
            col_map[c] = "rir"
        elif lc in ("rest", "休息", "rest_min"):
            col_map[c] = "rest"
        elif lc in ("decision", "关键决策", "note", "notes", "备注"):
            col_map[c] = "decision"

    df = df.rename(columns=col_map)

    need_cols = ["date", "name"]
    for nc in need_cols:
        if nc not in df.columns:
            raise ValueError(f"Excel 缺少必要列：{nc}")

    records: list[dict] = []
    for _, row in df.iterrows():
        # 跳过完全空白行（date 和 name 都为空）
        if (pd.isna(row.get("date")) or str(row.get("date")).strip() == "") and (pd.isna(row.get("name")) or str(row.get("name")).strip() == ""):
            continue

        raw_id = row.get("id")
        if pd.isna(raw_id):
            rec_id = None
        else:
            try:
                rec_id = int(float(raw_id))
            except Exception:
                rec_id = str(raw_id).strip() or None

        raw_decision = row.get("decision")
        if isinstance(raw_decision, str):
            decision_val = raw_decision.strip()
        elif pd.isna(raw_decision):
            decision_val = None
        else:
            decision_val = str(raw_decision).strip()

        rec = {
            "date": _safe_date_to_str(row.get("date")),
            "id": rec_id,
            "name": _norm_space(row.get("name")),
            "weight": _to_float_or_none(row.get("weight")),
            "rep": _to_float_or_none(row.get("rep")),
            "rir": _to_float_or_none(row.get("rir")),
            "rest": _to_float_or_none(row.get("rest")),
            "decision": decision_val,
        }
        if source_label:
            rec["source"] = source_label

        records.append(rec)

    # 覆盖写出
    dump_yaml_list(yaml_path, records)
    return len(records)


def main(argv=None):
    p = argparse.ArgumentParser(description="从 Excel 追加到 YAML（GBM + YL），去重/规范化。")
    p.add_argument("--yaml", type=Path, default=Path("01_data/merged_logs.yaml"))
    p.add_argument("--logs", type=Path, default=Path("01_data/logs/logs.xlsx"))
    p.add_argument("--yl-logs", type=Path, default=Path("01_data/logs/YL_logs.xlsx"))
    p.add_argument("--yl-yaml", type=Path, default=Path("01_data/merged_YL_logs.yaml"))
    args = p.parse_args(argv)

    written_gbm = 0
    if args.logs and args.logs.exists():
        written_gbm = convert_all_from_excel(args.logs, args.yaml, source_label="GBM")
        print(f"[INFO] 覆盖写出（GBM）：{written_gbm} 条 → {args.yaml}")
    else:
        print(f"[WARN] 未找到 GBM Excel：{args.logs}")

    written_yl = 0
    try:
        if args.yl_logs and args.yl_logs.exists():
            written_yl = convert_all_from_excel(args.yl_logs, args.yl_yaml, source_label="YL")
            print(f"[INFO] 覆盖写出（YL）：{written_yl} 条 → {args.yl_yaml}")
        else:
            print(f"[WARN] 未找到 YL Excel：{args.yl_logs}")
    except Exception as e:
        print(f"[WARN] 读取/写入 YL 日志失败：{e}")

    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
