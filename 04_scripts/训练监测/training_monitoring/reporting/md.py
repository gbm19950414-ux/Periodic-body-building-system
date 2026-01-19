# -*- coding: utf-8 -*-
from __future__ import annotations
from typing import List, Optional
import pandas as pd


def h2(title: str) -> str:
    return f"## {title}\n\n"


def bullet(text: str) -> str:
    return f"- {text}\n"


def df_to_md(df: pd.DataFrame, cols: Optional[List[str]] = None, max_rows: int = 50) -> str:
    if df is None or df.empty:
        return "_(no data)_\n\n"
    view = df.copy()
    if cols is not None:
        keep = [c for c in cols if c in view.columns]
        view = view[keep]
    if max_rows is not None and len(view) > max_rows:
        view = view.head(max_rows)
    return view.to_markdown(index=False) + "\n\n"