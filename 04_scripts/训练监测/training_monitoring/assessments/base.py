# -*- coding: utf-8 -*-
from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Dict, Protocol

# 直接复用 FeatureContext（不复制一份，保持单一上下文对象）
from ..features.base import FeatureContext


class Assessment(Protocol):
    """
    Assessment：读取 ctx（以及 ctx.artifacts 中的 features 输出），
    产出标签/判定/结构性结论写回 ctx.artifacts。
    """
    name: str

    def assess(self, ctx: FeatureContext) -> None: ...