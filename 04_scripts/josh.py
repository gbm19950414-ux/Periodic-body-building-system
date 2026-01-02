#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import yaml
import pandas as pd
import sys
from pathlib import Path

# 安全格式化数字
def fmt(x, digits=1):
    """安全格式化数字：NaN → '-'，整数化或保留小数"""
    import pandas as pd
    if pd.isna(x):
        return "-"
    try:
        if float(x).is_integer():
            return str(int(x))
        return f"{x:.{digits}f}"
    except Exception:
        return str(x)

LOG_PATH = Path("01_data/merged_logs_unified.yaml")
EXERCISES_PATH = Path("02_configs/exercises.yml")

def load_exercise_aliases():
    if not EXERCISES_PATH.exists():
        print("⚠️ 未找到配置文件 02_configs/exercises.yml，动作别名映射将被忽略。")
        return {}
    data = yaml.safe_load(EXERCISES_PATH.read_text(encoding="utf-8"))
    alias_map = {}

    if isinstance(data, dict):
        # 格式：{别名: 标准名}
        alias_map = {alias.lower(): std_name for alias, std_name in data.items()}

    elif isinstance(data, list):
        # 格式：[{name_cn: xxx, aliases_cn: [a,b,...]}, ...]
        for item in data:
            if not isinstance(item, dict):
                continue
            std_name = item.get("name_cn")
            aliases = item.get("aliases_cn", [])
            if isinstance(std_name, str):
                alias_map[std_name.lower()] = std_name
                if isinstance(aliases, list):
                    for alias in aliases:
                        if isinstance(alias, str):
                            alias_map[alias.lower()] = std_name

    else:
        print("⚠️ 配置文件格式异常，动作别名映射将被忽略。")

    return alias_map

def unify_exercise_name(name, alias_map):
    if not isinstance(name, str):
        return name
    name_lower = name.lower()
    if name_lower in alias_map:
        return alias_map[name_lower]
    # If not found, return original name
    return name

def load_data():
    alias_map = load_exercise_aliases()
    df = pd.DataFrame(yaml.safe_load(LOG_PATH.read_text(encoding="utf-8")))
    for col in ["weight", "weight_kg", "reps", "rir"]:
        if col not in df.columns:
            df[col] = None
    df["weight"] = pd.to_numeric(df.get("weight", df.get("weight_kg")), errors="coerce")
    df["reps"] = pd.to_numeric(df["reps"], errors="coerce")
    df["rir"] = pd.to_numeric(df["rir"], errors="coerce").fillna(0)
    df["e1rm"] = df["weight"] * (1 + (df["reps"] / 30.0))
    df["e1rm_adj"] = df["e1rm"] * (1 - df["rir"] * 0.03)
    # 统一动作名
    # 找出动作列名称
    name_col_candidates = [c for c in df.columns if c.lower() in ["exercise_name", "name", "动作", "exercise", "ex_name"]]
    if name_col_candidates:
        name_col = name_col_candidates[0]
    else:
        print("⚠️ 未检测到动作名称字段，请检查 YAML 文件中对应列。")
        df["exercise_name"] = None
        name_col = "exercise_name"

    # 将所有动作名称统一为 exercise_name 列
    df["exercise_name"] = df[name_col].apply(lambda x: unify_exercise_name(x, alias_map))
    return df

def get_exercise_stats(ex_name: str = None):
    df = load_data()
    if ex_name:
        ex_name_unified = unify_exercise_name(ex_name, load_exercise_aliases())
        df_ex = df[df["exercise_name"].str.contains(ex_name_unified, case=False, na=False)]
        if df_ex.empty:
            return f"❌ 未找到与「{ex_name}」匹配的动作记录。"
        df_ex = df_ex.sort_values("date")
        last = df_ex.iloc[-1]
        # 忽略 e1rm_adj 为空的记录
        df_valid = df_ex.dropna(subset=["e1rm_adj"])
        if df_valid.empty:
            best = None
        else:
            best = df_valid.loc[df_valid["e1rm_adj"].idxmax()]

        text = (
            f"🏋️ 动作：{last['exercise_name']}\n\n"
            f"📅 上次（{last['date']}）\n"
            f"- 重量：{last['weight']}kg\n"
            f"- 次数：{last['reps']}\n"
            f"- RIR：{last['rir']}\n"
            f"- E1RM：{last['e1rm_adj']:.1f}kg\n\n"
            f"🏆 历史最佳（{best['date']}）\n"
            f"- 重量：{best['weight']}kg × {best['reps']}次，RIR={best['rir']}\n"
            f"- E1RM：{best['e1rm_adj']:.1f}kg"
        )
        return text
    else:
        # 无参数，输出所有动作汇总
        output_lines = []
        for ex_name in sorted(df["exercise_name"].dropna().unique()):
            df_ex = df[df["exercise_name"] == ex_name].sort_values("date")
            if df_ex.empty:
                continue
            last = df_ex.iloc[-1]
            # 忽略 e1rm_adj 为空的记录
            df_valid = df_ex.dropna(subset=["e1rm_adj"])
            best = df_valid.loc[df_valid["e1rm_adj"].idxmax()] if not df_valid.empty else None
            if best is None:
                section = (
                    f"🏋️ {ex_name}\n"
                    f"📅 上次 {last['date']}: {fmt(last['weight'])}kg × {fmt(last['reps'])}次, "
                    f"RIR={fmt(last['rir'])}, E1RM={fmt(last['e1rm_adj'])}kg\n"
                    f"⚠️ 无有效历史最佳记录（E1RM 均为空）"
                )
            else:
                section = (
                    f"🏋️ {ex_name}\n"
                    f"📅 上次 {last['date']}: {fmt(last['weight'])}kg × {fmt(last['reps'])}次, "
                    f"RIR={fmt(last['rir'])}, E1RM={fmt(last['e1rm_adj'])}kg\n"
                    f"🏆 最佳 {best['date']}: {fmt(best['weight'])}kg × {fmt(best['reps'])}次, "
                    f"RIR={fmt(best['rir'])}, E1RM={fmt(best['e1rm_adj'])}kg"
                )
            output_lines.append(section)
        return "\n---\n".join(output_lines)
if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(get_exercise_stats())
        sys.exit(0)
    ex_name = sys.argv[1]
    print(get_exercise_stats(ex_name))