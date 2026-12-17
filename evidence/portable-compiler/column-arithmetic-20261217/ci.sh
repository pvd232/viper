#!/bin/bash
set -euo pipefail
cd "$V"
source .venv/bin/activate
test "$(command -v python)" = "$VIRTUAL_ENV/bin/python"
unset PYTHONPATH
python -m viper._portable_radix >/dev/null
python -m viper._portable_energy >/dev/null
export PATH="$HOME/.elan/toolchains/leanprover--lean4---v4.37.0/bin:$PATH"
files=(src/viper/_portable_{columns,rational_graph,radix}.py tests/test_portable_{columns,rational_replay}.py tests/conftest.py)
ruff check "${files[@]}"
ruff format --check "${files[@]}"
pyrefly check "${files[@]}"
python -m pytest -q -rs tests/test_portable_{columns,rational_replay}.py
python -m pytest -q -rs tests/test_portable_{rational,tree,coordinates,reductions,scalar_inputs,radix,gram,prepared,planning,parameters,resident}.py tests/test_packed_diagnostics.py
