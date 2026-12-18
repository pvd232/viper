#!/bin/bash
set -euo pipefail
cd "$V"
source .venv/bin/activate
test "$(command -v python)" = "$VIRTUAL_ENV/bin/python"
export PATH="$HOME/.elan/toolchains/leanprover--lean4---v4.37.0/bin:$PATH"
unset PYTHONPATH
inspect_checker(){
 python - <<'PY'
from pathlib import Path
import hashlib
from viper._file_identity import file_observation
p=Path("lean/.lake/build/bin/verifyPortableOutput")
a=file_observation(p.stat())
d=hashlib.sha256(p.read_bytes()).hexdigest()
assert file_observation(p.stat())==a and d=="923ae320980113963f3e7b3cb1dc490c1a2c01fe237efc828e8283d2592745b0"
print("checker",a,d)
PY
}
inspect_checker
python -m pytest -q -rs 'tests/test_portable_planning.py::test_executed_products[7]'
inspect_checker
python -m pytest -q -rs tests/test_portable_planning.py
inspect_checker
