# lib/output_format.py
import os
import pandas as pd
from datetime import datetime, timedelta

def make_dates(start_date_str: str, sessions_per_week: int, weeks: int):
    start = datetime.fromisoformat(start_date_str)
    dates = []
    for w in range(weeks):
        for d in range(sessions_per_week):
            dates.append(start + timedelta(days=w*7 + d*(7//sessions_per_week)))
    return dates[:weeks*sessions_per_week]

def write_plan_excel(df: pd.DataFrame, out_dir: str, start_date: str):
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"plan_{start_date}.xlsx")
    with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Plan")
    return out_path