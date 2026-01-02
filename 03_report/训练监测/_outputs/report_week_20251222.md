# 训练监测报告（generated_at=20251229_141208）

- 最新周起始：**2025-12-22**
- 主导约束：**local**
- 报告范围：**2025-12-22 ~ 2025-12-28**（上一个完整周）

## 全局表现
- 全局中位变化：1.8%（stable）
- 同周下滑动作数：7
- 下滑训练日数：1
- 体重快速下降触发：False

## 肌群（bodypart）表现（中位变化）
- abs: -0.3% (stable)
- biceps: 8.2% (up)
- calves: 0.7% (stable)
- chest_lower: -3.9% (down)
- chest_middle: -2.5% (stable)
- glutes: 14.3% (up)
- hamstrings: -9.8% (down)
- lower_back: 2.1% (up)
- quads: -7.5% (down)
- triceps: 6.7% (up)
- upper_back: 2.3% (up)

**局部疲劳候选肌群**：chest_lower, hamstrings, quads

## 肌群分解：动作与28天变化曲线
说明：图中每个点是该动作在当天的 best set（按 e1RM 选取），纵轴为 e1RM；点上标注为 weight×rep、RIR、rest。横轴固定为最近28个日期。

### abs
- 动作：悬垂抬腿（卷腹）, 跪姿绳索卷腹
![](figs/week_20251222/muscle_abs.png)

### biceps
- 动作：上斜哑铃弯举, 坐姿牧师弯举（机器）, 站姿绳索弯举
![](figs/week_20251222/muscle_biceps.png)

### calves
- 动作：站姿提踵（机器）
![](figs/week_20251222/muscle_calves.png)

### chest_lower
- 动作：坐姿器械肘驱飞鸟
![](figs/week_20251222/muscle_chest_lower.png)

### chest_middle
- 动作：坐姿器械推举
![](figs/week_20251222/muscle_chest_middle.png)

### delts_front
- 动作：坐姿哑铃推举, 站姿绳索外旋侧平举
![](figs/week_20251222/muscle_delts_front.png)

### delts_rear
- 动作：俯身哑铃后平举
![](figs/week_20251222/muscle_delts_rear.png)

### delts_side
- 动作：哑铃侧平举, 坐姿器械侧平举
![](figs/week_20251222/muscle_delts_side.png)

### glutes
- 动作：哑铃行走弓步, 杠铃硬拉（传统式）
![](figs/week_20251222/muscle_glutes.png)

### hamstrings
- 动作：俯卧腿弯举（机器）
![](figs/week_20251222/muscle_hamstrings.png)

### lower_back
- 动作：引体向上（正握）
![](figs/week_20251222/muscle_lower_back.png)

### quads
- 动作：坐姿器械腿内收, 坐姿器械腿外展, 坐姿器械腿屈伸, 杠铃深蹲
![](figs/week_20251222/muscle_quads.png)

### triceps
- 动作：仰卧杠铃臂屈伸, 站姿绳索臂屈伸
![](figs/week_20251222/muscle_triceps.png)

### upper_back
- 动作：坐姿机器划船, 杠铃俯身划船
![](figs/week_20251222/muscle_upper_back.png)

## 诊断指标（实验性）

### 反馈统计框架（用于对接 next_plan）
我们将原始反馈变量（表现趋势、疲劳信号等）进一步统计为可操作的‘反馈统计’，用于指导控制输入（训练参数）的调整。

- **一级变量（直接调参，单次训练内可执行）**：单组次数范围、接近力竭程度（RIR）。
- **二级变量（按16周窗口做统计，用于稳定决策）**：频率调整、训练量调整，以及剂量-反应关系（输入→输出是否有效）。
- **三级变量（更高层策略）**：训练动作是否需要更换（动作库/模板迭代）。

下方三项统计均属于二级变量层：它们不直接‘自动改计划’，而是给出方向与证据强度（样本量/窗口），由你决定 next_plan 的具体改动幅度。

### 1) 动作内高质量组数（训练量调整的证据，近16周）
定义：同一训练日同一动作，按组计算 e1RM；best_e1rm 为当日最大 e1RM。高质量组满足 e1RM ≥ best_e1rm×0.85，且（若你记录了 tech/rom_ok）需要技术稳定、ROM 合规后才计入 quality_sets。
解释：median_quality_sets 近似该动作单次训练可承载的‘高质量工作容量上限’；mean_first_below_set 越小，越早掉出高质量区间。若报告中出现 median_effective_sets/median_fatigue_cost_rate，则分别代表：技术/ROM 合格的典型有效组数、以及高疲劳成本组占比（%）。
**如何指导 next_plan（训练量）**：若 median_quality_sets 明显小于你当前常做的工作组数，优先减少该动作单次组数或把组数分摊到更多训练日；若 median_fatigue_cost_rate 长期偏高（例如≥30%）或 median_high_fatigue_sets 偏多，说明同等训练量带来的疲劳成本偏高，可先下调单次量/提高RIR/调整次数范围，再考虑加量。
| bodypart | exercise_key | sessions | median_quality_sets | median_effective_sets | median_total_sets | mean_first_below_set | median_high_fatigue_sets | median_fatigue_cost_rate | best_e1rm_median |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| abs | 仰卧V字卷腹 | 2 | 3.0 | 3.0 | 3.0 | nan | 0.0 | 0.0 | 1.3733333333333333 |
| abs | 支撑卷腹 | 1 | 3.0 | 3.0 | 3.0 | nan | 0.0 | 0.0 | 1.36 |
| abs | 悬垂抬腿（卷腹） | 4 | 2.0 | 2.0 | 2.0 | nan | 0.0 | 0.0 | 1.33 |
| abs | 跪姿绳索卷腹 | 8 | 1.5 | 2.0 | 2.0 | 2.0 | 0.0 | 0.0 | 100.0 |
| abs | 坐姿器械卷腹 | 1 | 1.0 | 1.0 | 1.0 | nan | 0.0 | 0.0 | 80.8 |
| biceps | 站姿绳索弯举 | 7 | 3.0 | 3.0 | 3.0 | 4.0 | 0.0 | 0.0 | 40.800000000000004 |
| biceps | 上斜哑铃弯举 | 7 | 2.0 | 3.0 | 3.0 | 3.6666666666666665 | 0.0 | 0.0 | 32.5 |
| biceps | 坐姿牧师弯举（机器） | 10 | 1.5 | 2.0 | 2.0 | 2.5 | 0.0 | 0.0 | 30.416666666666668 |
| calves | 站姿提踵（机器） | 5 | 1.0 | 1.0 | 1.0 | nan | 0.0 | 0.0 | 108.80000000000001 |
| chest_lower | 坐姿器械肘驱飞鸟 | 10 | 2.5 | 2.5 | 2.5 | nan | 0.0 | 0.0 | 50.0 |
| chest_middle | 坐姿器械飞鸟 | 3 | 4.0 | 4.0 | 4.0 | nan | 0.0 | 0.0 | 80.8 |
| chest_middle | 坐姿器械推举 | 20 | 3.0 | 3.0 | 3.0 | 4.0 | 0.0 | 0.0 | 114.24166666666667 |
| chest_upper | 哑铃上斜卧推 | 1 | 3.0 | 3.0 | 3.0 | nan | 0.0 | 0.0 | 63.33333333333333 |
| delts_front | 坐姿哑铃推举 | 8 | 3.5 | 3.5 | 3.5 | nan | 0.0 | 0.0 | 59.25 |
| delts_front | 站姿绳索外旋侧平举 | 2 | 1.5 | 3.0 | 3.0 | 1.0 | 0.0 | 0.0 | 24.333333333333336 |
| delts_rear | 俯身哑铃后平举 | 8 | 3.0 | 3.5 | 3.5 | 4.0 | 0.0 | 0.0 | 71.5 |
| delts_side | 站姿史密斯划船 | 2 | 3.5 | 4.0 | 4.0 | 1.0 | 0.0 | 0.0 | 36.25 |
| delts_side | 哑铃侧平举 | 11 | 3.0 | 3.0 | 3.0 | 2.3333333333333335 | 0.0 | 0.0 | 36.0 |
| delts_side | 坐姿器械侧平举 | 7 | 3.0 | 3.0 | 3.0 | nan | 0.0 | 0.0 | 71.5 |
| delts_side | 站姿绳索侧平举 | 1 | 1.0 | 1.0 | 1.0 | nan | 0.0 | 0.0 | 24.666666666666668 |
…（仅显示前 20 行，总计 40 行）

### 2) 课内动作位置效应（训练量分配/动作数上限的线索，近16周）
口径：把每个训练日按动作首次出现顺序编号 position=1,2,3…；统计不同 position 上的表现偏移（pct_change，相对 rolling baseline）。
单位：mean/median_pct_change 以 % 表示（正值=比常态更好，负值=比常态更差）。
**如何指导 next_plan（训练量分配）**：该统计回答‘第几个动作位置仍适合作为主要进步载体？’——若从某个 position 开始长期均值显著为负，说明该位置更容易处于低输出/高疲劳状态：可将主要进步动作集中在更靠前的位置，把后位动作更多设计为补充/泵感/低风险工作；或把当日动作数拆分到更多训练日。注意：position≥4 往往样本量更小，需结合 n_sessions 与动作类型一致性，避免选择偏差。
| position | mean_pct_change | median_pct_change | n_sessions | n_exercises |
| --- | --- | --- | --- | --- |
| 1.0 | 0.71 | 2.32 | 40.0 | 40.0 |
| 2.0 | 1.4 | 2.27 | 40.0 | 40.0 |
| 3.0 | 0.73 | 2.28 | 39.0 | 39.0 |
| 4.0 | 2.98 | 1.0 | 32.0 | 32.0 |
| 5.0 | 4.04 | 1.0 | 13.0 | 13.0 |
| 6.0 | 5.87 | 2.56 | 3.0 | 3.0 |
| 7.0 | 4.41 | 4.62 | 3.0 | 3.0 |

### 3) 训练间隔响应（频率调整的证据，近16周）
口径：对每个 exercise，按相邻两次训练的间隔天数 delta_days 分箱（1-2/3-4/5-7/8-14/15+），统计下一次训练的 median_pct_change（%）。
解释：若短间隔箱持续为负而长间隔箱为正，可能提示频率偏高或单次刺激偏大；反之可能提示频率偏低或单次刺激偏小（需结合疲劳与训练量一起判断）。
**如何指导 next_plan（频率）**：把不同 delta_bin 的 median_pct_change 视为‘恢复到可进步状态’的经验曲线：若 1-2 天区间长期为负而 3-4/5-7 转正，说明短间隔更可能恢复不足，可降低频率或降低单次训练量；若 5-7 仍明显为正且 1-2 接近0，可能提示频率偏低或刺激偏小，可提高频率或在保持频率下增加高质量组数。务必同时参考动作内高质量组数，避免只靠频率做错误归因。
| bodypart | exercise_key | delta_bin | median_pct_change | n |
| --- | --- | --- | --- | --- |
| abs | 悬垂抬腿（卷腹） | 5-7 | -4.76 | 1 |
| abs | 悬垂抬腿（卷腹） | 8-14 | 4.62 | 1 |
| abs | 跪姿绳索卷腹 | 5-7 | 1.33 | 4 |
| abs | 跪姿绳索卷腹 | 8-14 | -3.3 | 2 |
| biceps | 上斜哑铃弯举 | 5-7 | -0.58 | 2 |
| biceps | 上斜哑铃弯举 | 8-14 | -1.3 | 3 |
| biceps | 坐姿牧师弯举（机器） | 3-4 | 15.05 | 1 |
| biceps | 坐姿牧师弯举（机器） | 5-7 | -2.7 | 5 |
| biceps | 坐姿牧师弯举（机器） | 8-14 | -1.46 | 2 |
| biceps | 站姿绳索弯举 | 5-7 | 5.12 | 2 |
| biceps | 站姿绳索弯举 | 8-14 | 10.31 | 3 |
| calves | 站姿提踵（机器） | 15+ | -7.89 | 1 |
| calves | 站姿提踵（机器） | 3-4 | 0.0 | 1 |
| calves | 站姿提踵（机器） | 8-14 | 1.37 | 1 |
| chest_lower | 坐姿器械肘驱飞鸟 | 3-4 | 9.87 | 6 |
| chest_lower | 坐姿器械肘驱飞鸟 | 5-7 | 3.64 | 1 |
| chest_lower | 坐姿器械肘驱飞鸟 | 8-14 | 0.0 | 1 |
| chest_middle | 坐姿器械推举 | 1-2 | 5.41 | 1 |
| chest_middle | 坐姿器械推举 | 3-4 | 1.36 | 15 |
| chest_middle | 坐姿器械推举 | 5-7 | 2.2 | 1 |
| chest_middle | 坐姿器械推举 | 8-14 | -2.49 | 1 |
| chest_middle | 坐姿器械飞鸟 | 3-4 | 7.79 | 1 |
| glutes | 哑铃行走弓步 | 8-14 | 11.56 | 2 |
| hamstrings | 俯卧腿弯举（机器） | 15+ | 4.42 | 1 |
| hamstrings | 俯卧腿弯举（机器） | 3-4 | 3.69 | 1 |
| hamstrings | 俯卧腿弯举（机器） | 8-14 | -23.23 | 1 |
| lower_back | 引体向上（正握） | 1-2 | 2.14 | 1 |
| lower_back | 引体向上（正握） | 3-4 | 1.6 | 15 |
| lower_back | 引体向上（正握） | 5-7 | -2.5 | 1 |
| lower_back | 引体向上（正握） | 8-14 | -7.48 | 1 |
| quads | 坐姿器械腿屈伸 | 5-7 | 0.5 | 3 |
| quads | 坐姿器械腿屈伸 | 8-14 | -0.99 | 1 |
| quads | 杠铃深蹲 | 5-7 | 5.26 | 1 |
| quads | 杠铃深蹲 | 8-14 | -3.9 | 3 |
| triceps | 仰卧杠铃臂屈伸 | 15+ | -0.99 | 1 |
| triceps | 仰卧杠铃臂屈伸 | 3-4 | -1.41 | 1 |
| triceps | 仰卧杠铃臂屈伸 | 5-7 | 5.97 | 1 |
| triceps | 仰卧杠铃臂屈伸 | 8-14 | 10.28 | 2 |
| triceps | 站姿绳索臂屈伸 | 3-4 | -5.47 | 1 |
| triceps | 站姿绳索臂屈伸 | 5-7 | 1.0 | 5 |
…（仅显示前 40 行，总计 45 行）

原始诊断数据已输出到：`diagnostics/week_20251222`（CSV，可用于复核与二次分析）。

## 建议（next_plan）
```yaml
constraint: local
state: maintain
state_reason: local_fatigue
week_start: '2025-12-22'
session: {}
week:
  affected_muscles:
  - chest_lower
  - hamstrings
  - quads
notes:
- RIR bounds are [0, 4] (apply during plan generation).
- 'Adjustment branch: by_state:maintain.'
```