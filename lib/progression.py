# lib/progression.py
def scheme_for(ex_row, default_cfg):
    if ex_row["type"] == "isolation":
        return default_cfg["isolation"]
    # 根据难度简单分流
    return default_cfg["compound_heavy"] if ex_row["difficulty"] >= 3 else default_cfg["compound_moderate"]

def rir_target(week_idx: int, rir_min: int, rir_max: int) -> int:
    # 简单线性波动：如 1~3 在周间交替
    span = rir_max - rir_min
    return rir_min + (week_idx % (span+1))