#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
002.2_plan.py

从 log.xlsx 的「训练计划」sheet 读取训练模版（A/B/C/D），并为每个 source（GBM/YL）
输出 4 份 PDF（A/B/C/D）。

每份 PDF 内容：
1) 一张“可填写”的计划表格（weight/rep/rir/rest 为空）
2) 每个动作对应的历史趋势图（优先嵌入 SVG 矢量图，若无则回退 PNG，均来自 002.1_exercise_history.py 的输出目录）

表格列：
训练模版 | 顺序 | 目标半身 | 目标动作模式 | rep范围 | 目标阻力曲线 | 目标肌肉区域 | name | weight | rep | rir | rest

其中：
- “动作名称”会按 02_configs/exercises.yml 的 name_cn / aliases_cn 映射为标准 name（填入 name 列）。
- weight/rep/rir/rest 留空用于训练时手写或电子填写。
- 历史趋势图查找规则（优先 SVG 矢量，若无则 PNG）：
  {reports_base}/{source}/history/{slug}/{slug}_e1rm.svg  （优先，打印/缩放清晰）
  {reports_base}/{source}/history/{slug}/{slug}_e1rm.png  （回退，若无 SVG）
  其中 slug 与 002.1_exercise_history.py 的 _safe_slug(name_cn) 一致。

用法示例：
python 002.2_plan.py \
  --log-xlsx logs.xlsx \
  --plan-sheet 训练计划 \
  --exercises-yml 02_configs/exercises.yml \
  --reports-base 03_reports \
  --outdir 03_reports

输出示例：
03_reports/GBM/plan/GBM_plan_A.pdf
03_reports/YL/plan/YL_plan_A.pdf
...

注意：
- 生成 PDF 需要 reportlab（本环境已安装）。
- 中文字体：
  - 默认尝试系统字体（PingFang/Noto/SourceHan 等）
  - 也可设置环境变量 REPORT_CJK_FONT=/path/to/font.ttf 来指定
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import re
from typing import Optional, List, Dict

import pandas as pd
import yaml

# reportlab

from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.lib import colors
from reportlab.platypus import (
    Paragraph, Spacer, Table, TableStyle,
    Image, PageBreak, KeepTogether, KeepInFrame,
    BaseDocTemplate, PageTemplate, Frame, NextPageTemplate
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

# Optional: embed SVG as true vector in PDF (crisp when printing)
from reportlab.platypus import Flowable

try:
    from svglib.svglib import svg2rlg  # type: ignore
    from reportlab.graphics import renderPDF  # type: ignore
    _HAS_SVGLIB = True
except Exception:
    svg2rlg = None  # type: ignore
    renderPDF = None  # type: ignore
    _HAS_SVGLIB = False


class SvgFlowable(Flowable):
    """Embed an SVG as vector graphics into a platypus story."""

    def __init__(self, svg_path: str, width: float, height: float):
        super().__init__()
        self.svg_path = svg_path
        self.width = width
        self.height = height

    def wrap(self, availWidth, availHeight):
        return self.width, self.height

    def draw(self):
        if not _HAS_SVGLIB:
            return
        drawing = svg2rlg(self.svg_path)
        if drawing is None:
            return
        dw = getattr(drawing, 'width', None) or 1
        dh = getattr(drawing, 'height', None) or 1
        scale = min(self.width / dw, self.height / dh)
        drawing.scale(scale, scale)
        renderPDF.draw(drawing, self.canv, 0, 0)


# --------------------------
# Path helpers (project-root aware)
# --------------------------

def project_root() -> Path:
    """Assume this script lives in <root>/04_scripts/新工作流/002.2_plan.py."""
    try:
        return Path(__file__).resolve().parents[2]
    except Exception:
        return Path.cwd()


def resolve_path(p: Path, root: Path) -> Path:
    """Resolve relative paths against project root; keep absolute paths as-is."""
    if p is None:
        return p
    p = Path(p)
    if p.is_absolute():
        return p
    return (root / p).resolve()


# --------------------------
# Utilities: canonicalize / slug (match 002.1)
# --------------------------

def _norm_space(s: str) -> str:
    if s is None:
        return ""
    s = str(s).replace("\u3000", " ").strip()
    s = re.sub(r"\s+", " ", s)
    return s

def build_alias_map(exercises_yml: Path) -> Dict[str, str]:
    """aliases_cn -> name_cn 映射；name_cn 也映射到自己。"""
    with exercises_yml.open("r", encoding="utf-8") as f:
        ex = yaml.safe_load(f) or []
    mapping: Dict[str, str] = {}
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

def canonicalize(name: str, alias_map: Dict[str, str]) -> str:
    n = _norm_space(name)
    if n in alias_map:
        return alias_map[n]
    no_space = n.replace(" ", "")
    for k, v in alias_map.items():
        if k.replace(" ", "") == no_space:
            return v
    return n

def safe_slug(name: str) -> str:
    """目录/文件名安全化（与 002.1 的逻辑保持一致）。"""
    n = _norm_space(name)
    n = re.sub(r"[^\w\u4e00-\u9fff\-\.\s]", "_", n, flags=re.UNICODE)
    n = n.strip().replace(" ", "_")
    if not n:
        n = "unknown"
    return n[:120]


# --------------------------
# PDF font (CJK)
# --------------------------

def register_cjk_font(verbose: bool = True) -> str:
    """
    注册并返回 reportlab fontName（默认 'Helvetica'）。
    若找到 CJK 字体，则注册为 'CJK' 并返回 'CJK'。
    """
    import os
    user_font = os.environ.get("REPORT_CJK_FONT")

    candidates: List[str] = []
    if user_font:
        candidates.append(user_font)

    candidates.extend([
        "/Library/Fonts/SourceHanSansSC-Regular.otf",
        "/System/Library/Fonts/SourceHanSansSC-Regular.otf",
        "/Library/Fonts/NotoSansCJKsc-Regular.otf",
        "/Library/Fonts/NotoSansSC-Regular.otf",
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/System/Library/Fonts/Hiragino Sans GB W3.ttc",
    ])

    for fp in candidates:
        p = Path(fp)
        if not p.exists():
            continue
        try:
            pdfmetrics.registerFont(TTFont("CJK", str(p)))
            if verbose:
                print(f"[INFO] PDF 使用 CJK 字体: {p}")
            return "CJK"
        except Exception:
            continue

    if verbose:
        print("[WARN] 未能注册 CJK 字体，中文可能显示为方块。"
              "可设置环境变量 REPORT_CJK_FONT 指定字体路径。")
    return "Helvetica"


# --------------------------
# Data model
# --------------------------

PLAN_COLUMNS = [
    "训练模版", "顺序", "目标半身", "目标动作模式", "rep范围",
    "目标阻力曲线", "目标肌肉区域", "动作名称"
]

OUTPUT_COLUMNS = [
    "训练模版", "顺序", "目标半身", "目标动作模式", "rep范围",
    "目标阻力曲线", "目标肌肉区域", "name", "weight", "rep", "rir", "rest"
]

TEMPLATES = ["A", "B", "C", "D"]

@dataclass
class PlanRow:
    template: str
    order: int
    half: str
    pattern: str
    rep_range: str
    resistance_curve: str
    muscle_region: str
    raw_name: str
    canonical_name: str


# --------------------------
# Core logic
# --------------------------

def read_plan_sheet(log_xlsx: Path, sheet: str) -> pd.DataFrame:
    df = pd.read_excel(log_xlsx, sheet_name=sheet)
    # normalize columns: strip spaces
    df.columns = [_norm_space(c) for c in df.columns]
    missing = [c for c in PLAN_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"训练计划 sheet 缺少列：{missing}（当前列：{list(df.columns)}）")
    df = df[PLAN_COLUMNS].copy()
    # drop empty rows
    df = df.dropna(subset=["训练模版", "动作名称"], how="any")
    df["训练模版"] = df["训练模版"].astype(str).str.strip()
    return df

def build_plan_rows(df: pd.DataFrame, alias_map: Dict[str, str]) -> List[PlanRow]:
    rows: List[PlanRow] = []
    for _, r in df.iterrows():
        tpl = _norm_space(r.get("训练模版"))
        if tpl not in TEMPLATES:
            continue
        raw_name = _norm_space(r.get("动作名称"))
        canonical = canonicalize(raw_name, alias_map)
        # order might be float from Excel
        order_val = r.get("顺序")
        try:
            order_int = int(order_val)
        except Exception:
            try:
                order_int = int(float(order_val))
            except Exception:
                order_int = 0
        rows.append(PlanRow(
            template=tpl,
            order=order_int,
            half=_norm_space(r.get("目标半身")),
            pattern=_norm_space(r.get("目标动作模式")),
            rep_range=_norm_space(r.get("rep范围")),
            resistance_curve=_norm_space(r.get("目标阻力曲线")),
            muscle_region=_norm_space(r.get("目标肌肉区域")),
            raw_name=raw_name,
            canonical_name=canonical,
        ))
    # sort within template by order
    rows.sort(key=lambda x: (x.template, x.order))
    return rows


def find_history_artifact(reports_base: Path, source: str, canonical_name: str) -> Dict[str, Optional[Path]]:
    """Return available history artifacts for an exercise.

    Preference order for embedding into PDFs:
      1) SVG (vector, crisp for printing)
      2) PNG (raster fallback)

    Expected paths under reports_base:
      {reports_base}/{source}/history/{slug}/{slug}_e1rm.svg
      {reports_base}/{source}/history/{slug}/{slug}_e1rm.png
    """
    slug = safe_slug(canonical_name)
    base = reports_base / source / "history" / slug
    svg = base / f"{slug}_e1rm.svg"
    png = base / f"{slug}_e1rm.png"
    return {
        "svg": svg if svg.exists() else None,
        "png": png if png.exists() else None,
    }


# --------------------------
# PDF rendering
# --------------------------

def make_table_data(rows: List[PlanRow]) -> List[List[str]]:
    data: List[List[str]] = [OUTPUT_COLUMNS]
    for pr in rows:
        data.append([
            pr.template,
            str(pr.order),
            pr.half,
            pr.pattern,
            pr.rep_range,
            pr.resistance_curve,
            pr.muscle_region,
            pr.canonical_name,  # name
            "", "", "", "",     # weight/rep/rir/rest
        ])
    return data

def build_plan_pdf(
    out_pdf: Path,
    source: str,
    template: str,
    plan_rows: List[PlanRow],
    reports_base: Path,
    font_name: str,
    one_page: bool = False,
):
    out_pdf.parent.mkdir(parents=True, exist_ok=True)

    # Setup BaseDocTemplate with two PageTemplates for mixed orientation
    land_w, land_h = landscape(A4)
    port_w, port_h = A4

    # Margins for table page (landscape)
    left_margin = 12 * mm
    right_margin = 12 * mm
    top_margin = 10 * mm
    bottom_margin = 10 * mm

    # Margins for gallery page (portrait)
    gal_margin = 5 * mm

    frame1 = Frame(
        left_margin,
        bottom_margin,
        land_w - left_margin - right_margin,
        land_h - top_margin - bottom_margin,
        id='frame1'
    )
    frame2 = Frame(
        gal_margin,
        gal_margin,
        port_w - 2 * gal_margin,
        port_h - 2 * gal_margin,
        id='frame2'
    )

    doc = BaseDocTemplate(
        str(out_pdf),
        title=f"{source} Plan {template}",
        author="002.2_plan.py",
    )
    pt1 = PageTemplate(id='table', pagesize=(land_w, land_h), frames=[frame1])
    pt2 = PageTemplate(id='gallery', pagesize=(port_w, port_h), frames=[frame2])
    doc.addPageTemplates([pt1, pt2])

    styles = getSampleStyleSheet()
    base = styles["Normal"]
    base.fontName = font_name
    base.fontSize = 9
    base.leading = 11

    title_style = ParagraphStyle(
        "Title",
        parent=base,
        fontSize=16,
        leading=18,
        spaceAfter=8,
    )
    h2_style = ParagraphStyle(
        "H2",
        parent=base,
        fontSize=12,
        leading=14,
        spaceBefore=8,
        spaceAfter=6,
    )
    small_style = ParagraphStyle(
        "Small",
        parent=base,
        fontSize=9,
        leading=11,
    )

    story = []
    title_p = Paragraph(f"{source} 训练计划（模版 {template}）", title_style)
    note_p = Paragraph("表格中 weight/rep/rir/rest 留空，用于训练现场填写。", small_style)
    top_spacer = Spacer(1, 6)
    story.extend([title_p, note_p, top_spacer])

    # Table
    data = make_table_data(plan_rows)

    # Column widths (tuned for landscape A4)
    col_widths = [
        18*mm, 12*mm, 18*mm, 30*mm, 16*mm, 28*mm, 75*mm,
        35*mm, 16*mm, 16*mm, 14*mm, 16*mm
    ]

    tbl = Table(data, colWidths=col_widths, repeatRows=1)
    tbl_style = TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), font_name),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("LEADING", (0, 0), (-1, -1), 10),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F0F0F0")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.black),
        ("ALIGN", (0, 0), (-1, 0), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#C8C8C8")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#FAFAFA")]),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ])
    tbl.setStyle(tbl_style)
    story.append(tbl)

    # Switch to gallery page template before page break
    story.append(NextPageTemplate('gallery'))
    story.append(PageBreak())

    # Gallery page (image-only, max 15), portrait A4 with tight 3x5 grid, no captions, no padding/borders
    max_items = min(len(plan_rows), 15)
    cols = 3
    rows = 5

    g_w = frame2._aW
    g_h = frame2._aH

    cell_w = g_w / cols
    cell_h = g_h / rows

    cells = []
    for pr in plan_rows[:max_items]:
        art = find_history_artifact(reports_base, source, pr.canonical_name)
        svg = art.get("svg")
        png = art.get("png")

        if svg is not None and _HAS_SVGLIB:
            cells.append(KeepInFrame(cell_w, cell_h, [SvgFlowable(str(svg), cell_w, cell_h)], mode='shrink'))
        elif png is not None:
            img = Image(str(png))
            iw, ih = img.imageWidth, img.imageHeight
            if iw and ih:
                scale = min(cell_w / iw, cell_h / ih, 1.0)
                img.drawWidth = iw * scale
                img.drawHeight = ih * scale
            cells.append(KeepInFrame(cell_w, cell_h, [img], mode='shrink'))
        else:
            cells.append("")

    while len(cells) < cols * rows:
        cells.append("")

    grid_rows = [cells[i:i+cols] for i in range(0, cols*rows, cols)]
    gallery = Table(grid_rows, colWidths=[cell_w]*cols, rowHeights=[cell_h]*rows)
    gallery.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    story.append(gallery)

    doc.build(story)
    print(f"[OK] {out_pdf}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="从 log.xlsx 的训练计划 sheet 生成 A/B/C/D 计划 PDF（GBM/YL）。")
    ap.add_argument("--log-xlsx", type=Path, default=Path("01_data/logs/logs.xlsx"), help="包含训练计划 sheet 的 Excel（相对路径按项目根目录解析）")
    ap.add_argument("--yl-log-xlsx", type=Path, default=Path("01_data/logs/YL_logs.xlsx"),
                    help="YL source 使用的训练计划 Excel（相对路径按项目根目录解析）")
    ap.add_argument("--plan-sheet", type=str, default="训练计划", help="训练计划 sheet 名称")
    ap.add_argument("--exercises-yml", type=Path, default=Path("02_configs/exercises.yml"), help="动作标准库（name_cn/aliases_cn）（相对路径按项目根目录解析）")
    ap.add_argument("--reports-base", type=Path, default=Path("03_reports"), help="002.1 输出的 reports 根目录（相对路径按项目根目录解析）")
    ap.add_argument("--outdir", type=Path, default=Path("03_reports"), help="PDF 输出根目录（相对路径按项目根目录解析）")
    ap.add_argument("--sources", type=str, default="GBM,YL", help="逗号分隔：GBM,YL")
    ap.add_argument("--one-page", action="store_true", help="两页模式：第1页计划表，第2页动作历史图集（最多15个动作，优先可读性）")
    args = ap.parse_args(argv)

    # Resolve user-provided (or default) relative paths against project root
    root = project_root()
    args.log_xlsx = resolve_path(args.log_xlsx, root)
    args.yl_log_xlsx = resolve_path(args.yl_log_xlsx, root)
    args.exercises_yml = resolve_path(args.exercises_yml, root)
    args.reports_base = resolve_path(args.reports_base, root)
    args.outdir = resolve_path(args.outdir, root)

    if not args.log_xlsx.exists():
        raise SystemExit(
            f"[ERROR] 找不到 log-xlsx 文件：{args.log_xlsx}\n"
            f"你可以：\n"
            f"  1) 在项目根目录放置 01_data/logs/logs.xlsx\n"
            f"  2) 或运行：python 002.2_plan.py --log-xlsx 01_data/logs/logs.xlsx\n"
            f"  3) 或指定你的实际路径。"
        )

    if not args.exercises_yml.exists():
        raise SystemExit(
            f"[ERROR] 找不到 exercises-yml 文件：{args.exercises_yml}\n"
            f"请指定：--exercises-yml 02_configs/exercises.yml（或你的实际路径）。"
        )

    alias_map = build_alias_map(args.exercises_yml)

    # 读取 GBM 训练计划
    df_gbm = read_plan_sheet(args.log_xlsx, args.plan_sheet)
    plan_rows_gbm = build_plan_rows(df_gbm, alias_map)

    # 读取 YL 训练计划（可与 GBM 不同文件）
    if args.yl_log_xlsx.exists():
        df_yl = read_plan_sheet(args.yl_log_xlsx, args.plan_sheet)
        plan_rows_yl = build_plan_rows(df_yl, alias_map)
    else:
        raise SystemExit(
            f"[ERROR] 找不到 YL log-xlsx 文件：{args.yl_log_xlsx}"
        )

    font_name = register_cjk_font(verbose=True)
    if not _HAS_SVGLIB:
        print("[WARN] 未检测到 svglib，无法嵌入 SVG 矢量图，将回退使用 PNG。可 pip install svglib 以获得打印级清晰度。")

    sources = [s.strip().upper() for s in args.sources.split(",") if s.strip()]
    for source in sources:
        if source not in ("GBM", "YL"):
            print(f"[WARN] 未知 source={source}，仍会尝试输出。")

        for tpl in TEMPLATES:
            if source == "YL":
                rows = [r for r in plan_rows_yl if r.template == tpl]
            else:
                rows = [r for r in plan_rows_gbm if r.template == tpl]
            if not rows:
                print(f"[INFO] {source} 模版 {tpl}：无动作，跳过。")
                continue

            out_pdf = args.outdir / source / "plan" / f"{source}_plan_{tpl}.pdf"
            build_plan_pdf(
                out_pdf=out_pdf,
                source=source,
                template=tpl,
                plan_rows=rows,
                reports_base=args.reports_base,
                font_name=font_name,
                one_page=args.one_page,
            )

    print("[DONE] 全部计划 PDF 已生成。")


if __name__ == "__main__":
    main()