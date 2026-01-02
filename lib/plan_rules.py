# lib/plan_rules.py
import math
from typing import List, Dict

def split_to_patterns(split: str, config: dict, sessions_per_week: int) -> List[List[str]]:
    table = config["patterns_for_split"]
    if split not in table:
        # 回退 FULL
        return table["FULL"] * sessions_per_week
    sequence = table[split]
    # 如果模板数量少于每周次数，就循环
    out = []
    i = 0
    while len(out) < sessions_per_week:
        out.append(sequence[i % len(sequence)])
        i += 1
    return out

def allocate_sets(total_sets: int, chosen: list, emphasis: Dict[str,float], muscle_of: Dict[str, str]) -> Dict[str,int]:
    """
    按肌群强调系数分配总组数到每个动作，简化版：
    - 先按动作对应的主肌群权重分配
    - 至少每个动作给2组
    """
    base = {ex: 2 for ex in chosen}
    remaining = total_sets - 2*len(chosen)
    remaining = max(0, remaining)
    # 汇总动作权重
    weights = []
    for ex in chosen:
        m = muscle_of.get(ex, "other")
        w = emphasis.get(m, 1.0)
        weights.append(max(0.1, w))
    s = sum(weights) if weights else 1.0
    alloc = base.copy()
    for ex, w in zip(chosen, weights):
        add = int(math.floor(remaining * (w/s)))
        alloc[ex] += add
    # 若有未分配完，逐一补齐
    given = sum(alloc.values())
    while given < total_sets:
        for ex in chosen:
            alloc[ex] += 1
            given += 1
            if given >= total_sets:
                break
    return alloc