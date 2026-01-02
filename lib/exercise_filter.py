# lib/exercise_filter.py
import pandas as pd

def load_library(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    # 预处理
    for col in ["primary_muscle","secondary_muscle"]:
        if col in df.columns:
            df[col] = df[col].fillna("").astype(str)
    return df

def filter_by_equipment(df: pd.DataFrame, allowed: list) -> pd.DataFrame:
    return df[df["equipment"].isin(allowed)].copy()

def avoid_constraints(df: pd.DataFrame, constraints: dict) -> pd.DataFrame:
    # 示例：约束键到pattern或name的简单映射（你可扩展）
    if constraints.get("no_overhead_press_if_shoulder_pain"):
        df = df[~df["name"].str.contains("Overhead Press", case=False, na=False)]
    if constraints.get("no_deep_knee_flexion"):
        df = df[~df["pattern"].isin(["squat","lunge"])]
    return df

def pick_exercises(df: pd.DataFrame, patterns: list, per_pattern: int = 2, used_names=None) -> list:
    """
    每个pattern挑选若干动作；尽量不重复。
    简单策略：按难度降序，未使用优先。
    """
    used_names = used_names or set()
    chosen = []
    for p in patterns:
        cand = df[df["pattern"].str.contains(p) if p not in ["balanced","upper_balanced"] else True]
        # 如果是“主题pattern”，用更窄的过滤
        if p == "balanced":
            cand = df[df["type"].isin(["compound","isolation"])]
        if p == "upper_balanced":
            cand = df[df["pattern"].isin(["horizontal_push","vertical_push","horizontal_pull","vertical_pull","accessory_push","accessory_pull","core"])]
        # 去除已使用
        cand = cand[~cand["name"].isin(used_names)]
        cand = cand.sort_values("difficulty", ascending=False)
        picks = cand.head(per_pattern)["name"].tolist()
        chosen.extend(picks)
        used_names.update(picks)
    return chosen