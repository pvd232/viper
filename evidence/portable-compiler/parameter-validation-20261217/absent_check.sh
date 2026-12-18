#!/bin/bash
set -eu
for repo in "$MAIN" "$V"; do
 PYTHONPATH="$repo/src:$repo" python - <<'PY'
import hashlib
from pathlib import Path
from pytest import MonkeyPatch
from tests import test_portable_gram as suite
from viper import _portable_gram as gram
print(hashlib.sha256(Path(gram.__file__).read_bytes()).hexdigest())
with MonkeyPatch.context() as m:
 m.setattr(suite.energy,'_LIB',None)
 try:suite.test_energy_dispatch(m)
 except AssertionError as e:
  last=e.__traceback__
  while last.tb_next:last=last.tb_next
  print('optional library absent',last.tb_lineno,last.tb_frame.f_locals['tied'].reduction_costs)
  assert last.tb_lineno==417 and last.tb_frame.f_locals['tied'].reduction_costs is None
 else:raise AssertionError('expected absent-library test issue')
PY
done
