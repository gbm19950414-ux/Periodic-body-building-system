# -*- coding: utf-8 -*-
from __future__ import annotations
from typing import Dict, Any
from ..md import h2

def render_session_notes(assessment: Dict[str, Any]) -> str:
    md = []
    md.append(h2("Session / Daily Notes"))
    md.append("_(placeholder)_\n\n")
    return "".join(md)