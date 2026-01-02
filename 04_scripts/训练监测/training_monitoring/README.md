# 训练监测（MVP）

目录结构（你希望的模块化）：

- run.py：唯一入口，负责参数与流程编排
- training_monitoring/io.py：读 logs.xlsx、读 exercises.yml/muscles.yml、做字段校验
- training_monitoring/features.py：算标准化表现（修正Epley e1RM）、周聚合、体重下降
- training_monitoring/constraints.py：主导约束识别（system/local/stimulus/ok）
- training_monitoring/adjust.py：输出最小 next_plan（RIR delta + 周有效组乘子）
- training_monitoring/report.py：输出 report.md + next_plan.yml

运行（在项目根目录 body_building 下）：
  python3 04_scripts/训练监测/run.py

注意：
- logs.xlsx 的第一个 sheet 必须包含列：date, name, weight, rep, rir
- 如有 daily sheet（命名必须为 daily），至少包含：date, bodyweight
