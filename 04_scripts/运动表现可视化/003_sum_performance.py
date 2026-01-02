#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
generate_daily_performance_summary.py

从 05_output/_performance 文件夹读取所有 performance_*.csv 文件，
计算每天的理论运动表现值，并输出图表和结果表。
"""

import os
import glob
import pandas as pd
import matplotlib.pyplot as plt
import datetime as dt
import matplotlib.dates as mdates
import numpy as np
INPUT_DIR = os.path.abspath("./05_output/_performance")
OUTPUT_CSV = os.path.join(INPUT_DIR, "daily_performance_summary.csv")
OUTPUT_PNG = os.path.join(INPUT_DIR, "daily_performance_summary.png")
# 配置：横轴开始日期（含）；纵轴最小值
START_DATE = "2024-08-19"   # 改成你想要的起始日期；例如 "2025-07-01"
Y_MIN = 0.4                  # 纵坐标下限
# 趋势线灵敏度（半衰期，天）：数值越小越“灵敏”
TREND_HALFLIFE = 7

def read_all_performance():
    """
    读取所有 performance_*.csv 文件。
    每个文件的格式：
      A列: date 和 动作名称
      B列: 日期值 和 e1RM
    返回 DataFrame: columns = [date, action, e1rm]
    """
    all_records = []
    files = sorted(glob.glob(os.path.join(INPUT_DIR, "performance_*.csv")))
    if not files:
        raise SystemExit(f"未找到任何 performance_*.csv 文件于 {INPUT_DIR}")

    for f in files:
        df = pd.read_csv(f, header=None, names=["A", "B"])
        if df.empty:
            continue
        date_str = str(df.loc[0, "B"]).strip()  # 第一行存放日期
        tmp = df.iloc[1:].copy()
        tmp["date"] = date_str
        tmp.rename(columns={"A": "action", "B": "e1rm"}, inplace=True)
        tmp = tmp[["date", "action", "e1rm"]]
        all_records.append(tmp)

    return pd.concat(all_records, ignore_index=True)

def compute_daily_performance(df):
    """
    按需求计算每日理论运动表现值：
    - 仅保留出现次数 >=2 的动作
    - 对这些动作：当天 e1RM / 该动作所有天的最大 e1RM
    - 每天求平均

    返回两个 DataFrame：
    - summary: 每天的理论表现平均值，columns = ["date", "theoretical_performance"]
    - df_ratio: 每天每个动作的表现比例，columns = ["date", "action", "ratio"]
    """
    df["e1rm"] = pd.to_numeric(df["e1rm"], errors="coerce")
    df.dropna(subset=["e1rm"], inplace=True)

    # 找出出现次数 >=2 的动作
    # action_counts = df.groupby("action")["date"].nunique()
    # valid_actions = action_counts[action_counts >= 2].index
    # df = df[df["action"].isin(valid_actions)]

    # 计算每个动作的最大 e1RM，自适应“Top-K 平均 + 分位数”混合
	# •	思路：根据样本量动态选择计算方式。
	# •	规则示例：
	# 1.	若样本量 ≥ 10：取 95% 分位数。
	# 2.	若 4 ≤ 样本量 < 10：取最高 3 次平均。
	# 3.	若 样本量 < 4：直接取最大值。
    def robust_peak(series):
        n = len(series)
        if n >= 10:
            return series.quantile(0.95)
        elif n >= 4:
            return series.nlargest(3).mean()
        else:
            return series.max()

    max_e1rm = df.groupby("action")["e1rm"].apply(robust_peak)

    # 计算每行的 ratio
    df_ratio = df.copy()
    df_ratio["ratio"] = df_ratio.apply(lambda r: r["e1rm"] / max_e1rm[r["action"]], axis=1)
    df_ratio = df_ratio[["date", "action", "ratio"]]

    # 计算每一天的理论值
    def day_value(sub):
        # 更严格的极值裁剪：使用较低的IQR系数并设置最低比值阈值
        q1 = sub["ratio"].quantile(0.25)
        q3 = sub["ratio"].quantile(0.75)
        iqr = q3 - q1
        lower = max(q1 - 1.0 * iqr, 0.3)  # IQR系数由1.5改为1.0，并强制最低0.3
        upper = q3 + 1.0 * iqr
        filtered = sub[(sub["ratio"] >= lower) & (sub["ratio"] <= upper)]
        return filtered["ratio"].mean() if not filtered.empty else sub["ratio"].mean()

    summary = df_ratio.groupby("date").apply(day_value).reset_index()
    summary.columns = ["date", "theoretical_performance"]
    summary.sort_values("date", inplace=True)
    return summary, df_ratio

def plot_summary(summary_df):
    """
    绘制日期-理论运动表现图：
    - X轴为连续日期，从 START_DATE 开始
    - 使用散点 + 平滑趋势线（3阶多项式；点数不足时自动降阶）
    - 纵向网格线仍按 7/28/112 天从 START_DATE 起算
    - 横坐标刻度从 START_DATE 开始，每 28 天一个刻度
    """
    summary_df = summary_df.copy()
    summary_df["date"] = pd.to_datetime(summary_df["date"])

    fig, ax = plt.subplots(figsize=(10, 5))

    # 散点（每天的值；NaN 会被自动忽略）
    ax.scatter(summary_df["date"], summary_df["theoretical_performance"],
               color="tab:blue", alpha=0.6, s=30, label="Daily data")

    # ===== 平滑趋势线（EMA，比多项式更灵敏）=====
    # 先按日期排序并设为索引（你在 main 里已补齐连续日期）
    full = summary_df.sort_values("date").set_index("date")

    # 用时间插值补齐空白日，避免趋势线断裂
    y_interp = full["theoretical_performance"].interpolate("time")

    # 指数滑动平均（半衰期=TREND_HALFLIFE 天），min_periods=1 可尽早形成趋势
    y_trend = y_interp.ewm(halflife=TREND_HALFLIFE, min_periods=1, adjust=False).mean()

    ax.plot(y_trend.index, y_trend.values,
            color="tab:red", linewidth=2, label=f"Trend (EMA, halflife={TREND_HALFLIFE}d)")

    # y 轴下限
    ax.set_ylim(bottom=Y_MIN)

    # ===== X 轴范围、主刻度（每 28 天，从 START_DATE 开始）=====
    start_date = pd.to_datetime(START_DATE)
    end_date = summary_df["date"].max()

    # 左右各留出 padding（单位：天）
    pad_days = 3
    ax.set_xlim(start_date - pd.Timedelta(days=pad_days),
                end_date   + pd.Timedelta(days=pad_days))
    tick_dates = pd.date_range(start=start_date, end=end_date, freq="28D")
    ax.set_xticks(tick_dates)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m-%d"))

    # ===== 三层纵向网格线（从 START_DATE 起算）=====
    for freq, alpha, lw in [(7, 0.25, 0.5), (28, 0.5, 0.8), (112, 0.9, 1.2)]:
        for d in pd.date_range(start=start_date, end=end_date, freq=f"{freq}D"):
            ax.axvline(d, color="gray", linestyle="--", alpha=alpha, linewidth=lw)

    # Add horizontal grid lines for better readability
    ax.yaxis.grid(True, linestyle="--", color="gray", alpha=0.3)

    ax.set_xlabel("Date")
    ax.set_ylabel("Theoretical Performance (avg ratio)")
    ax.set_title("Daily Theoretical Training Performance")
    ax.legend()

    fig.autofmt_xdate(rotation=45, ha="right")
    fig.tight_layout()
    fig.savefig(OUTPUT_PNG, dpi=300)
    plt.close(fig)
def main():
    df = read_all_performance()
    summary, df_ratio = compute_daily_performance(df)
    # === 将日期补齐为连续天序列（从 START_DATE 或数据最早日期开始）===
    summary["date"] = pd.to_datetime(summary["date"])
    start = pd.to_datetime(START_DATE) if START_DATE else summary["date"].min()
    end = summary["date"].max()
    full = pd.DataFrame({"date": pd.date_range(start=start, end=end, freq="D")})
    summary = full.merge(summary, on="date", how="left")
    # 将每日理论表现与每个动作的比例合并，输出包含每天平均表现和动作比例的详细数据
    df_ratio["date"] = pd.to_datetime(df_ratio["date"])
    merged = df_ratio.merge(summary, on="date", how="left")
    merged.rename(columns={"ratio": "action_ratio"}, inplace=True)
    merged.to_csv(OUTPUT_CSV, index=False)
    plot_summary(summary)
    print(f"已输出结果表: {OUTPUT_CSV}")
    print(f"已输出图像: {OUTPUT_PNG}")

if __name__ == "__main__":
    main()