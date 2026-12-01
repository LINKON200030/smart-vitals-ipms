# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
"""Reads the list of API fields the dashboard declares it relies on (dashboard/app.py), without running it."""
import ast
from pathlib import Path

_src = (Path(__file__).resolve().parents[1] / "dashboard" / "app.py").read_text()
NEEDS_FROM_PATIENTS = next(ast.literal_eval(n.value) for n in ast.parse(_src).body
                           if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "NEEDS_FROM_PATIENTS")
