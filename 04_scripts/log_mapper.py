#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import streamlit as st
import yaml
import pandas as pd
from pathlib import Path
from collections import Counter

# ========== 配置 ==========
FILE_PATH = Path("01_data/merged_logs_unified.yaml")
OUT_DIR = Path("01_data")
OUT_DIR.mkdir(exist_ok=True)

# ========== 工具函数 ==========
def flatten_dict(d, parent_key="", sep="."):
    """递归展开嵌套结构"""
    items = []
    for k, v in (d or {}).items():
        new_key = f"{parent_key}{sep}{k}" if parent_key else k
        if isinstance(v, dict):
            items.extend(flatten_dict(v, new_key, sep=sep).items())
        else:
            items.append((new_key, v))
    return dict(items)

def flatten_list(records):
    """将每条记录展平"""
    return [flatten_dict(r) for r in records]

# ========== 主界面 ==========
st.set_page_config(page_title="YAML 结构可视化统一工具", layout="wide")
st.title("🏋️ YAML 文件结构可视化与统一")

# Step 1: 加载文件
if not FILE_PATH.exists():
    st.error(f"未找到文件：{FILE_PATH}")
    st.stop()

raw_data = yaml.safe_load(FILE_PATH.read_text(encoding="utf-8"))
if not isinstance(raw_data, list):
    st.error("YAML 顶层必须是列表！")
    st.stop()

# Step 2: 扁平化预览
flat_data = flatten_list(raw_data)
df = pd.DataFrame(flat_data)

st.success(f"✅ 已加载 {len(flat_data)} 条记录，共 {len(df.columns)} 个字段。")
st.dataframe(df.head(10))

# Step 3: 字段分析
st.subheader("📊 字段统计")
freq = Counter()
for row in flat_data:
    for k in row.keys():
        freq[k] += 1

freq_df = pd.DataFrame([
    {"字段": k, "出现次数": v, "覆盖率(%)": round(100 * v / len(flat_data), 1)}
    for k, v in sorted(freq.items())
])
st.dataframe(freq_df, use_container_width=True)

# Step 4: 字段选择
st.subheader("🧩 选择要保留的字段")
selected_fields = st.multiselect(
    "请选择要保留的字段",
    options=sorted(df.columns),
    default=sorted(df.columns),
)

# Step 5: 统一字段名（可选）
st.subheader("✏️ 可选字段重命名")
rename_map = {}
cols = st.columns(3)
for i, field in enumerate(selected_fields):
    with cols[i % 3]:
        new_name = st.text_input(f"{field} →", field, key=f"rename_{field}")
        rename_map[field] = new_name

# Step 6: 导出统一结构文件
if st.button("💾 生成统一文件", type="primary"):
    unified = []
    for rec in flat_data:
        new_rec = {}
        for k, v in rec.items():
            if k not in selected_fields:
                continue
            new_rec[rename_map.get(k, k)] = v
        unified.append(new_rec)

    FILE_PATH.write_text(
        yaml.safe_dump(unified, allow_unicode=True, sort_keys=False),
        encoding="utf-8"
    )
    st.success(f"✅ 已实时更新源文件：{FILE_PATH}")


    st.download_button("⬇️ 下载 CSV 文件", pd.DataFrame(unified).to_csv(index=False).encode("utf-8"),
                       file_name="merged_logs_unified.csv", mime="text/csv")


# ========== Step 7: 训练表现热力表 ==========
st.subheader("📈 训练表现热力表")
st.markdown("横坐标为日期，纵坐标为动作名称，单元格为 E1RM（按 weight × (1 + reps/30) 计算），颜色代表表现高低。")

# 加载动作映射
EXERCISE_MAP_PATH = Path("02_configs/exercises.yml")
exercise_map = {}
if EXERCISE_MAP_PATH.exists():
    exercise_map = yaml.safe_load(EXERCISE_MAP_PATH.read_text(encoding="utf-8")) or {}

name_col = "name" if "name" in df.columns else "exercise_name"

# 若读取结果是列表而非字典，则尝试将其转换为 {原名: 原名}
if isinstance(exercise_map, list):
    exercise_map = {x: x for x in exercise_map if isinstance(x, str)}
elif not isinstance(exercise_map, dict):
    exercise_map = {}

# 替换动作名称
if exercise_map:
    df[name_col] = df[name_col].map(exercise_map).fillna(df[name_col])

# 计算 E1RM
df["weight"] = pd.to_numeric(df.get("weight", df.get("weight_kg")), errors="coerce")
df["reps"] = pd.to_numeric(df.get("rep", df.get("reps")), errors="coerce")
df["rir"] = pd.to_numeric(df.get("rir"), errors="coerce").fillna(0)
df["e1rm"] = df["weight"] * (1 + (df["reps"] / 30.0))
if "rir" in df.columns:
    df["e1rm_adj"] = df["e1rm"] * (1 - df["rir"] * 0.03)

# 生成热力表
heat_value_col = "e1rm_adj" if "e1rm_adj" in df.columns else "e1rm"
if "date" in df.columns and name_col in df.columns:
    heat_df = df.pivot_table(index=name_col, columns="date", values=heat_value_col, aggfunc="max")
    # 颜色标记
    def color_scale_row(row):
        minv = row.min()
        maxv = row.max()
        styles = []
        for val in row:
            if pd.isna(val) or minv == maxv:
                styles.append("")
            else:
                norm = (val - minv) / (maxv - minv)
                hue = 0.02 + 0.65 * (1 - norm)
                styles.append(f"background-color: hsl({hue*360:.0f}, 70%, 60%)")
        return styles

    st.dataframe(
        heat_df.style.apply(color_scale_row, axis=1),
        use_container_width=True
    )
    st.caption("颜色从红（高）到蓝（低）表示相对 E1RM 水平。")
else:
    st.info("未检测到 `date` 和动作名称字段，无法生成热力表。")