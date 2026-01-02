
from __future__ import annotations

import argparse
import datetime as dt
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml  # requires PyYAML


# -----------------------------
# Data structures
# -----------------------------

@dataclass
class SetLog:
    date: dt.date
    name: str
    weight: Optional[float]  # kg; may be None or 1 for BW placeholders
    reps: Optional[float]
    rir: Optional[float]
    rest: Optional[float]  # minutes (can be None)
    raw: Dict[str, Any]


def parse_date(s: str) -> dt.date:
    return dt.date.fromisoformat(s.strip())


def to_float(x: Any) -> Optional[float]:
    if x is None or x == "":
        return None
    try:
        return float(x)
    except Exception:
        return None


def load_logs(path: Path) -> List[SetLog]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    logs: List[SetLog] = []
    for row in data:
        if not isinstance(row, dict):
            continue
        try:
            d = parse_date(str(row.get("date")).strip())
        except Exception:
            continue
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        w = to_float(row.get("weight"))
        r = to_float(row.get("rep"))
        rir = to_float(row.get("rir"))
        rest = to_float(row.get("rest"))
        logs.append(SetLog(date=d, name=name, weight=w, reps=r, rir=rir, rest=rest, raw=row))
    logs.sort(key=lambda x: (x.date, x.name))
    return logs


# -----------------------------
# Metrics
# -----------------------------

BW_KEYWORDS = ("引体向上", "臂屈伸", "俯卧撑", "徒手", "卷腹", "罗马椅")


def is_bodyweight_like(name: str, weight: Optional[float]) -> bool:
    if weight is None:
        return True
    if weight <= 1.0:
        return True
    for kw in BW_KEYWORDS:
        if kw in name:
            return True
    return False


def effective_reps(reps: Optional[float], rir: Optional[float]) -> Optional[float]:
    """Approximate 'zero-RIR equivalent reps' for one set."""
    if reps is None:
        return None
    rir = 0.0 if rir is None else float(rir)
    return float(reps) + max(0.0, rir)


def e1rm(weight: Optional[float], reps: Optional[float], rir: Optional[float]) -> Optional[float]:
    """Epley-like 1RM estimate with RIR adjustment: e1RM = w * (1 + (reps + RIR)/30)."""
    if weight is None or weight <= 0 or reps is None:
        return None
    eff = effective_reps(reps, rir)
    if eff is None:
        return None
    return float(weight) * (1.0 + eff / 30.0)


def volume_load(weight: Optional[float], reps: Optional[float]) -> Optional[float]:
    if weight is None or reps is None:
        return None
    return float(weight) * float(reps)


def bw_index(reps: Optional[float], rir: Optional[float]) -> Optional[float]:
    """Dimensionless index for BW sets when weight is unknown/placeholder."""
    if reps is None:
        return None
    rir = 0.0 if rir is None else float(rir)
    # emphasize sets closer to failure a bit more
    return float(reps) + 0.5 * max(0.0, rir)


# -----------------------------
# Aggregation helpers
# -----------------------------

def group_by_date(logs: List[SetLog]) -> Dict[dt.date, List[SetLog]]:
    by: Dict[dt.date, List[SetLog]] = {}
    for s in logs:
        by.setdefault(s.date, []).append(s)
    return by


def iso_week_str(d: dt.date) -> str:
    iso = d.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def group_by_iso_week(logs: List[SetLog]) -> Dict[str, List[SetLog]]:
    by: Dict[str, List[SetLog]] = {}
    for s in logs:
        key = iso_week_str(s.date)
        by.setdefault(key, []).append(s)
    return by


def prior_occurrences(logs: List[SetLog], upto_date: dt.date, name: str) -> List[SetLog]:
    return [s for s in logs if s.name == name and s.date < upto_date]


def choose_day_goals(sets: List[SetLog], top_k: int = 3) -> List[str]:
    """Pick daily 'goal' movements by highest volume (kg*rep). BW-only movements fall back to count*eff reps index."""
    vol: Dict[str, float] = {}
    alt: Dict[str, float] = {}
    for s in sets:
        v = volume_load(s.weight, s.reps)
        if v is not None and not is_bodyweight_like(s.name, s.weight):
            vol[s.name] = vol.get(s.name, 0.0) + v
        else:
            # BW or missing weight -> use bw_index
            idx = bw_index(s.reps, s.rir) or 0.0
            alt[s.name] = alt.get(s.name, 0.0) + idx
    # rank by volume first, then alt index
    ranked = sorted(vol.items(), key=lambda kv: kv[1], reverse=True)
    names = [n for n, _ in ranked]
    # fill with alt-only names not already included
    for n, _ in sorted(alt.items(), key=lambda kv: kv[1], reverse=True):
        if n not in names:
            names.append(n)
    return names[:top_k]


def best_of_day_for_move(sets: List[SetLog], move: str) -> Dict[str, Optional[float]]:
    best_e1rm = None
    best_bw_idx = None
    total_vol = 0.0
    eff_sets = 0  # RIR<=3 considered effective
    rests = 0.0
    for s in sets:
        if s.name != move:
            continue
        if is_bodyweight_like(s.name, s.weight):
            idx = bw_index(s.reps, s.rir)
            if idx is not None:
                best_bw_idx = max(best_bw_idx, idx) if best_bw_idx is not None else idx
        else:
            e = e1rm(s.weight, s.reps, s.rir)
            if e is not None:
                best_e1rm = max(best_e1rm, e) if best_e1rm is not None else e
        v = volume_load(s.weight, s.reps)
        if v is not None:
            total_vol += v
        if s.rir is not None and s.rir <= 3 and s.reps is not None and s.reps > 0:
            eff_sets += 1
        if s.rest is not None:
            rests += s.rest
    density = (total_vol / rests) if rests > 0 else None
    return {"best_e1rm": best_e1rm, "best_bw_idx": best_bw_idx, "volume": total_vol, "effective_sets": eff_sets, "density": density}


def delta_pct(new: Optional[float], old: Optional[float]) -> Optional[float]:
    if new is None or old is None or old == 0:
        return None
    return 100.0 * (new - old) / old


# -----------------------------
# Reporting
# -----------------------------

def build_daily_progress(logs: List[SetLog]) -> List[Dict[str, Any]]:
    by_day = group_by_date(logs)
    all_results: List[Dict[str, Any]] = []
    for d, sets in sorted(by_day.items()):
        goals = choose_day_goals(sets, top_k=3)
        # aggregate day-level totals
        day_total_vol = 0.0
        day_eff_sets = 0
        day_rests = 0.0
        for s in sets:
            v = volume_load(s.weight, s.reps)
            if v is not None:
                day_total_vol += v
            if s.rir is not None and s.rir <= 3 and s.reps is not None and s.reps > 0:
                day_eff_sets += 1
            if s.rest is not None:
                day_rests += s.rest
        day_density = (day_total_vol / day_rests) if day_rests > 0 else None

        goals_detail = []
        for mv in goals:
            # best today's
            today_stats = best_of_day_for_move(sets, mv)
            # compare vs previous session's best for same movement
            prev_sets = prior_occurrences(logs, d, mv)
            prev_by_day = group_by_date(prev_sets)
            prev_best_e1rm = None
            prev_best_bw = None
            if prev_by_day:
                # compare to most recent day for that movement
                last_day = max(prev_by_day.keys())
                prev_stats = best_of_day_for_move(prev_by_day[last_day], mv)
                prev_best_e1rm = prev_stats["best_e1rm"]
                prev_best_bw = prev_stats["best_bw_idx"]
            goals_detail.append({
                "movement": mv,
                "today_best_e1rm": round(today_stats["best_e1rm"], 2) if today_stats["best_e1rm"] is not None else None,
                "prev_best_e1rm": round(prev_best_e1rm, 2) if prev_best_e1rm is not None else None,
                "e1rm_delta_pct": round(delta_pct(today_stats["best_e1rm"], prev_best_e1rm), 1) if delta_pct(today_stats["best_e1rm"], prev_best_e1rm) is not None else None,
                "today_best_bw_index": round(today_stats["best_bw_idx"], 2) if today_stats["best_bw_idx"] is not None else None,
                "prev_best_bw_index": round(prev_best_bw, 2) if prev_best_bw is not None else None,
                "bw_index_delta_pct": round(delta_pct(today_stats["best_bw_idx"], prev_best_bw), 1) if delta_pct(today_stats["best_bw_idx"], prev_best_bw) is not None else None,
                "today_volume": round(today_stats["volume"], 1),
                "effective_sets": today_stats["effective_sets"],
                "density": round(today_stats["density"], 2) if today_stats["density"] is not None else None,
            })

        all_results.append({
            "date": d.isoformat(),
            "sets_total": len(sets),
            "effective_sets_total": day_eff_sets,
            "volume_total": round(day_total_vol, 1),
            "density": round(day_density, 2) if day_density is not None else None,
            "goals": goals_detail
        })
    return all_results


def build_weekly_progress(logs: List[SetLog]) -> List[Dict[str, Any]]:
    by_week = group_by_iso_week(logs)
    # precompute best e1rm/bw per move per week
    week_move_best: Dict[str, Dict[str, Dict[str, Optional[float]]]] = {}
    week_totals: Dict[str, Dict[str, float]] = {}
    for wk, sets in by_week.items():
        per_move: Dict[str, Dict[str, Optional[float]]] = {}
        vol_total = 0.0
        eff_total = 0
        rests = 0.0
        # best across the week
        moves = set(s.name for s in sets)
        for mv in moves:
            stats = best_of_day_for_move(sets, mv)
            per_move[mv] = {"best_e1rm": stats["best_e1rm"], "best_bw_idx": stats["best_bw_idx"], "volume": stats["volume"], "effective_sets": stats["effective_sets"], "density": stats["density"]}
        for s in sets:
            v = volume_load(s.weight, s.reps)
            if v is not None:
                vol_total += v
            if s.rir is not None and s.rir <= 3 and s.reps is not None and s.reps > 0:
                eff_total += 1
            if s.rest is not None:
                rests += s.rest
        week_move_best[wk] = per_move
        week_totals[wk] = {"volume_total": vol_total, "effective_sets_total": eff_total, "density": (vol_total / rests) if rests > 0 else None, "days_trained": len(set(s.date for s in sets))}

    # build week-over-week deltas
    weeks_sorted = sorted(by_week.keys())
    results: List[Dict[str, Any]] = []
    for i, wk in enumerate(weeks_sorted):
        totals = week_totals[wk]
        # movement deltas vs prev week if exists
        move_details = []
        prev_wk = weeks_sorted[i-1] if i > 0 else None
        for mv, cur in week_move_best[wk].items():
            if prev_wk and mv in week_move_best.get(prev_wk, {}):
                prev = week_move_best[prev_wk][mv]
                d_e1 = delta_pct(cur["best_e1rm"], prev.get("best_e1rm"))
                d_bw = delta_pct(cur["best_bw_idx"], prev.get("best_bw_idx"))
            else:
                d_e1 = None
                d_bw = None
            move_details.append({
                "movement": mv,
                "best_e1rm": round(cur["best_e1rm"], 2) if cur["best_e1rm"] is not None else None,
                "delta_e1rm_vs_prev_week_pct": round(d_e1, 1) if d_e1 is not None else None,
                "best_bw_index": round(cur["best_bw_idx"], 2) if cur["best_bw_idx"] is not None else None,
                "delta_bw_index_vs_prev_week_pct": round(d_bw, 1) if d_bw is not None else None,
                "week_volume": round(cur.get("volume") or 0.0, 1),
                "effective_sets": cur.get("effective_sets") or 0,
                "density": round(cur.get("density") or 0.0, 2) if cur.get("density") is not None else None,
            })
        # sort by week_volume (if available)
        move_details = sorted(move_details, key=lambda x: x.get("week_volume", 0.0), reverse=True)
        results.append({
            "week": wk,
            "days_trained": int(totals["days_trained"]),
            "effective_sets_total": int(totals["effective_sets_total"]),
            "volume_total": round(totals["volume_total"], 1),
            "density": round(totals["density"], 2) if totals["density"] is not None else None,
            "movements": move_details
        })
    return results


def write_yaml(data: Dict[str, Any], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)


def build_report(logs_path: Path, out: Optional[Path] = None) -> Path:
    logs = load_logs(logs_path)
    daily = build_daily_progress(logs)
    weekly = build_weekly_progress(logs)
    report = {"source": str(logs_path), "generated_at": dt.datetime.now().isoformat(timespec="seconds"), "daily": daily, "weekly": weekly}
    if out is None:
        out = logs_path.with_name("progress_report.yaml")
    write_yaml(report, out)
    return out


# -----------------------------
# CLI
# -----------------------------

def main():
    p = argparse.ArgumentParser(description="Evaluate daily and weekly training progress from merged_logs.yaml")
    p.add_argument("--logs", default="01_data/merged_logs.yaml", help="Path to logs YAML (list of sets)")
    p.add_argument("--out", default=None, help="Output YAML path (default: <logs_dir>/progress_report.yaml)")
    args = p.parse_args()

    out_path = build_report(Path(args.logs), Path(args.out) if args.out else None)
    print(f"[OK] Progress report written: {out_path}")


if __name__ == "__main__":
    main()
