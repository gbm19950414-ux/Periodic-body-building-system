# -*- coding: utf-8 -*-
from __future__ import annotations
from typing import Dict, Any
from ..md import h2

def render_macro_16w(assessment: Dict[str, Any]) -> str:
    md = []
    md.append(h2("16-Week Macro Review"))
    md.append("_(placeholder: muscle priority)_\n\n")
    return "".join(md)