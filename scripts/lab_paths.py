"""Explicit repository, private task-data, and run roots for portable execution."""
import os
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
def data_root():
    value = os.environ.get('LAB_TASK_DATA_ROOT')
    if not value:
        raise ValueError('LAB_TASK_DATA_ROOT must name a verified private task-material directory')
    return Path(value).expanduser().resolve()
def runs_root():
    return Path(os.environ.get('LAB_RUN_ROOT', ROOT / 'runs')).expanduser().resolve()
def material_path(relative):
    path = (data_root() / relative).resolve()
    if data_root() not in path.parents:
        raise ValueError('task material path escapes LAB_TASK_DATA_ROOT')
    return path
