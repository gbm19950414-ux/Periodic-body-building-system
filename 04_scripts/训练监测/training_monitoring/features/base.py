# -*- coding: utf-8 -*-
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict

import pandas as pd


@dataclass
class FeatureContext:
    """
    运行 feature 的统一上下文：
    - 输入：训练数据、映射、规则
    - 输出：所有 feature 的产物统一写入 artifacts（供 constraints/report 消费）
    """
    sets_df: pd.DataFrame
    daily_df: pd.DataFrame
    exercise_lookup: Dict[str, Any]
    rules: Any  # 你当前的 Rules 对象（training_monitoring.io.Rules）
    artifacts: Dict[str, Any] = field(default_factory=dict)


class Feature:
    """
    Feature 插件统一接口：实现 compute(ctx) 即可。
    """
    name: str = "unnamed"

    def compute(self, ctx: FeatureContext) -> None:
        raise NotImplementedError