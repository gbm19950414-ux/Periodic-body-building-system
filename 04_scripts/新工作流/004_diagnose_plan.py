#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
004_diagnose_plan.py

基于 e1RM 的训练诊断与计划建议（支持次日 / 本周 / 下周）。

输入：
  - --yaml  : 训练日志 YAML（例如 01_data/merged_logs.yaml）
  - --exercises : (默认) 02_configs/exercises.yml（含别名/肌群/是否复合/是否自由重量）
  - --splits    : (默认) 02_configs/splits.yml（6 天 ABC×2 等），用于推断“次日训练部位”
  - --profile-weight : (可选) 体重（kg），用于处理负重量（助力）动作。若日志带有 source=YL/GBM，可另行扩展。
  - --outdir : 输出目录（默认 03_reports/diagnosis）
  - --aggregate : (可选) 按日-动作的 e1RM 聚合策略（best/mean，默认 best），将传递给 000_e1rm.py

输出：
  - <outdir>/<latest_date+1>/diagnosis.md ：次日方案（按肌群）+ 本周/下周建议
  - <outdir>/<latest_date+1>/diagnosis_summary.csv ：关键指标汇总

e1RM 计算：委托给 000_e1rm.py（Epley，含负重量=助力自重修正），本脚本不再自行计算。
  - 聚合策略通过 --aggregate 传入（best/mean），用于 (date, exercise) 的代表性 e1RM。

判读规则（可通过参数微调）：
  - 相对基线（近 28 天 / 全历史峰值）
    * 绿（Green）：e1RM ≥ 0.985 * baseline  (跌幅 < 1.5% 视为稳定)
    * 黄（Yellow）：0.95 * baseline ≤ e1RM < 0.985 * baseline  (轻度下降)
    * 红（Red）：e1RM < 0.95 * baseline (明显下降)
  - “两绿进位”按同一肌群最近两次曝光判定（窗口 size=2，可改 3 取 2）。
  - “一黄保守”“一红枢纽”按最近一次曝光判定。
  - 当日（系统性）总闸：若 ≥ key_lifts 中有 ≥2 肌群当日为红，或 red_days_in_week ≥ 2，可触发周级 Pivot 建议。

分化与输出：
  - 若提供 --splits，则根据“最新日期 + 1 天”的 day_idx 查询出次日肌群清单，仅对这些肌群给具体组数建议；
  - 未提供 --splits，则对最近 3 天的肌群进行启发式推断，或输出“泛化建议”。

依赖：pandas, pyyaml

示例：
python 003_diagnose_plan.py \
  --yaml 01_data/merged_logs.yaml \
  --profile-weight 72 \
  --outdir 03_reports/diagnosis

"""
from __future__ import annotations
from e1rm_export import export_e1rm
import argparse
from dataclasses import dataclass
from datetime import date as date_cls, datetime, timedelta
from pathlib import Path
import re
from typing import Dict, List, Optional, Tuple

import pandas as pd
import yaml

# -------------------- 工具 --------------------

def _norm_space(s: str) -> str:
    if s is None:
        return ""
    s = str(s).replace("\u3000", " ").strip()
    return re.sub(r"\s+", " ", s)


def _to_float(x):
    try:
        if x is None:
            return None
        v = float(x)
        return v
    except Exception:
        return None


def _safe_date_to_str(x) -> str:
    if isinstance(x, (int, float)) and 20000 < x < 60000:
        # Excel serial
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


# -------------------- 配置模型 --------------------

@dataclass
class ExMeta:
    name_cn: str
    muscle: str
    is_compound: bool
    is_free_weight: bool
    aliases: List[str]


def load_exercises_cfg(path: Optional[Path]) -> Tuple[Dict[str, ExMeta], Dict[str, str]]:
    """最小加载：仅用于别名与肌群查看（可选）。核心 e1RM 计算与肌群映射由 000_e1rm.py 完成。"""
    meta: Dict[str, ExMeta] = {}
    alias: Dict[str, str] = {}
    if path and path.exists():
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or []
        for item in data:
            name = _norm_space(item.get("name_cn", ""))
            if not name:
                continue
            m = _norm_space(item.get("muscle", "未知"))
            is_comp = bool(item.get("is_compound", False))
            is_free = bool(item.get("is_free_weight", False))
            als = [ _norm_space(a) for a in (item.get("aliases_cn", []) or []) ]
            meta[name] = ExMeta(name, m, is_comp, is_free, als)
            alias[name] = name
            for a in als:
                alias[a] = name
    return meta, alias


def canonicalize(name: str, alias: Dict[str, str]) -> str:
    n = _norm_space(name)
    if n in alias:
        return alias[n]
    # 宽松匹配（去空格对比）
    n2 = n.replace(" ", "")
    for k, v in alias.items():
        if k.replace(" ", "") == n2:
            return v
    return n




def load_logs_yaml(path: Path) -> pd.DataFrame:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    if not isinstance(data, list):
        raise ValueError("YAML 内容不是列表")
    df = pd.DataFrame(data)
    # 标准列
    for c in ["date", "name", "weight", "rep", "rir", "id", "source"]:
        if c not in df.columns:
            df[c] = None
    df["date"] = df["date"].map(_safe_date_to_str)
    df["name"] = df["name"].map(_norm_space)
    return df


# -------------------- 判读逻辑 --------------------

@dataclass
class Exposure:
    date: str
    muscle: str
    exercise: str
    e1rm: float
    status: str  # G/Y/R
    baseline: float
    change_pct: float


def decide_status(e: float, baseline: float, green_floor: float, yellow_floor: float) -> str:
    if baseline <= 0:
        return "G"
    ratio = e / baseline
    if ratio >= green_floor:
        return "G"
    if ratio >= yellow_floor:
        return "Y"
    return "R"



# -------------------- 使用 df_daily 构建曝光与判定 --------------------

def build_exposures_from_daily(df_daily: pd.DataFrame, green_floor: float, yellow_floor: float) -> Tuple[List[Exposure], Dict[str, List[Exposure]]]:
    exposures: List[Exposure] = []
    by_muscle: Dict[str, List[Exposure]] = {}

    # 期望列：date, name, muscle, e1rm （df_daily 来自 000_e1rm）
    if not {"date","name","muscle","e1rm"}.issubset(df_daily.columns):
        raise ValueError("df_daily 缺少必要列：date/name/muscle/e1rm")

    daily_sorted = df_daily.sort_values("date")
    for (muscle, name), sub in daily_sorted.groupby(["muscle","name"]):
        sub = sub.sort_values("date").reset_index(drop=True)
        sub["date_dt"] = pd.to_datetime(sub["date"])
        for i, row in sub.iterrows():
            d = row["date"]
            e = float(row["e1rm"])
            cutoff = pd.to_datetime(d) - pd.Timedelta(days=28)
            prev = sub[(sub["date_dt"] < pd.to_datetime(d)) & (sub["date_dt"] >= cutoff)]
            if prev.empty:
                baseline = sub.loc[:i, "e1rm"].max() if i > 0 else e
            else:
                baseline = float(prev["e1rm"].max())
            status = decide_status(e, baseline, green_floor, yellow_floor)
            exp = Exposure(str(d), str(muscle), str(name), e, status, float(baseline), (e/baseline - 1.0) if baseline else 0.0)
            exposures.append(exp)
            by_muscle.setdefault(str(muscle), []).append(exp)

    exposures.sort(key=lambda x: (x.date, x.muscle, x.exercise))
    for k in by_muscle:
        by_muscle[k].sort(key=lambda x: x.date)
    return exposures, by_muscle


# -------------------- 分化与建议 --------------------

def load_splits(path: Optional[Path]) -> Dict[int, List[str]]:
    """返回 {day_idx: [肌群, ...]}，day_idx 从 0..6（周一=0）。若无配置返回空。"""
    if path and path.exists():
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        # 兼容两种写法：按星期 or 按 1..6 天序
        mapping: Dict[int, List[str]] = {}
        if isinstance(data, dict):
            for k, v in data.items():
                try:
                    idx = int(k)
                except Exception:
                    # 可能是 Mon/Tue 中文等
                    wk = _norm_space(str(k))
                    name2idx = {
                        "mon":0, "monday":0, "周一":0, "星期一":0,
                        "tue":1, "tuesday":1, "周二":1,
                        "wed":2, "周三":2,
                        "thu":3, "周四":3,
                        "fri":4, "周五":4,
                        "sat":5, "周六":5,
                        "sun":6, "周日":6, "星期天":6, "星期日":6,
                    }
                    idx = name2idx.get(wk.lower(), None)
                    if idx is None:
                        continue
                if isinstance(v, list):
                    mapping[idx] = [ _norm_space(x) for x in v ]
        return mapping
    return {}


@dataclass
class PlanUnit:
    muscle: str
    last_statuses: List[str]   # 最近两次判定（G/Y/R）
    decision: str              # next: PROGRESS / HOLD / PIVOT
    rationale: str
    set_adjust: str            # "+1 set to priority" / "-25% sets" / "-50% sets" / "keep"
    rir_target: str            # "RIR 1–2" / "RIR 2–3"


def decide_plan_for_muscle(exps: List[Exposure]) -> PlanUnit:
    muscle = exps[-1].muscle
    last_two = [e.status for e in exps[-2:]] if len(exps) >= 2 else [exps[-1].status]
    # 决策
    if last_two.count("G") == len(last_two) and len(last_two) >= 2:
        decision = "PROGRESS"
        set_adjust = "+1 set to 1–2 priority lifts (cap +10–15%/wk)"
        rir_target = "RIR 1–2"
        rationale = "two recent GREEN exposures"
    elif exps[-1].status == "R":
        decision = "PIVOT"
        set_adjust = "-50% sets; swap to lower-CNS variants if needed"
        rir_target = "RIR 2–3"
        rationale = "last exposure RED vs baseline"
    elif exps[-1].status == "Y":
        decision = "HOLD"
        set_adjust = "-25% sets this session OR keep volume but ease tempo"
        rir_target = "RIR 1–2"
        rationale = "last exposure YELLOW vs baseline"
    else:
        decision = "KEEP"
        set_adjust = "keep sets; small 2.5–5% load micro-adjusts"
        rir_target = "RIR 1–2"
        rationale = "last exposure GREEN but not two-in-a-row"

    return PlanUnit(muscle, last_two, decision, rationale, set_adjust, rir_target)


# -------------------- 主流程 --------------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="基于 e1RM 的训练诊断与计划建议")
    ap.add_argument("--yaml", type=Path, required=True)
    ap.add_argument("--exercises", type=Path, default=Path("02_configs/exercises.yml"))
    ap.add_argument("--splits", type=Path, default=Path("02_configs/splits.yml"))
    ap.add_argument("--profile-weight", type=float, default=72.0)
    ap.add_argument("--outdir", type=Path, default=Path("03_reports/diagnosis"))
    ap.add_argument("--green-floor", type=float, default=0.985, help="e1RM/基线 ≥ 此阈值判为绿")
    ap.add_argument("--yellow-floor", type=float, default=0.95, help="e1RM/基线 ≥ 此阈值判为黄；否则红")
    ap.add_argument("--window", type=int, default=2, help="进位窗口，最近 N 次均为绿才进位")
    ap.add_argument("--aggregate", choices=["best","mean"], default="best", help="(date,exercise) e1RM 聚合策略，传入 000_e1rm")
    args = ap.parse_args(argv)

    # 动作配置（别名可选）
    meta_by_name, alias_map = load_exercises_cfg(args.exercises)

    # 由 000_e1rm 计算 e1RM 与按日-动作聚合
    df_sets, df_daily, latest_date, next_date = export_e1rm(
        yaml_path=args.yaml,
        exercises_path=args.exercises,
        outdir=args.outdir,          # 仅用于相对路径；此处不写文件
        aggregate=args.aggregate,
        default_weight=args.profile_weight,
        source_weights=None,
        next_day_subdir=False,
        write_files=False,
        split_by_source=False,
    )

    # 基于 df_daily（date,name,muscle,e1rm）构建曝光与判定
    exposures, by_muscle = build_exposures_from_daily(df_daily, args.green_floor, args.yellow_floor)

    # 计划建议（按肌群）
    plan_by_muscle: Dict[str, PlanUnit] = {}
    for mus, exps in by_muscle.items():
        if len(exps) == 0:
            continue
        plan_by_muscle[mus] = decide_plan_for_muscle(exps)

    # 当周/下周级别（系统性）
    week_start = (pd.to_datetime(latest_date) - pd.to_timedelta(pd.to_datetime(latest_date).weekday(), unit="D")).date()
    week_end   = week_start + timedelta(days=6)
    # Removed stale reference to df here

    # 选取“关键肌群”用于总闸（腿/胸/背/肩，忽略手臂/核心）
    key_groups = {"腿", "胸", "背", "肩"}
    key_latest = [plan_by_muscle[m] for m in plan_by_muscle if m in key_groups]
    red_key = sum(1 for p in key_latest if p.decision == "PIVOT")

    # 系统性周建议
    week_mode = "NORMAL"
    next_week_mode = "NORMAL"
    week_reason = ""
    if red_key >= 2:
        week_mode = "PIVOT"
        week_reason = "≥2 key muscle groups flagged RED"
        next_week_mode = "BASE"  # 枢纽后回到 Base

    # 分化计算：次日需要的肌群
    splits = load_splits(args.splits)
    target_muscles: List[str] = []
    if splits:
        dow = (pd.to_datetime(next_date).weekday())  # 0=Mon
        target_muscles = splits.get(dow, [])
    else:
        # 启发式：统计最近 3 天在 df_daily 中出现的肌群，避免当天重复，尝试覆盖未训练肌群
        if not df_daily.empty:
            recent_days = sorted(df_daily["date"].unique())[-3:]
            recent_mus = set(df_daily[df_daily["date"].isin(recent_days)]["muscle"].unique().tolist())
        else:
            recent_mus = set()
        # 推荐优先顺序
        all_mus = ["胸", "背", "腿", "肩", "手臂", "核心"]
        target_muscles = [m for m in all_mus if m not in recent_mus] or all_mus[:3]

    # 输出
    out_day = args.outdir / next_date
    out_day.mkdir(parents=True, exist_ok=True)

    # Markdown
    lines: List[str] = []
    lines.append(f"# 诊断与计划 | Next: {next_date}")
    lines.append("")
    lines.append(f"最新日期：{latest_date}；周范围：{week_start} — {week_end}（周一起算）")
    lines.append("")
    if week_mode == "PIVOT":
        lines.append(f"**[周级总闸] 本周建议：PIVOT（减量周）。理由：{week_reason}**")
        lines.append("")

    lines.append("## 次日目标肌群（依据 splits：默认 02_configs/splits.yml；缺失则启发式）")
    lines.append("- " + ", ".join(target_muscles) if target_muscles else "- 未能判定，输出泛化建议")
    lines.append("")

    lines.append("## 肌群级建议（最近两次判定→方案）")
    for mus in target_muscles:
        p = plan_by_muscle.get(mus)
        if not p:
            lines.append(f"### {mus}\n- 近期记录不足，建议：KEEP；RIR 1–2；2.5–5% 微调负重。\n")
            continue
        last_two = "/".join(p.last_statuses)
        lines.append(f"### {mus}")
        lines.append(f"- 最近两次：{last_two}")
        lines.append(f"- 决策：{p.decision}")
        lines.append(f"- 组数建议：{p.set_adjust}")
        lines.append(f"- 强度建议：{p.rir_target}；reps 区间内自由浮动，优先技术质量")
        lines.append("")

    lines.append("## 本周建议（系统性）")
    lines.append(f"- 本周模式：{week_mode}")
    if week_reason:
        lines.append(f"- 理由：{week_reason}")
    lines.append("- 执行：\n  - PIVOT：各肌群有效组数 -50%，RIR 2–3，主复合 1–2 组 + 低中枢配套；\n  - NORMAL：按肌群级决策执行（PROGRESS/HOLD/KEEP/PIVOT）。")
    lines.append("")

    lines.append("## 下周建议")
    lines.append(f"- 下周模式：{next_week_mode}")
    lines.append("- 规则：\n  - 若本周 PIVOT → 下周 BASE（周总组数 80–90%，RIR 3–4，技术巩固）；\n  - 若本周 NORMAL → 继续按“两绿进位”逐肌群加 1 组（每周每动作上限 +1 组；肌群周总 +10–15% 封顶）。")

    md_path = out_day / "diagnosis.md"
    md_path.write_text("\n".join(lines), encoding="utf-8")

    # CSV 摘要
    rows = []
    for mus, p in plan_by_muscle.items():
        rows.append({
            "muscle": mus,
            "last_two": "/".join(p.last_statuses),
            "decision": p.decision,
            "set_adjust": p.set_adjust,
            "rir_target": p.rir_target,
        })
    pd.DataFrame(rows).to_csv(out_day / "diagnosis_summary.csv", index=False, encoding="utf-8-sig")

    print(f"[OK] 诊断已生成 → {md_path}")
    print(f"[OK] 摘要 CSV → {out_day / 'diagnosis_summary.csv'}")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
