#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
002.1_exercise_history.py

功能：
- 生成“动作历史报告”（不区分某一天）：
  * 对每个动作（标准化名称，基于 exercises.yml 的 name_cn / aliases_cn）：
      - 在全历史（按源过滤）中，按“天”取该动作的最佳 e1RM（Epley：w*(1+(reps+RIR)/30)；缺 RIR 视为 0）
      - 绘制折线图（按天最佳 e1RM）
      - 导出 CSV（date, best_e1rm）
      - 生成每个动作的 report.md（可选 report.pdf）
      - 生成每个动作的 `<slug>_e1rm.png`（位图，Markdown 预览），以及 `<slug>_e1rm.svg` / `<slug>_e1rm.pdf`（矢量，PDF 嵌入/打印）
  * 同时生成一个总览 index.md（列出所有动作与最近一次最佳 e1RM）

- 同时支持 GBM 与 YL 两个数据源：
  * 读 01_data/merged_logs.yaml（GBM）与 01_data/merged_YL_logs.yaml（YL）
  * 输出分别写入 03_reports/GBM/history/ 与 03_reports/YL/history/

示例：
python 002.1_exercise_history.py \
  --yaml 01_data/merged_logs.yaml \
  --yl-yaml 01_data/merged_YL_logs.yaml \
  --exercises 02_configs/exercises.yml \
  --outdir 03_reports \
  --make-pdf

说明：
- 这个脚本“保留 002_daily_report.py 不动”，只做全历史动作维度的长期追踪输出。
- 输出目录会按“标准化动作名”建子目录；文件名会做安全化处理（不影响标题显示）。
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import date as date_cls, datetime
from pathlib import Path
import re

import matplotlib.pyplot as plt
from matplotlib import font_manager as fm
import pandas as pd
import yaml


# ---- CJK Font helper (robust) ----
def _set_cjk_font():
    """Try to set a CJK-capable font by family or by file path (macOS/Linux)."""
    try:
        families = [
            "PingFang SC", "Hiragino Sans GB", "Heiti SC", "STHeiti",
            "SimHei", "Microsoft YaHei", "Noto Sans CJK SC", "Arial Unicode MS",
            "Songti SC",
        ]
        for fam in families:
            try:
                fp = fm.FontProperties(family=fam)
                path = fm.findfont(fp, fallback_to_default=False)
                if path and Path(path).exists():
                    plt.rcParams["font.family"] = fm.FontProperties(fname=path).get_name()
                    plt.rcParams["axes.unicode_minus"] = False
                    return
            except Exception:
                pass
        candidates = [
            "/System/Library/Fonts/PingFang.ttc",
            "/System/Library/Fonts/PingFang SC.ttc",
            "/System/Library/Fonts/STHeiti Light.ttc",
            "/System/Library/Fonts/Hiragino Sans GB W3.ttc",
            "/Library/Fonts/NotoSansCJKsc-Regular.otf",
            "/Library/Fonts/Arial Unicode.ttf",
            "/Library/Fonts/SourceHanSansSC-Regular.otf",
        ]
        for p in candidates:
            try:
                if Path(p).exists():
                    fm.fontManager.addfont(p)
                    plt.rcParams["font.family"] = fm.FontProperties(fname=p).get_name()
                    plt.rcParams["axes.unicode_minus"] = False
                    return
            except Exception:
                pass
    except Exception:
        pass


def _norm_space(s: str) -> str:
    if s is None:
        return ""
    s = str(s).replace("\u3000", " ").strip()
    s = re.sub(r"\s+", " ", s)
    return s


def _to_float_or_none(x):
    if pd.isna(x):
        return None
    try:
        v = float(x)
        if abs(v) < 1e-9:
            v = 0.0
        return v
    except Exception:
        return None


def _safe_date_to_str(x) -> str:
    # Excel serial date
    if isinstance(x, (int, float)) and 20000 < x < 60000:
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


def e1rm_epley(weight: float, reps: float, rir: float | None, source_label: str | None = None) -> float | None:
    """Epley公式计算e1RM，若weight为负值则表示助力动作，自动加上体重（YL=42, GBM=72）。"""
    if weight is None or reps is None:
        return None
    # 处理助力动作：负重量表示协助负载
    if weight < 0:
        if source_label and str(source_label).upper() == "YL":
            weight = 42 + weight
        elif source_label and str(source_label).upper() == "GBM":
            weight = 72 + weight
    reps_eff = float(reps) + (float(rir) if rir is not None else 0.0)
    if reps_eff < 0:
        reps_eff = 0.0
    return float(weight) * (1.0 + reps_eff / 30.0)


def load_yaml_list(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or []
    if not isinstance(data, list):
        raise ValueError(f"YAML 内容不是列表: {path}")
    return data


def build_alias_map(exercises_yml: Path) -> dict[str, str]:
    """aliases_cn -> name_cn 映射；同时 name_cn 自身也映射到自己。"""
    with exercises_yml.open("r", encoding="utf-8") as f:
        ex = yaml.safe_load(f) or []

    mapping: dict[str, str] = {}
    for item in ex:
        name_cn = _norm_space(item.get("name_cn", ""))
        if not name_cn:
            continue
        mapping[_norm_space(name_cn)] = name_cn
        for alias in item.get("aliases_cn", []) or []:
            alias = _norm_space(alias)
            if alias:
                mapping[alias] = name_cn
    return mapping


def canonicalize(name: str, alias_map: dict[str, str]) -> str:
    n = _norm_space(name)
    if n in alias_map:
        return alias_map[n]
    no_space = n.replace(" ", "")
    for k, v in alias_map.items():
        if k.replace(" ", "") == no_space:
            return v
    return n


def _filter_by_source(records: list[dict], source_label: str | None) -> list[dict]:
    """与 002_daily_report.py 保持一致：GBM 允许 None/''/'GBM'；其它源严格匹配 upper()."""
    if not source_label:
        return records
    sl = str(source_label).upper()
    if sl == "GBM":
        return [x for x in records if (x.get("source") in (None, "", "GBM"))]
    return [x for x in records if str(x.get("source")).upper() == sl]


def _safe_slug(name: str) -> str:
    """用于目录/文件名；不影响显示标题。"""
    n = _norm_space(name)
    # Windows/macOS/Linux 均安全的字符集合
    n = re.sub(r"[^\w\u4e00-\u9fff\-\.\s]", "_", n, flags=re.UNICODE)
    n = n.strip().replace(" ", "_")
    if not n:
        n = "unknown"
    return n[:120]


def _register_reportlab_cjk_font(verbose: bool = True) -> tuple[str | None, str | None]:
    """
    为 reportlab 注册 CJK 字体。
    返回 (font_name, font_path)；失败返回 (None, None)。
    可通过环境变量 REPORT_CJK_FONT 指定路径（ttf/otf/ttc）。
    """
    try:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
    except Exception:
        return (None, None)

    import os as _os
    user_font = _os.environ.get("REPORT_CJK_FONT")
    cjk_candidates: list[str] = []
    if user_font:
        cjk_candidates.append(user_font)

    cjk_candidates.extend([
        "/Library/Fonts/SourceHanSansSC-Regular.otf",
        "/System/Library/Fonts/SourceHanSansSC-Regular.otf",
        "/Library/Fonts/NotoSansCJKsc-Regular.otf",
        "/Library/Fonts/NotoSansSC-Regular.otf",
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
    ])

    for fp in cjk_candidates:
        p = Path(fp)
        if not p.exists():
            continue
        try:
            pdfmetrics.registerFont(TTFont("CJK", str(p)))
            if verbose:
                print(f"[INFO] PDF 使用 CJK 字体: {p}")
            return ("CJK", str(p))
        except Exception:
            continue

    if verbose:
        print("[WARN] 未能为 PDF 注册 CJK 字体，中文可能显示为方块。"
              "可设置环境变量 REPORT_CJK_FONT 指定 .ttf/.otf/.ttc 文件路径。")
    return (None, None)


def _write_exercise_report_md(
    ex_dir: Path,
    cn: str,
    img_rel: str | None,
    csv_rel: str | None,
    source_label: str,
    n_points: int,
    first_day: str | None,
    last_day: str | None,
    last_best: float | None,
):
    lines: list[str] = []
    lines.append(f"# 动作历史：{cn}")
    lines.append("")
    lines.append(f"- 数据源：{source_label}")
    lines.append(f"- 统计：按天最佳 e1RM（Epley）")
    lines.append(f"- 点数：{n_points}")
    if first_day and last_day:
        lines.append(f"- 覆盖日期：{first_day} → {last_day}")
    if last_best is not None:
        lines.append(f"- 最近一次最佳 e1RM：{last_best:.2f}")
    lines.append("")

    if img_rel:
        lines.append("## 趋势图")
        lines.append("")
        lines.append(f"![{cn}]({img_rel})")
        lines.append("")

    if csv_rel:
        lines.append("## 数据（CSV）")
        lines.append("")
        lines.append(f"- `{csv_rel}`")
        lines.append("")

    (ex_dir / "report.md").write_text("\n".join(lines), encoding="utf-8")


def _write_exercise_report_pdf(ex_dir: Path, cn: str, source_label: str, make_pdf: bool):
    if not make_pdf:
        return
    md_path = ex_dir / "report.md"
    if not md_path.exists():
        return
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Image
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.utils import ImageReader

        pdf_path = ex_dir / "report.pdf"
        doc = SimpleDocTemplate(str(pdf_path), pagesize=A4)
        styles = getSampleStyleSheet()

        cjk_font_name, _ = _register_reportlab_cjk_font(verbose=False)

        base_normal = deepcopy(styles["Normal"])
        if cjk_font_name:
            base_normal.fontName = cjk_font_name
        styleN = base_normal
        styleH1 = ParagraphStyle("H1", parent=styleN, fontSize=14, leading=18, spaceAfter=8)
        styleH2 = ParagraphStyle("H2", parent=styleN, fontSize=12, leading=16, spaceAfter=6)

        story = []
        # 读 md（非常轻量的解析：标题/普通行/图片）
        md_lines = md_path.read_text(encoding="utf-8").splitlines()
        for line in md_lines:
            t = line.strip()
            if not t:
                story.append(Spacer(1, 10))
                continue
            if t.startswith("# "):
                story.append(Paragraph(t[2:].strip(), styleH1))
                story.append(Spacer(1, 10))
            elif t.startswith("## "):
                story.append(Paragraph(t[3:].strip(), styleH2))
                story.append(Spacer(1, 6))
            elif t.startswith("!["):
                m = re.search(r"!\[.*?\]\((.*?)\)", t)
                if m:
                    img_name = m.group(1)
                    img_path = ex_dir / img_name
                    if img_path.exists():
                        try:
                            _ = ImageReader(str(img_path))
                            story.append(Image(str(img_path), width=420, height=260))
                            story.append(Spacer(1, 10))
                        except Exception:
                            story.append(Paragraph(f"[图像载入失败: {img_name}]", styleN))
            else:
                story.append(Paragraph(t, styleN))

        doc.build(story)
        print(f"[OK] PDF 已生成：{pdf_path}")
    except Exception as e:
        print(f"[WARN] 生成 PDF 失败（{cn} / {source_label}）：{e}")


def generate_history(
    yaml_path: Path,
    exercises_yml: Path,
    outdir: Path,
    source_label: str,
    make_pdf: bool = False,
    include_unknown: bool = True,
):
    """
    为某个 source_label 生成全历史动作折线图。
    输出：
      outdir/history/index.md
      outdir/history/<exercise_slug>/{report.md, report.pdf?, <slug>_e1rm.png, <slug>_e1rm_by_day.csv}
    """
    _set_cjk_font()
    records_all = load_yaml_list(yaml_path)
    alias_map = build_alias_map(exercises_yml)
    records = _filter_by_source(records_all, source_label=source_label)

    if not records:
        print(f"[INFO] {source_label}: 无可用记录（检查 YAML 路径与 source 字段）。")
        return

    history_dir = outdir / "history"
    history_dir.mkdir(parents=True, exist_ok=True)

    # 标准化动作全集：优先 exercises.yml 的 name_cn；如 include_unknown 则补充日志里出现但未注册的动作
    canonical_names: list[str] = []
    seen = set()

    # 1) from exercises.yml
    with exercises_yml.open("r", encoding="utf-8") as f:
        ex_list = yaml.safe_load(f) or []
    for item in ex_list:
        n = _norm_space(item.get("name_cn", ""))
        if n and n not in seen:
            canonical_names.append(n)
            seen.add(n)

    # 2) from logs (optional)
    if include_unknown:
        for r in records:
            cn = canonicalize(r.get("name", ""), alias_map)
            if cn and cn not in seen:
                canonical_names.append(cn)
                seen.add(cn)

    # 排序：为了可预测（中文按 unicode 排序；你也可以改成按最近训练日期排序）
    canonical_names_sorted = sorted(canonical_names)

    index_rows = []
    for cn in canonical_names_sorted:
        # 取全历史该动作
        all_recs = [x for x in records if canonicalize(x.get("name", ""), alias_map) == cn]
        if not all_recs:
            continue

        best_by_day: dict[str, float] = {}
        info_by_day: dict[str, tuple[float | None, float | None, float | None]] = {}

        for r in all_recs:
            w = _to_float_or_none(r.get("weight"))
            reps = _to_float_or_none(r.get("rep"))
            rir = _to_float_or_none(r.get("rir"))
            rest = _to_float_or_none(r.get("rest"))  # NOTE: used only to avoid showing rest in labels
            e = e1rm_epley(w, reps, rir, source_label=source_label)
            d = _safe_date_to_str(r.get("date"))
            if e is None:
                continue
            if (d not in best_by_day) or (e > best_by_day[d]):
                best_by_day[d] = e
                # Keep label fields minimal: show weight / reps / RIR; do NOT include rest
                info_by_day[d] = (w, reps, rir)

        if not best_by_day:
            # 有动作但没有可算 e1RM 的点（比如缺 weight/rep）
            continue

        days_sorted = sorted(best_by_day.keys())
        xs = pd.to_datetime(days_sorted, errors="coerce")
        ys = [best_by_day[d] for d in days_sorted]

        # 输出单动作目录
        slug = _safe_slug(cn)
        ex_dir = history_dir / slug
        ex_dir.mkdir(parents=True, exist_ok=True)

        # Emit both vector (SVG/PDF) and raster (PNG) outputs.
        # - SVG is preferred for embedding as vector graphics into report PDFs (via svglib).
        # - PDF is kept as an additional vector artifact.
        # - PNG is for Markdown preview / tooling that can't embed SVG.
        img_name = f"{slug}_e1rm.png"
        img_name_svg = f"{slug}_e1rm.svg"
        img_name_pdf = f"{slug}_e1rm.pdf"
        csv_name = f"{slug}_e1rm_by_day.csv"

        # plot
        plt.figure()
        plt.plot(xs, ys, marker="o")
        for d, x, y in zip(days_sorted, xs, ys):
            w, reps, rir = info_by_day[d]
            # Point label: exclude rest; show weight and reps
            w_txt = "NA" if w is None else (f"{w:.0f}" if float(w).is_integer() else f"{w:.1f}")
            reps_txt = "NA" if reps is None else (f"{reps:.0f}" if float(reps).is_integer() else f"{reps:.1f}")
            label = f"W {w_txt} | R {reps_txt}"
            # x 可能是 NaT，跳过注释避免报错
            if pd.isna(x):
                continue
            plt.annotate(label, (x, y), textcoords="offset points", xytext=(0, 8), ha="center", fontsize=10)

        plt.title(f"{cn} - e1RM（按天最佳）")
        plt.xlabel("date")
        plt.ylabel("e1RM (kg)")
        plt.grid(True, linestyle="--", alpha=0.3)
        plt.xticks(rotation=45, ha="right")
        plt.tight_layout()
        # Vector outputs for crisp text/lines when embedded into PDFs
        # SVG is preferred for svglib-based embedding in 002.2_plan.py
        plt.savefig(ex_dir / img_name_svg)  # vector SVG
        plt.savefig(ex_dir / img_name_pdf)  # vector PDF
        # Raster fallback for Markdown preview / tooling that can't embed SVG
        plt.savefig(ex_dir / img_name, dpi=300)
        plt.close()

        # csv
        df = pd.DataFrame({"date": days_sorted, "best_e1rm": ys})
        df.to_csv(ex_dir / csv_name, index=False, encoding="utf-8-sig")

        first_day = days_sorted[0] if days_sorted else None
        last_day = days_sorted[-1] if days_sorted else None
        last_best = ys[-1] if ys else None

        # per-exercise report.md (+ optional pdf)
        _write_exercise_report_md(
            ex_dir=ex_dir,
            cn=cn,
            img_rel=img_name,
            csv_rel=csv_name,
            source_label=source_label,
            n_points=len(days_sorted),
            first_day=first_day,
            last_day=last_day,
            last_best=last_best,
        )
        _write_exercise_report_pdf(ex_dir, cn, source_label, make_pdf=make_pdf)

        index_rows.append({
            "动作": cn,
            "点数": len(days_sorted),
            "覆盖起始": first_day,
            "覆盖最新": last_day,
            "最新最佳e1RM": (None if last_best is None else float(last_best)),
            "链接": f"{slug}/report.md",
        })

    # index.md
    index_md = []
    index_md.append(f"# 动作历史总览（{source_label}）")
    index_md.append("")
    index_md.append(f"- 输出目录：`{history_dir}`")
    index_md.append(f"- 动作数量（有数据）：{len(index_rows)}")
    index_md.append("")
    index_md.append("## 列表")
    index_md.append("")
    if not index_rows:
        index_md.append("> 无可用动作数据（检查 YAML 字段：date/name/weight/rep/rir）。")
    else:
        # markdown table
        index_md.append("| 动作 | 点数 | 覆盖起始 | 覆盖最新 | 最新最佳e1RM | 报告 |")
        index_md.append("|---|---:|---|---|---:|---|")
        # 最新日期倒序，更符合“先看最近练的”
        def _sort_key(r):
            # None 放最后
            return (r["覆盖最新"] is None, r["覆盖最新"] or "")
        for r in sorted(index_rows, key=_sort_key, reverse=True):
            best = "" if r["最新最佳e1RM"] is None else f"{r['最新最佳e1RM']:.2f}"
            index_md.append(f"| {r['动作']} | {r['点数']} | {r['覆盖起始']} | {r['覆盖最新']} | {best} | [{r['链接']}]({r['链接']}) |")

    (history_dir / "index.md").write_text("\n".join(index_md), encoding="utf-8")
    print(f"[OK] {source_label}: history 已生成：{history_dir / 'index.md'}")


def main(argv=None):
    p = argparse.ArgumentParser(description="生成全历史动作折线图（GBM + YL），不依赖日期。")
    p.add_argument("--yaml", type=Path, default=Path("01_data/merged_logs.yaml"))
    p.add_argument("--yl-yaml", type=Path, default=Path("01_data/merged_YL_logs.yaml"))
    p.add_argument("--exercises", type=Path, default=Path("02_configs/exercises.yml"))
    p.add_argument("--outdir", type=Path, default=Path("03_reports"))
    p.add_argument("--make-pdf", action="store_true", help="为每个动作生成 report.pdf（需要 reportlab）")
    p.add_argument("--no-unknown", action="store_true", help="不包含日志里出现但未注册的动作（仅 exercises.yml）")
    args = p.parse_args(argv)

    base_out = args.outdir
    out_gbm = base_out / "GBM"
    out_yl = base_out / "YL"

    generate_history(
        yaml_path=args.yaml,
        exercises_yml=args.exercises,
        outdir=out_gbm,
        source_label="GBM",
        make_pdf=args.make_pdf,
        include_unknown=(not args.no_unknown),
    )
    generate_history(
        yaml_path=args.yl_yaml,
        exercises_yml=args.exercises,
        outdir=out_yl,
        source_label="YL",
        make_pdf=args.make_pdf,
        include_unknown=(not args.no_unknown),
    )
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())