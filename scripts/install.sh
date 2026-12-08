#!/bin/sh
set -eu
# uv must be installed separately; never downloads models or launches tasks.
# UV_OFFLINE=true uses an explicitly populated operator cache.
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.lock
uv pip install --python .venv/bin/python --no-deps ./tools/feature_screening ./tools/task_materials ./tools/multilang_feasibility
