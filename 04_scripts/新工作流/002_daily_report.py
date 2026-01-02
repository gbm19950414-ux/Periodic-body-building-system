#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
002_daily_report.py

功能：
- 生成“今日训练报告”（不做追加）：
  * 列出今天进行过的动作（标准化名称，基于 exercises.yml 的 name_cn / aliases_cn）；
  * 针对每个动作：在全历史（按源过滤）中，按“天”取该动作的最佳 e1RM（Epley：w*(1+(reps+RIR)/30)；缺 RIR 视为 0），绘制折线图并导出 CSV；
  * 汇总为 report.md。

- 同时支持 GBM 与 YL 两个数据源：
  * 读 01_data/merged_logs.yaml（GBM）与 01_data/merged_YL_logs.yaml（YL）；
  * 输出分别写入 03_reports/GBM/<date>/ 与 03_reports/YL/<date>/。

示例：
python 002_daily_report.py   --yaml 01_data/merged_logs.yaml   --yl-yaml 01_data/merged_YL_logs.yaml   --exercises 02_configs/exercises.yml   --report-date 2025-11-06   --outdir 03_reports
"""
from __future__ import annotations

import argparse
import math
from datetime import date as date_cls, datetime
from pathlib import Path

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


# ------------------------- 基础工具 -------------------------

def _norm_space(s: str) -> str:
    if s is None:
        return ""
    import re as _re
    s = str(s).replace("\u3000", " ").strip()
    s = _re.sub(r"\s+", " ", s)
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
    with exercises_yml.open("r", encoding="utf-8") as f:
        ex = yaml.safe_load(f) or []

    mapping = {}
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


# ------------------------- 报告逻辑 -------------------------

def report_today(yaml_path: Path, exercises_yml: Path, outdir: Path, report_date: str | None = None, source_label: str | None = None):
    _set_cjk_font()
    items = load_yaml_list(yaml_path)
    alias_map = build_alias_map(exercises_yml)

    if report_date is None:
        report_date = date_cls.today().isoformat()

    # 找出当天记录（源过滤）
    today_recs_all = [x for x in items if _safe_date_to_str(x.get("date")) == report_date]
    if source_label:
        if str(source_label).upper() == "GBM":
            today_recs = [x for x in today_recs_all if (x.get("source") in (None, "", "GBM"))]
        else:
            today_recs = [x for x in today_recs_all if str(x.get("source")).upper() == str(source_label).upper()]
    else:
        today_recs = today_recs_all

    if not today_recs:
        print(f"[INFO] 当天（{report_date}）无训练记录（{source_label or 'ALL'}）。")
        return

    # 标准化名称集合（保持出现顺序）
    ordered_names = []
    seen = set()
    for r in today_recs:
        cn = canonicalize(r.get("name", ""), alias_map)
        if cn not in seen:
            ordered_names.append(cn)
            seen.add(cn)

    # 输出报告目录
    day_dir = outdir / report_date
    day_dir.mkdir(parents=True, exist_ok=True)

    # 写 markdown 报告头
    md_lines = [
        f"# 今日训练报告 {report_date} ({source_label or 'ALL'})",
        "",
        "## 今日动作（标准化名称）",
        "",
    ]
    for n in ordered_names:
        md_lines.append(f"- {n}")
    md_lines.append("")

    # 为每个动作：按天统计最佳 e1RM 并作图 + CSV
    for cn in ordered_names:
        all_recs_all = [x for x in items if canonicalize(x.get("name", ""), alias_map) == cn]
        if source_label:
            if str(source_label).upper() == "GBM":
                all_recs = [x for x in all_recs_all if (x.get("source") in (None, "", "GBM"))]
            else:
                all_recs = [x for x in all_recs_all if str(x.get("source")).upper() == str(source_label).upper()]
        else:
            all_recs = all_recs_all

        best_by_day = {}
        info_by_day = {}
        for r in all_recs:
            w = _to_float_or_none(r.get("weight"))
            reps = _to_float_or_none(r.get("rep"))
            rir = _to_float_or_none(r.get("rir"))
            e = e1rm_epley(w, reps, rir, source_label)
            d = _safe_date_to_str(r.get("date"))
            if e is None:
                continue
            if (d not in best_by_day) or (e > best_by_day[d]):
                best_by_day[d] = e
                info_by_day[d] = (w, reps, rir)

        if not best_by_day:
            print(f"[WARN] 动作《{cn}》没有可计算 e1RM 的记录，跳过绘图（{source_label or 'ALL'}）。")
            continue

        days_sorted = sorted(best_by_day.keys())
        xs = pd.to_datetime(days_sorted)
        ys = [best_by_day[d] for d in days_sorted]

        plt.figure()
        plt.plot(xs, ys, marker="o")
        for d, x, y in zip(days_sorted, xs, ys):
            w, reps, rir = info_by_day[d]
            label = f"{(w if w is not None else 'NA')}, {(reps if reps is not None else 'NA')}, {(rir if rir is not None else 'NA')}"
            plt.annotate(label, (x, y), textcoords="offset points", xytext=(0, 8), ha="center", fontsize=8)

        plt.title(f"{cn} - e1RM（按天最佳）")
        plt.xlabel("date")
        plt.ylabel("e1RM (kg)")
        plt.grid(True, linestyle="--", alpha=0.3)
        # 倾斜横坐标标签，避免日期重叠被截断
        plt.xticks(rotation=45, ha="right")
        
        img_path = day_dir / f"{cn}_e1rm.png"
        plt.tight_layout()
        plt.savefig(img_path, dpi=150)
        plt.close()

        md_lines.append(f"### {cn}")
        md_lines.append("")
        md_lines.append(f"![{cn}]({img_path.name})")
        md_lines.append("")

        csv_path = day_dir / f"{cn}_e1rm_by_day.csv"
        df = pd.DataFrame({"date": days_sorted, "best_e1rm": ys})
        df.to_csv(csv_path, index=False, encoding="utf-8-sig")

    md_path = day_dir / "report.md"
    md_path.write_text("\n".join(md_lines), encoding="utf-8")

    # ---- 生成 PDF 报告 ----
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from copy import deepcopy

        pdf_path = day_dir / "report.pdf"
        doc = SimpleDocTemplate(str(pdf_path), pagesize=A4)
        styles = getSampleStyleSheet()

        # --- Register a CJK-capable font for Chinese ---
        cjk_font_name = None

        # 允许通过环境变量指定字体路径，优先级最高：
        #   export REPORT_CJK_FONT="/System/Library/Fonts/PingFang.ttc"
        import os as _os
        user_font = _os.environ.get("REPORT_CJK_FONT")
        cjk_candidates = []
        if user_font:
            cjk_candidates.append(user_font)

        # 常见 macOS 路径候选（按优先级尝试）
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
                # 不再限制后缀，TTC/TTF/OTF 都尝试注册
                pdfmetrics.registerFont(TTFont("CJK", str(p)))
                cjk_font_name = "CJK"
                print(f"[INFO] PDF 使用 CJK 字体: {p}")
                break
            except Exception:
                # 某些 TTC 可能不被支持，失败就继续尝试下一个候选
                continue

        if not cjk_font_name:
            print("[WARN] 未能为 PDF 注册 CJK 字体，中文可能显示为方块。"
                  "可设置环境变量 REPORT_CJK_FONT 指定 .ttf/.otf/.ttc 文件路径。")

        # Build paragraph styles (fallback to default if no CJK font was registered)
        base_normal = deepcopy(styles["Normal"])
        if cjk_font_name:
            base_normal.fontName = cjk_font_name
        styleN  = base_normal
        styleH1 = ParagraphStyle("H1", parent=styleN, fontSize=14, leading=18, spaceAfter=8)
        styleH2 = ParagraphStyle("H2", parent=styleN, fontSize=12, leading=16, spaceAfter=6)
        styleH3 = ParagraphStyle("H3", parent=styleN, fontSize=11, leading=14, spaceAfter=4)

        story = []

        # 读取 markdown 结构生成简化文本与图片
        for line in md_lines:
            line_stripped = line.strip()
            if not line_stripped:
                story.append(Spacer(1, 12))
                continue
            if line_stripped.startswith("# "):
                story.append(Paragraph(line_stripped[2:].strip(), styleH1))
                story.append(Spacer(1, 12))
            elif line_stripped.startswith("## "):
                story.append(Paragraph(line_stripped[3:].strip(), styleH2))
                story.append(Spacer(1, 8))
            elif line_stripped.startswith("### "):
                story.append(Paragraph(line_stripped[4:].strip(), styleH3))
                story.append(Spacer(1, 6))
            elif line_stripped.startswith("!["):
                import re
                m = re.search(r"!\[.*?\]\((.*?)\)", line_stripped)
                if m:
                    img_name = m.group(1)
                    img_path = day_dir / img_name
                    if img_path.exists():
                        try:
                            img = ImageReader(str(img_path))
                            from reportlab.platypus import Image
                            story.append(Image(str(img_path), width=400, height=250))
                            story.append(Spacer(1, 12))
                        except Exception as e:
                            story.append(Paragraph(f"[图像载入失败: {img_name}]", styleN))
            else:
                story.append(Paragraph(line_stripped, styleN))

        doc.build(story)
        print(f"[OK] PDF 报告已生成：{pdf_path}")
    except Exception as e:
        print(f"[WARN] 生成 PDF 报告失败：{e}")

    print(f"[OK] 报告已生成：{md_path}")
    print(f"[OK] 图表/CSV 输出目录：{day_dir}")


def main(argv=None):
    p = argparse.ArgumentParser(description="生成今日训练报告（GBM + YL），不进行追加。")
    p.add_argument("--yaml", type=Path, default=Path("01_data/merged_logs.yaml"))
    p.add_argument("--yl-yaml", type=Path, default=Path("01_data/merged_YL_logs.yaml"))
    p.add_argument("--exercises", type=Path, default=Path("02_configs/exercises.yml"))
    p.add_argument("--outdir", type=Path, default=Path("03_reports"))
    p.add_argument("--report-date", type=str, default=None, help="YYYY-MM-DD；为空则为今天")
    args = p.parse_args(argv)

    base_out = args.outdir
    out_gbm = base_out / "GBM"
    out_yl  = base_out / "YL"

    # 仅生成报告；按源过滤
    report_today(args.yaml, args.exercises, out_gbm, args.report_date, source_label="GBM")
    report_today(args.yl_yaml, args.exercises, out_yl, args.report_date, source_label="YL")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
