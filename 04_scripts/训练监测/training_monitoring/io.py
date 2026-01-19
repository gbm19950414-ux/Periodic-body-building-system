# -*- coding: utf-8 -*-
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Tuple, Optional


import pandas as pd
import yaml

# Optional per-set columns (if present in logs) that should be numeric.
OPTIONAL_SET_NUMERIC_COLS = [
    "id",  # set order within a session (optional)
    "rest",  # may be numeric but often already is
    "effort_limiter",  # 0/1/2
    "speed_loss",  # 0/1/2
    "tec",  # 0/1/2
]


@dataclass
class Paths:
    logs_xlsx: Path
    exercises_yml: Path
    muscles_yml: Path
    output_dir: Path


@dataclass
class Rules:
    raw: dict

    @property
    def timezone(self) -> str:
        return self.raw.get("timezone", "America/Los_Angeles")

    @property
    def windows(self) -> dict:
        return self.raw.get("windows", {"session": 1, "week": 7, "meso_4w": 28})

    @property
    def performance(self) -> dict:
        return self.raw["performance"]

    @property
    def fatigue(self) -> dict:
        return self.raw["fatigue"]

    @property
    def constraints(self) -> dict:
        return self.raw["constraints"]

    @property
    def adjust(self) -> dict:
        return self.raw["adjust"]

    @property
    def muscle_targets(self) -> dict:
        return self.raw.get("muscle_targets", {})

def build_muscle_label_map(muscles_yml: dict) -> Dict[str, str]:
    """
    Build {muscle_id -> Chinese label} from muscles.yml.
    Falls back to id itself if label missing.
    """
    m = {}
    nodes = (muscles_yml or {}).get("muscles", {}) or {}
    for muscle_id, node in nodes.items():
        if isinstance(node, dict):
            label = node.get("label")
            if label:
                m[str(muscle_id)] = str(label)
    return m

def load_yaml(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def resolve_paths(project_root: Path, rules: dict) -> Paths:
    p = rules["paths"]
    return Paths(
        logs_xlsx=project_root / p["logs_xlsx"],
        exercises_yml=project_root / p["exercises_yml"],
        muscles_yml=project_root / p["muscles_yml"],
        output_dir=project_root / p["output_dir"],
    )


def build_exercise_lookup(exercises: List[dict]) -> Dict[str, dict]:
    """
    Build lookup from name_cn / aliases_cn -> exercise dict.
    Used to map logs 'name' to canonical exercise and bodypart.
    """
    lookup: Dict[str, dict] = {}
    for ex in exercises:
        if not isinstance(ex, dict):
            continue
        name = ex.get("name_cn")
        if name:
            lookup[str(name).strip()] = ex
        for a in (ex.get("aliases_cn") or []):
            if a:
                lookup[str(a).strip()] = ex
    return lookup

def build_name_cn_map(exercises: List[dict]) -> Dict[str, str]:
    """Map any (name_cn or aliases_cn) -> canonical name_cn"""
    m: Dict[str, str] = {}
    for ex in exercises:
        if not isinstance(ex, dict):
            continue
        canon = ex.get("name_cn")
        if not canon:
            continue
        canon = str(canon).strip()
        m[canon] = canon
        for a in (ex.get("aliases_cn") or []):
            if a:
                m[str(a).strip()] = canon
    return m


def normalize_exercise_names(
    sets_df: pd.DataFrame,
    exercises: List[dict],
    name_col: str = "name",
    keep_raw: bool = True,
    strict: bool = True,
) -> pd.DataFrame:
    """Normalize logs 'name' to canonical name_cn."""
    if sets_df is None or sets_df.empty or name_col not in sets_df.columns:
        return sets_df

    df = sets_df.copy()
    name_map = build_name_cn_map(exercises)

    if keep_raw and "name_raw" not in df.columns:
        df["name_raw"] = df[name_col]

    norm = df[name_col].astype(str).str.strip()
    df[name_col] = norm.map(name_map).fillna(norm)

    if strict:
        unknown = sorted(set(norm.unique()) - set(name_map.keys()))
        if unknown:
            raise ValueError(
                f"logs中发现未在 exercises.yml 登记的动作名称: {unknown[:30]}"
                + (f" ... (total={len(unknown)})" if len(unknown) > 30 else "")
            )

    return df

def normalize_date_column(df: pd.DataFrame, col: str = "date") -> pd.DataFrame:
    """Normalize a date column from either Excel serial numbers or parseable date strings."""
    if df is None or df.empty or col not in df.columns:
        return df

    s = df[col]
    # Excel serial date numbers (e.g., 45946) should be interpreted as days since 1899-12-30.
    if pd.api.types.is_numeric_dtype(s):
        df[col] = pd.to_datetime(s, unit="D", origin="1899-12-30").dt.normalize()
    else:
        df[col] = pd.to_datetime(s, errors="coerce").dt.normalize()
    return df

def read_logs_xlsx(path: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Convention (MVP):
    - First sheet: sets log (per-set rows)
    - Optional sheet named 'daily': daily log (bodyweight, etc.)
    """
    xls = pd.ExcelFile(path)
    sets_df = pd.read_excel(path, sheet_name=xls.sheet_names[0])

    # Normalize date column early (supports Excel serial dates)
    sets_df = normalize_date_column(sets_df, "date")

    # Column name compatibility: some logs use 'rep' while downstream expects 'reps'
    if "rep" in sets_df.columns and "reps" not in sets_df.columns:
        sets_df["reps"] = sets_df["rep"]

    # Coerce rep/reps to numeric if present
    if "rep" in sets_df.columns:
        sets_df["rep"] = pd.to_numeric(sets_df["rep"], errors="coerce")
    if "reps" in sets_df.columns:
        sets_df["reps"] = pd.to_numeric(sets_df["reps"], errors="coerce")

    # Coerce optional numeric columns if present (keeps NaN for blanks/non-numeric)
    for c in OPTIONAL_SET_NUMERIC_COLS:
        if c in sets_df.columns:
            sets_df[c] = pd.to_numeric(sets_df[c], errors="coerce")

    daily_df = pd.read_excel(path, sheet_name="daily") if "daily" in xls.sheet_names else pd.DataFrame()
    daily_df = normalize_date_column(daily_df, "date")

    return sets_df, daily_df


def validate_sets_schema(df: pd.DataFrame) -> List[str]:
    """
    MVP required columns in sets sheet:
      date, name, weight, rep, rir

    Optional (recommended) per-set columns supported by the pipeline:
      id, rest, effort_limiter, speed_loss, tec
    These are not required, but if present they will be coerced to numeric.
    """
    required = ["date", "name", "weight", "rep", "rir"]
    missing = [c for c in required if c not in df.columns]
    return missing


def validate_daily_schema(df: pd.DataFrame) -> List[str]:
    """
    MVP optional daily sheet columns:
      date, bodyweight
    """
    if df is None or df.empty:
        return []
    required = ["date", "bodyweight"]
    return [c for c in required if c not in df.columns]
