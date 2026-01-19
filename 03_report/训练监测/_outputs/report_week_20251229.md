# Training Monitoring Report (2025-12-29)

## Session / Daily Notes

_(placeholder)_

## Weekly Review

- constraint: ok

## 4-Week Frequency Structure Review

前提：本节仅评估 4 周内“有效刺激暴露”的时间分布结构（frequency structure），默认假设训练量已在周级窗口完成校准。

### Exposure Heatmap (any_exposure)

![Exposure Heatmap](meso4w_exposure_heatmap_any.png)

| muscle               | label       | reason       |   mean_weekly_any_exposures |   max_weekly_any_exposures |   max_gap_days |   primary_fraction |
|:---------------------|:------------|:-------------|----------------------------:|---------------------------:|---------------:|-------------------:|
| 肱二头肌长头         | over_sparse | max_gap>=6.0 |                     2.61538 |                          3 |              7 |           0.352941 |
| 肱二头肌短头         | over_sparse | max_gap>=6.0 |                     2.61538 |                          3 |              7 |           0.352941 |
| 股二头肌             | over_sparse | max_gap>=6.0 |                     1.16667 |                          2 |             35 |           1        |
| 三角肌前束           | over_sparse | max_gap>=6.0 |                     2.61538 |                          4 |              7 |           0.323529 |
| 三角肌中束           | over_sparse | max_gap>=6.0 |                     1.6     |                          3 |             14 |           1        |
| 三角肌后束           | over_sparse | max_gap>=6.0 |                     1       |                          1 |             14 |           1        |
| 腹外斜肌             | over_sparse | max_gap>=6.0 |                     1.1     |                          2 |             14 |           0        |
| 前臂屈肌群           | over_sparse | max_gap>=6.0 |                     1       |                          1 |             14 |           0        |
| 腓肠肌               | over_sparse | max_gap>=6.0 |                     1.4     |                          2 |             16 |           1        |
| 臀大肌               | over_sparse | max_gap>=6.0 |                     1.5     |                          2 |             14 |           0.4      |
| 臀中肌               | over_sparse | max_gap>=6.0 |                     1       |                          1 |             35 |           0        |
| 臀小肌               | over_sparse | max_gap>=6.0 |                     1       |                          1 |             35 |           0        |
| 冈下肌               | over_sparse | max_gap>=6.0 |                     1       |                          1 |             14 |           0        |
| 腹内斜肌             | over_sparse | max_gap>=6.0 |                     1.1     |                          2 |             14 |           0        |
| 背阔肌               | over_sparse | max_gap>=6.0 |                     1.84615 |                          2 |              8 |           0.958333 |
| 胸大肌腹部（腹肌部） | over_sparse | max_gap>=6.0 |                     1.625   |                          2 |             10 |           1        |
| 胸大肌胸骨肋软骨头   | over_sparse | max_gap>=6.0 |                     1.76923 |                          2 |              8 |           1        |
| 腹直肌               | over_sparse | max_gap>=6.0 |                     1.1     |                          2 |             14 |           1        |
| 股直肌               | over_sparse | max_gap>=6.0 |                     1       |                          1 |             14 |           1        |
| 大菱形肌             | over_sparse | max_gap>=6.0 |                     2.53846 |                          3 |              7 |           0.69697  |
| 小菱形肌             | over_sparse | max_gap>=6.0 |                     2.53846 |                          3 |              7 |           0.69697  |
| 半膜肌               | over_sparse | max_gap>=6.0 |                     1.16667 |                          2 |             35 |           1        |
| 半腱肌               | over_sparse | max_gap>=6.0 |                     1.16667 |                          2 |             35 |           1        |
| 比目鱼肌             | over_sparse | max_gap>=6.0 |                     1.4     |                          2 |             16 |           1        |
| 肩胛下肌             | over_sparse | max_gap>=6.0 |                     1.1     |                          2 |             14 |           0        |
| 冈上肌               | over_sparse | max_gap>=6.0 |                     1.6     |                          3 |             14 |           0        |
| 大圆肌               | over_sparse | max_gap>=6.0 |                     1.84615 |                          2 |              8 |           0        |
| 小圆肌               | over_sparse | max_gap>=6.0 |                     1       |                          1 |             14 |           0        |
| 腹横肌               | over_sparse | max_gap>=6.0 |                     1.1     |                          2 |             14 |           0        |
| 斜方肌下束           | over_sparse | max_gap>=6.0 |                     1.76923 |                          2 |              8 |           1        |
| 斜方肌中束           | over_sparse | max_gap>=6.0 |                     1.76923 |                          2 |              8 |           1        |
| 肱三头肌外侧头       | over_sparse | max_gap>=6.0 |                     1       |                          1 |             14 |           1        |
| 肱三头肌长头         | over_sparse | max_gap>=6.0 |                     2.61538 |                          3 |              7 |           0.352941 |
| 肱三头肌内侧头       | over_sparse | max_gap>=6.0 |                     1       |                          1 |             14 |           1        |
| 股中间肌             | over_sparse | max_gap>=6.0 |                     1       |                          1 |             14 |           1        |
| 股外侧肌             | over_sparse | max_gap>=6.0 |                     1       |                          1 |             14 |           1        |
| 股内侧肌             | over_sparse | max_gap>=6.0 |                     1       |                          1 |             14 |           1        |
| 胸大肌锁骨头         | stable      | ok           |                     1       |                          1 |            nan |           1        |

解释：
- stable：结构稳定
- over_sparse：暴露过稀疏（均值过低/出现长间隔）
- over_concentrated：暴露过集中（某周暴露过高）
- high_variance：暴露间隔波动大
- secondary_dominant：主要暴露来自副肌（通常仅对“本应被主练的目标肌群”有意义）

## 4-Week Muscle Progress Validation

本节用于验证：在当前 4 周暴露频率结构下，各肌肉群是否通过其**主练动作的表现趋势**体现出进步。
动作仅作为观测窗口（sensor），决策单位仍为肌肉群本身。

_(no muscle_progress_df)_

## 16-Week Macro Review

_(placeholder: muscle priority)_

