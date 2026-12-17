#!/bin/bash
set -eu
cd "$V"
source .venv/bin/activate
[[ "$(command -v python)" == "$VIRTUAL_ENV/bin/python" ]]
unset PYTHONPATH
python -m viper._portable_energy > /dev/null
python -m viper._portable_radix > /dev/null
export PATH="$HOME/.elan/toolchains/leanprover--lean4---v4.37.0/bin:$PATH"
files=(src/viper/_portable_{sharing,resident}.py tests/{test_portable_parameters,test_portable_resident,conftest}.py)
ruff check "${files[@]}"
ruff format --check "${files[@]}"
pyrefly check "${files[@]}"
python -m pytest -q -rs tests/test_portable_{parameters,resident}.py
python -m pytest -q -rs tests/test_portable_{expression,sharing,sharing_replay,sharing_reference,bank,planning,projection,radix,prepared,gram,compact,uses,graph_trace}.py tests/test_packed_diagnostics.py
