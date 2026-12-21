"""Loads tools/legate-diagnostic.py, whose name is not importable."""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("legate_diagnostic", Path(__file__).resolve().parent.parent / "tools/legate-diagnostic.py")
diag = importlib.util.module_from_spec(spec)
spec.loader.exec_module(diag)
