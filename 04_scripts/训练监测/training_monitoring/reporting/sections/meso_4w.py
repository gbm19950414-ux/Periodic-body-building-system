# -*- coding: utf-8 -*-

from pathlib import Path
import matplotlib.pyplot as plt
import pandas as pd

def _plot_exposure_heatmap(exposure_session_df: pd.DataFrame, out_path: Path, *, value_col: str = "any_exposure",label_map: dict | None = None) -> None:
    """
    画“肌肉×时间”的暴露热图，输出 PNG。
    value_col 可选：any_exposure / primary_exposure / secondary_exposure
    """
    df = exposure_session_df.copy()
    print("[HM] ===== ENTER heatmap =====")
    print("[HM] df.shape:", df.shape)
    print("[HM] df.columns:", list(df.columns))
    print("[HM] value_col:", value_col)
    print("[HM] label_map size:", 0 if label_map is None else len(label_map))
    if df.empty:
        return

    # 只保留需要列
    need = {"date", "muscle", value_col}
    miss = need - set(df.columns)
    if miss:
        raise ValueError(f"exposure_session_df missing columns: {sorted(miss)}")

    df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    df["muscle"] = df["muscle"].astype(str)
    print("[HM] muscle sample (pre-pivot):", df["muscle"].head(10).tolist())
    print("[HM] date sample (pre-pivot):", df["date"].head(10).tolist())
    if value_col in df.columns:
        print("[HM] value_col stats:", df[value_col].value_counts(dropna=False).head(10).to_dict())
    else:
        print("[HM] value_col MISSING")
    label_map = label_map or {}

    # 透视成 muscle×date 矩阵
    mat = df.pivot_table(index="muscle", columns="date", values=value_col, aggfunc="max", fill_value=0)
    print("[HM] mat shape after pivot:", mat.shape)
    print("[HM] mat.index sample (ids):", list(mat.index[:10]))

    # 如果你不想把“纯副肌/稳定肌”刷屏，可以只画出现过 primary 的肌群：
    # （可选，建议开启）
    if "primary_exposure" in df.columns:
        primary_days = df.groupby("muscle")["primary_exposure"].sum()
        keep = primary_days[primary_days > 0].index
        mat = mat.loc[mat.index.intersection(keep)]
    print("[HM] mat shape after primary filter:", mat.shape)

    # Display: map muscle ids to labels (Chinese) for y-axis
    mat.index = [label_map.get(str(m), str(m)) for m in mat.index]
    print("[HM] mat.index sample (mapped):", list(mat.index[:10]))


    if mat.size:
        print("[HM] mat all-zero:", bool((mat.values == 0).all()))
        print("[HM] mat any-nan:", bool(pd.isna(mat.values).any()))
    else:
        print("[HM] mat is EMPTY after filter")

    # 图尺寸：按肌群数自适应
    n_muscles = max(len(mat.index), 1)
    n_days = max(len(mat.columns), 1)
    fig_w = max(10, n_days * 0.25)
    fig_h = max(4, n_muscles * 0.25)

    plt.figure(figsize=(fig_w, fig_h))
    plt.imshow(mat.values, aspect="auto")  # 不指定 cmap（用默认）
    plt.yticks(range(len(mat.index)), mat.index)
    plt.xticks(range(len(mat.columns)), [d.strftime("%m-%d") for d in mat.columns], rotation=90)
    plt.title(f"Effective Exposure Heatmap ({value_col})")
    plt.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(out_path, dpi=160)
    print("[HM] ===== EXIT heatmap =====")
    plt.close()

from typing import Dict, Any, Optional
import pandas as pd

from ..md import h2, bullet, df_to_md


def render_meso_4w_frequency(assessment_or_ctx, diagnostics=None, out_dir=None) -> str:
    """
    4 周频率结构 review（只读、标签化，不讨论刺激量）。
    约定：frequency_assessment_df 放在 ctx.artifacts["frequency_assessment_df"]
    传入 report 时，推荐塞进 diagnostics["frequency_assessment_df"]。
    """
    # Compat: caller may pass ctx (FeatureContext with .artifacts) or an assessment dict
    ctx = assessment_or_ctx if hasattr(assessment_or_ctx, "artifacts") else None
    assessment = assessment_or_ctx if ctx is None else {}
    artifacts = ctx.artifacts if ctx is not None else {}

    # unified getters
    label_map = (artifacts.get("muscle_label_map") or (diagnostics or {}).get("muscle_label_map") or {})

    # frequency assessment df
    freq_df = (
        artifacts.get("frequency_assessment_df")
        or (diagnostics or {}).get("frequency_assessment_df")
        or assessment.get("frequency_assessment_df")
    )

    # muscle progress df
    mp_df = (
        artifacts.get("muscle_progress_df")
        or (diagnostics or {}).get("muscle_progress_df")
        or assessment.get("muscle_progress_df")
    )

    # exposure session df for heatmap
    exp_df = (
        artifacts.get("exposure_session_df")
        or (diagnostics or {}).get("exposure_session_df")
        or assessment.get("exposure_session_df")
    )

    md = []
    md.append(h2("4-Week Frequency Structure Review"))

    md.append(
        "前提：本节仅评估 4 周内“有效刺激暴露”的时间分布结构（frequency structure），"
        "默认假设训练量已在周级窗口完成校准。\n\n"
    )

    skipped = assessment.get("frequency_assessment_skipped", False)
    reason = assessment.get("frequency_assessment_skip_reason")

    if skipped:
        md.append(bullet(f"Skipped: {reason or 'system_fatigue'}"))
        md.append("\n")
        return "".join(md)

    if freq_df is None or freq_df.empty:
        md.append("_(no frequency_assessment_df)_\n\n")
        return "".join(md)

    # 建议只展示关键列（避免 report 过长）
    cols = [
        "muscle", "label", "reason",
        "mean_weekly_any_exposures", "max_weekly_any_exposures",
        "max_gap_days", "primary_fraction",
    ]
    # --- Heatmap ---
    if out_dir is not None:
        if exp_df is not None and not exp_df.empty:
            img_path = Path(out_dir) / "meso4w_exposure_heatmap_any.png"
            _plot_exposure_heatmap(exp_df, img_path, value_col="any_exposure",label_map=label_map)
            _plot_exposure_heatmap(exp_df, Path(out_dir)/"meso4w_exposure_heatmap_primary.png", value_col="primary_exposure",label_map=label_map)
            _plot_exposure_heatmap(exp_df, Path(out_dir)/"meso4w_exposure_heatmap_secondary.png", value_col="secondary_exposure",label_map=label_map)
            # Markdown 引用本地图片（相对路径更稳）
            md.append("### Exposure Heatmap (any_exposure)\n\n")
            md.append(f"![Exposure Heatmap]({img_path.name})\n\n")
    # 展示时按 label 再按 muscle 排序
    show = freq_df.copy()
    for c in ["label", "muscle"]:
        if c not in show.columns:
            pass
    if "label" in show.columns and "muscle" in show.columns:
        show = show.sort_values(["label", "muscle"])

    if "muscle" in show.columns:
        show["muscle"] = show["muscle"].astype(str).map(label_map).fillna(show["muscle"])
        # 也可以把列名改成中文
        # show = show.rename(columns={"muscle": "肌肉"})
    md.append(df_to_md(show, cols=cols, max_rows=60))
    md.append(
        "解释：\n"
        "- stable：结构稳定\n"
        "- over_sparse：暴露过稀疏（均值过低/出现长间隔）\n"
        "- over_concentrated：暴露过集中（某周暴露过高）\n"
        "- high_variance：暴露间隔波动大\n"
        "- secondary_dominant：主要暴露来自副肌（通常仅对“本应被主练的目标肌群”有意义）\n\n"
    )

    # ===== Muscle Progress Validation (动作趋势 → 肌肉层验证) =====

    md.append(h2("4-Week Muscle Progress Validation"))
    md.append(
        "本节用于验证：在当前 4 周暴露频率结构下，各肌肉群是否通过其**主练动作的表现趋势**体现出进步。\n"
        "动作仅作为观测窗口（sensor），决策单位仍为肌肉群本身。\n\n"
    )

    if mp_df is None or mp_df.empty:
        md.append("_(no muscle_progress_df)_\n\n")
    else:
        show_mp = mp_df.copy()
        if "muscle" in show_mp.columns:
            show_mp["muscle"] = show_mp["muscle"].astype(str).map(label_map).fillna(show_mp["muscle"])

        mp_cols = [
            "muscle",
            "status",
            "muscle_score",
            "n_exercises",
            "n_total_points",
        ]

        md.append(df_to_md(show_mp, cols=mp_cols, max_rows=60))
        md.append(
            "解释：\n"
            "- improving：在当前频率下，主练动作整体呈现正向趋势\n"
            "- stable：趋势接近 0，尚无明显进步或退步\n"
            "- regressing：动作趋势整体下降，可能恢复或结构存在问题\n"
            "- unknown：数据不足，暂不用于频率决策\n\n"
        )
    return "".join(md)
