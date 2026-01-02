#!/usr/bin/env python3
import os, sys, yaml
import pandas as pd
from datetime import datetime
from lib.exercise_filter import load_library, filter_by_equipment, avoid_constraints, pick_exercises
from lib.plan_rules import split_to_patterns, allocate_sets
from lib.progression import scheme_for, rir_target
from lib.output_format import make_dates, write_plan_excel

ROOT = os.path.dirname(os.path.dirname(__file__))

def load_yaml(path):
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)

def main():
    params_path = os.path.join(ROOT, "01_data/raw/plan_parameters.yaml")
    lib_path    = os.path.join(ROOT, "01_data/raw/exercise_library.csv")
    user_path   = os.path.join(ROOT, "01_data/raw/user_profile.yaml")
    cfg_path    = os.path.join(ROOT, "config.yaml")

    params = load_yaml(params_path)
    config = load_yaml(cfg_path)
    user   = load_yaml(user_path) if os.path.exists(user_path) else {}

    df = load_library(lib_path)
    df = filter_by_equipment(df, params["equipment_allowed"])
    df = avoid_constraints(df, {k: v for k,v in (params.get("constraints") or {}).items()})

    sessions_per_week = params["sessions_per_week"]
    weeks = params["weeks"]
    split = params["split"]
    patterns_weeks = split_to_patterns(split, config, sessions_per_week)

    # 建立name->primary_muscle映射
    muscle_of = dict(zip(df["name"], df["primary_muscle"]))
    # 计划日期
    dates = make_dates(params["start_date"], sessions_per_week, weeks)

    rows = []
    used_global = set()
    rir_lo, rir_hi = params["intensity_rir_range"]
    base_sets = params["base_sets_per_session"]

    # 构建每节课（按周循环）
    for w in range(weeks):
        for s in range(sessions_per_week):
            session_idx = w*sessions_per_week + s
            day_patterns = patterns_weeks[s]  # 模板按周复用
            chosen = pick_exercises(df, day_patterns, per_pattern=2, used_names=used_global)
            # 分配组数
            sets_map = allocate_sets(base_sets, chosen, params["emphasis"], muscle_of)
            # 填入执行方案
            for ex in chosen:
                ex_row = df[df["name"] == ex].iloc[0]
                scheme = scheme_for(ex_row, config["default_sets_scheme"])
                sets = sets_map[ex]
                rir = rir_target(w, rir_lo, rir_hi)
                rows.append({
                    "date": dates[session_idx].date().isoformat(),
                    "week": w+1,
                    "session": s+1,
                    "exercise": ex,
                    "primary": muscle_of.get(ex,""),
                    "pattern": ex_row["pattern"],
                    "sets": sets,
                    "reps": scheme["reps"],
                    "RIR": rir,
                    "notes": ""
                })

    plan_df = pd.DataFrame(rows, columns=["date","week","session","exercise","primary","pattern","sets","reps","RIR","notes"])
    out_path = write_plan_excel(plan_df, config["output_dir"], params["start_date"])
    print(f"✅ 训练计划已生成：{out_path}")

if __name__ == "__main__":
    main()