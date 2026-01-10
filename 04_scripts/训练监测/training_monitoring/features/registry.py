# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Dict, Iterable, List

from .base import Feature, FeatureContext

# 插件在此注册（见下一步 plugins）
REGISTRY: Dict[str, Feature] = {}


def register(feature: Feature) -> None:
    if feature.name in REGISTRY:
        raise ValueError(f"Duplicate feature name: {feature.name}")
    REGISTRY[feature.name] = feature


def run_features(ctx: FeatureContext, enabled: Iterable[str]) -> None:
    """
    按顺序运行 enabled 列表中的 feature。
    feature 产物写入 ctx.artifacts。
    """
    for name in enabled:
        if name not in REGISTRY:
            raise KeyError(f"Feature not registered: {name}. Available: {list(REGISTRY)}")
        REGISTRY[name].compute(ctx)


def available_features() -> List[str]:
    return list(REGISTRY.keys())