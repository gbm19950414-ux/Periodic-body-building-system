#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Usage
-----
直接执行：
    python scripts/002_yaml_to_performance.py

功能：
    遍历固定目录 ./01_data/logs 下的所有 YAML 训练记录，
    对每个文件计算各动作的最大预估 1RM (e1RM)，并生成对应 CSV。

输入要求：
    - 每个 YAML 顶层必须是字典，至少包含：
        date: 'YYYY-MM-DD'
        training:  # 列表，每组包含
          - name
            rep
            actual_rir
            actual_weight_kg  (或 actual_weight_actual_kg)
    - 文件存放在 ./01_data/logs

处理流程：
    1. 逐文件读取 YAML。
    2. 计算每条训练记录的 e1RM：
         e1RM = actual_weight_kg / (1.0278 - 0.0278 * (rep + actual_rir))
    3. 按动作名称取当日最大 e1RM。
    4. 生成二维表：
         第1行: date,<日期>
         其余行: 动作名称,<最大 e1RM>

输出：
    - CSV 文件保存在 ./05_output/_performance
    - 文件名格式：performance_<date>.csv
    - 两列(A/B)，无表头

示例：
    ./01_data/logs/2025-09-16.yaml
        ↓
    ./05_output/_performance/performance_2025-09-16.csv
"""

import argparse
import os
import yaml
import pandas as pd
import numpy as np
import json

# 固定输出目录（相对当前工作目录）
FIXED_OUTPUT_DIR = os.path.abspath("./05_output/_performance")

def _to_float(x):
    try:
        return float(x)
    except Exception:
        return np.nan

def _get_weight(row):
    """优先取 actual_weight_kg；若不存在，兼容 actual_weight_actual_kg。"""
    if "actual_weight_kg" in row and row["actual_weight_kg"] is not None:
        return row["actual_weight_kg"]
    return row.get("actual_weight_actual_kg", None)

def compute_e1rm(row):
    w = _to_float(_get_weight(row))
    reps = _to_float(row.get("rep"))
    rir = _to_float(row.get("actual_rir"))
    if np.isnan(w) or np.isnan(reps) or np.isnan(rir):
        return np.nan
    denom = 1.0278 - 0.0278 * (reps + rir)
    if denom <= 0:
        return np.nan
    return w / denom

def yaml_to_performance_table(input_yaml: str):
    """将 YAML 转换为二维 DataFrame（首行放日期，随后为 name/e1RM）。"""
    with open(input_yaml, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}

    date_str = str(data.get("date", "")).strip()
    items = data.get("training", []) or []

    # 空训练数据：仍输出只有日期的一行
    if not items:
        out = pd.DataFrame([{"A": "date", "B": date_str}])
        return out, date_str

    df = pd.DataFrame(items)

    # 基础字段检查（尽量容错）
    needed_any_weight = ("actual_weight_kg" in df.columns) or ("actual_weight_actual_kg" in df.columns)
    if "name" not in df.columns or "rep" not in df.columns or "actual_rir" not in df.columns or not needed_any_weight:
        missing = []
        if "name" not in df.columns: missing.append("name")
        if "rep" not in df.columns: missing.append("rep")
        if "actual_rir" not in df.columns: missing.append("actual_rir")
        if not needed_any_weight: missing.append("actual_weight_kg(或 actual_weight_actual_kg)")
        raise ValueError(f"YAML 'training' 缺少必要字段: {', '.join(missing)}")

    # 计算 e1RM
    df["e1rm"] = df.apply(compute_e1rm, axis=1)

    # 按动作取最大 e1RM
    gb = (df.dropna(subset=["name"])
            .groupby("name", as_index=False)["e1rm"]
            .max())

    # 生成输出表
    out = pd.DataFrame({"A": gb["name"], "B": gb["e1rm"]})
    out = pd.concat([pd.DataFrame([{"A": "date", "B": date_str}]), out], ignore_index=True)
    return out, date_str

def main():
    """
    无需任何命令行参数：
    直接执行 python yaml_to_performance.py
    即可批量处理 01_data/logs 下所有 .yaml 文件。
    """
    # 固定输入输出路径
    folder = os.path.abspath("./01_data/logs")
    if not os.path.isdir(folder):
        raise SystemExit(f"文件夹不存在：{folder}")

    os.makedirs(FIXED_OUTPUT_DIR, exist_ok=True)

    record_file = os.path.join(FIXED_OUTPUT_DIR, "processed.json")
    if os.path.exists(record_file):
        with open(record_file, "r", encoding="utf-8") as f:
            processed = json.load(f)
    else:
        processed = {}

    # 遍历文件夹内所有 .yaml 文件
    for fname in sorted(os.listdir(folder)):
        if fname.lower().endswith(".yaml"):
            path = os.path.join(folder, fname)
            mtime = os.path.getmtime(path)
            if fname in processed and processed[fname] >= mtime:
                continue  # Skip unchanged file
            try:
                perf_df, date_str = yaml_to_performance_table(path)

                # 输出文件名（优先使用 YAML 内的 date）
                base = f"performance_{date_str}" if date_str else f"performance_{os.path.splitext(fname)[0]}"
                csv_path = os.path.join(FIXED_OUTPUT_DIR, base + ".csv")

                # 写 CSV（无表头）
                perf_df.to_csv(csv_path, index=False, header=False)
                print(f"[OK] {fname} -> {csv_path}")
                processed[fname] = mtime
            except Exception as e:
                print(f"[ERROR] {fname}: {e}")
    with open(record_file, "w", encoding="utf-8") as f:
        json.dump(processed, f)
if __name__ == "__main__":
    main()