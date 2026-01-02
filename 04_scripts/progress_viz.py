
import argparse
from pathlib import Path
import datetime as dt
from typing import Any, Dict, List, Optional, Tuple, DefaultDict
from collections import defaultdict, OrderedDict

import yaml
import matplotlib.pyplot as plt


def iso_week_start_date(week_str: str) -> dt.date:
    # e.g. "2025-W39" -> Monday of that ISO week
    year_str, w = week_str.split("-W")
    year = int(year_str)
    week = int(w)
    return dt.date.fromisocalendar(year, week, 1)


def load_report(path: Path) -> Dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def ensure_outdir(p: Path) -> None:
    p.mkdir(parents=True, exist_ok=True)


def plot_series(x, ys: Dict[str, List[Optional[float]]], title: str, xlabel: str, ylabel: str, outpath: Path):
    plt.figure()
    for label, y in ys.items():
        # Filter x/y to drop None so matplotlib doesn't break lines awkwardly
        x2 = []
        y2 = []
        for xi, yi in zip(x, y):
            if yi is not None:
                x2.append(xi)
                y2.append(yi)
        if len(x2) >= 1:
            plt.plot(x2, y2, marker="o", label=label)
    plt.title(title)
    plt.xlabel(xlabel)
    plt.ylabel(ylabel)
    if any(len(v) > 0 for v in ys.values()):
        plt.legend()
    plt.grid(True, linestyle="--", linewidth=0.5, alpha=0.5)
    plt.tight_layout()
    plt.savefig(outpath, dpi=150)
    plt.close()


def aggregate_weekly_movement_volume(report: Dict[str, Any]) -> Dict[str, float]:
    totals: DefaultDict[str, float] = defaultdict(float)
    for wk in report.get("weekly", []):
        for m in wk.get("movements", []):
            mv = str(m.get("movement") or "").strip()
            vol = m.get("week_volume")
            if mv and isinstance(vol, (int, float)):
                totals[mv] += float(vol)
    return dict(sorted(totals.items(), key=lambda kv: kv[1], reverse=True))


def build_week_axis(weekly: List[Dict[str, Any]]) -> List[dt.date]:
    return [iso_week_start_date(w["week"]) for w in weekly]


def plot_daily(report: Dict[str, Any], outdir: Path) -> List[Path]:
    outfiles: List[Path] = []
    daily = report.get("daily", [])
    if not daily:
        return outfiles
    dates = [dt.date.fromisoformat(d["date"]) for d in daily]
    vol = [float(d.get("volume_total") or 0.0) for d in daily]
    eff = [float(d.get("effective_sets_total") or 0.0) for d in daily]
    dens = [d.get("density") if isinstance(d.get("density"), (int,float)) else None for d in daily]

    # Daily volume
    p = outdir / "daily_volume.png"
    plot_series(dates, {"Volume (kg*reps)": vol}, "Daily Volume", "Date", "kg*reps", p)
    outfiles.append(p)

    # Daily effective sets
    p = outdir / "daily_effective_sets.png"
    plot_series(dates, {"Effective Sets (RIR≤3)": eff}, "Daily Effective Sets", "Date", "sets", p)
    outfiles.append(p)

    # Daily density
    p = outdir / "daily_density.png"
    plot_series(dates, {"Density": dens}, "Daily Density", "Date", "kg*reps per rest-minute", p)
    outfiles.append(p)
    return outfiles


def plot_weekly_totals(report: Dict[str, Any], outdir: Path) -> List[Path]:
    outfiles: List[Path] = []
    weekly = report.get("weekly", [])
    if not weekly:
        return outfiles
    weeks = build_week_axis(weekly)
    vol = [float(w.get("volume_total") or 0.0) for w in weekly]
    eff = [float(w.get("effective_sets_total") or 0.0) for w in weekly]
    dens = [w.get("density") if isinstance(w.get("density"), (int,float)) else None for w in weekly]

    p = outdir / "weekly_volume.png"
    plot_series(weeks, {"Volume (kg*reps)": vol}, "Weekly Volume", "Week (Mon)", "kg*reps", p)
    outfiles.append(p)

    p = outdir / "weekly_effective_sets.png"
    plot_series(weeks, {"Effective Sets (RIR≤3)": eff}, "Weekly Effective Sets", "Week (Mon)", "sets", p)
    outfiles.append(p)

    p = outdir / "weekly_density.png"
    plot_series(weeks, {"Density": dens}, "Weekly Density", "Week (Mon)", "kg*reps per rest-minute", p)
    outfiles.append(p)
    return outfiles


def collect_weekly_by_movement(report: Dict[str, Any], metric_key: str) -> Tuple[List[dt.date], Dict[str, List[Optional[float]]]]:
    weekly = report.get("weekly", [])
    weeks = build_week_axis(weekly)
    # Index weeks for quick lookup
    week_idx = {weekly[i]["week"]: i for i in range(len(weekly))}

    # collect all movements
    movements = set()
    for wk in weekly:
        for m in wk.get("movements", []):
            mv = str(m.get("movement") or "").strip()
            if mv:
                movements.add(mv)

    series: Dict[str, List[Optional[float]]] = {mv: [None]*len(weeks) for mv in movements}
    for i, wk in enumerate(weekly):
        for m in wk.get("movements", []):
            mv = str(m.get("movement") or "").strip()
            if not mv:
                continue
            val = m.get(metric_key)
            if isinstance(val, (int, float)):
                series[mv][i] = float(val)
            else:
                series[mv][i] = None
    return weeks, series


def plot_topN_movements(report: Dict[str, Any], outdir: Path, topn: int = 8) -> List[Path]:
    outfiles: List[Path] = []
    totals = aggregate_weekly_movement_volume(report)
    if not totals:
        return outfiles
    top = list(totals.keys())[:topn]

    weeks, e1rm_series = collect_weekly_by_movement(report, "best_e1rm")
    _, bw_series = collect_weekly_by_movement(report, "best_bw_index")

    # Filter series to top list and also only keep if any non-None
    def filter_nonempty(series: Dict[str, List[Optional[float]]], keys: List[str]) -> Dict[str, List[Optional[float]]]:
        out = {}
        for k in keys:
            y = series.get(k)
            if y and any(v is not None for v in y):
                out[k] = y
        return out

    e1rm_top = filter_nonempty(e1rm_series, top)
    bw_top = filter_nonempty(bw_series, top)

    if e1rm_top:
        p = outdir / "weekly_best_e1rm_topN.png"
        plot_series(weeks, e1rm_top, "Weekly Best e1RM (Top Movements by Volume)", "Week (Mon)", "e1RM (kg)", p)
        outfiles.append(p)
    if bw_top:
        p = outdir / "weekly_best_bw_index_topN.png"
        plot_series(weeks, bw_top, "Weekly Best Bodyweight Index (Top Movements by Volume)", "Week (Mon)", "BW Index", p)
        outfiles.append(p)

    # Also plot week_volume per top movement
    weeks2, vol_series = collect_weekly_by_movement(report, "week_volume")
    vol_top = filter_nonempty(vol_series, top)
    if vol_top:
        p = outdir / "weekly_volume_topN_by_movement.png"
        plot_series(weeks2, vol_top, "Weekly Volume by Movement (Top N)", "Week (Mon)", "kg*reps", p)
        outfiles.append(p)

    return outfiles


def main():
    ap = argparse.ArgumentParser(description="Visualize training progress from progress_report.yaml")
    ap.add_argument("--report", default="01_data/progress_report.yaml", help="Path to progress_report.yaml")
    ap.add_argument("--outdir", default="progress_viz", help="Directory to save PNG charts")
    ap.add_argument("--topn", type=int, default=8, help="Top-N movements by total volume to plot")
    args = ap.parse_args()

    report_path = Path(args.report)
    outdir = Path(args.outdir)
    ensure_outdir(outdir)

    print(f"Using report file: {report_path.resolve()}")
    report = load_report(report_path)

    created: List[Path] = []
    created += plot_daily(report, outdir)
    created += plot_weekly_totals(report, outdir)
    created += plot_topN_movements(report, outdir, topn=args.topn)

    print("[OK] Charts saved under:", outdir)
    for p in created:
        print(" -", p.name)


if __name__ == "__main__":
    main()
